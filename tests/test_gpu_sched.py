"""Gán GPU, gộp batch chéo camera, khoá cache TensorRT, và đường batch của
PersonDetector với backend giả (chạy được trên CPU, không cần GPU/TensorRT).

Chạy: python -m pytest tests/test_gpu_sched.py
"""

import asyncio
import sys
import threading
import time
from concurrent.futures import Future
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import hw
from app.gpu_sched import GpuAssigner, MicroBatcher
from app.trt_engine import engine_key
from app.yolo_hub import letterbox_params, unletterbox_boxes


# ------------------------------------------------------------------ AI_GPUS

def test_parse_gpus():
    assert hw.parse_gpus("auto", 2) == (0, 1)
    assert hw.parse_gpus("", 3) == (0, 1, 2)
    assert hw.parse_gpus("1", 2) == (1,)
    assert hw.parse_gpus("1,0", 2) == (1, 0)
    assert hw.parse_gpus("0,0,1", 2) == (0, 1)          # trùng bị bỏ
    assert hw.parse_gpus("5", 2) == (0,)                # ngoài phạm vi -> GPU 0
    assert hw.parse_gpus("x,1", 2) == (1,)
    assert hw.parse_gpus("auto", 0) == (0,)             # không thấy GPU nào


# ------------------------------------------------------------------ GpuAssigner

def test_assign_round_robin_least_loaded():
    a = GpuAssigner([0, 1])
    got = [a.acquire(f"cam{i}") for i in range(6)]
    assert got == [0, 1, 0, 1, 0, 1]
    assert a.loads() == {0: 3, 1: 3}


def test_assign_idempotent_and_release_rebalances():
    a = GpuAssigner([0, 1])
    assert a.acquire("a") == 0 and a.acquire("a") == 0
    assert a.acquire("b") == 1
    assert a.acquire("c") == 0
    a.release("b")
    assert a.acquire("d") == 1                          # GPU 1 trống -> nhận tiếp
    a.release("zzz")                                    # token lạ: không lỗi
    assert a.loads() == {0: 2, 1: 1}


def test_assign_weights():
    a = GpuAssigner([0, 1], weights={0: 2.0, 1: 1.0})   # GPU 0 mạnh gấp đôi
    got = [a.acquire(i) for i in range(6)]
    assert got.count(0) == 4 and got.count(1) == 2


def test_assign_single_gpu():
    a = GpuAssigner([3])
    assert {a.acquire(i) for i in range(5)} == {3}


def test_assign_requires_gpu():
    with pytest.raises(ValueError):
        GpuAssigner([])


# ------------------------------------------------------------------ MicroBatcher

def test_batcher_groups_concurrent_requests():
    sizes = []
    gate = threading.Event()

    def infer(items):
        gate.wait(2)
        sizes.append(len(items))
        return [i * 2 for i in items]

    b = MicroBatcher(infer, max_batch=8, max_wait_s=0.05)
    futs = [b.submit(i) for i in range(5)]
    time.sleep(0.02)
    gate.set()
    assert [f.result(2) for f in futs] == [0, 2, 4, 6, 8]
    assert max(sizes) >= 2                              # có gộp, không chạy từng cái
    assert sum(sizes) == 5
    b.stop()


def test_batcher_respects_max_batch():
    sizes = []

    def infer(items):
        sizes.append(len(items))
        return list(items)

    b = MicroBatcher(infer, max_batch=3, max_wait_s=0.05)
    futs = [b.submit(i) for i in range(10)]
    assert [f.result(2) for f in futs] == list(range(10))
    assert max(sizes) <= 3
    b.stop()


def test_batcher_result_order_matches_request():
    b = MicroBatcher(lambda items: [f"r{i}" for i in items], max_batch=4, max_wait_s=0.01)
    futs = {i: b.submit(i) for i in range(12)}
    for i, f in futs.items():
        assert f.result(2) == f"r{i}"
    b.stop()


def test_batcher_error_isolated_and_worker_survives():
    def infer(items):
        if "bad" in items:
            raise RuntimeError("boom")
        return list(items)

    b = MicroBatcher(infer, max_batch=4, max_wait_s=0.0)
    with pytest.raises(RuntimeError):
        b.submit("bad").result(2)
    assert b.submit("ok").result(2) == "ok"             # worker vẫn sống
    b.stop()


def test_batcher_wrong_result_count_is_error():
    b = MicroBatcher(lambda items: [], max_batch=4, max_wait_s=0.0)
    with pytest.raises(RuntimeError):
        b.submit(1).result(2)
    b.stop()


def test_batcher_two_stage_pipeline_overlaps():
    order = []

    def stage1(items):
        order.append(("s1", tuple(items)))
        return list(items)

    def stage2(handle):
        order.append(("s2", tuple(handle)))
        return [h + 1 for h in handle]

    b = MicroBatcher(stage1, max_batch=4, max_wait_s=0.0, finish_fn=stage2)
    assert [b.submit(i).result(2) for i in range(3)] == [1, 2, 3]
    assert [o[0] for o in order].count("s2") == 3
    b.stop()


def test_batcher_stop_fails_pending():
    started = threading.Event()
    release = threading.Event()

    def infer(items):
        started.set()
        release.wait(2)
        return list(items)

    b = MicroBatcher(infer, max_batch=1, max_wait_s=0.0)
    f1 = b.submit(1)
    started.wait(1)
    f2 = b.submit(2)
    b.stop()
    release.set()
    with pytest.raises(RuntimeError):
        f2.result(2)
    assert f1.result(2) == 1
    with pytest.raises(RuntimeError):
        b.submit(3).result(1)


# ------------------------------------------------------------------ cache engine / letterbox

def test_engine_key_distinguishes_gpu_trt_size_batch():
    base = engine_key("yolo11s", "NVIDIA L4", "10.13.3", 1280, 16)
    assert base == "yolo11s_nvidia-l4_trt10-13-3_s1280_b16_fp16"
    assert engine_key("yolo11s", "NVIDIA A40", "10.13.3", 1280, 16) != base
    assert engine_key("yolo11s", "NVIDIA L4", "10.9.0", 1280, 16) != base
    assert engine_key("yolo11s", "NVIDIA L4", "10.13.3", 960, 16) != base
    assert engine_key("yolo11s", "NVIDIA L4", "10.13.3", 1280, 8) != base


def test_letterbox_roundtrip_boxes():
    h, w, S = 1080, 1920, 1280
    r, nh, nw, top, left = letterbox_params(h, w, S)
    assert (nw, nh) == (1280, 720) and left == 0 and top == 280
    box_src = np.array([[100.0, 200.0, 400.0, 900.0]])
    box_lb = np.array([[100 * r + left, 200 * r + top, 400 * r + left, 900 * r + top]])
    back = unletterbox_boxes(box_lb, (r, nh, nw, top, left), (h, w))
    assert np.allclose(back, box_src, atol=1e-3)
    clipped = unletterbox_boxes(np.array([[-50.0, -50.0, 5000.0, 5000.0]]), (r, nh, nw, top, left), (h, w))
    assert clipped[0].tolist() == [0.0, 0.0, float(w), float(h)]


# ------------------------------------------------------------------ PersonDetector đường batch

class _FakeBackend:
    """Trả detection cố định theo thứ tự gọi — thay YoloBackend (không GPU)."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = 0

    def submit(self, frame):
        f = Future()
        f.set_result(self.script[min(self.calls, len(self.script) - 1)])
        self.calls += 1
        return f


def _batched_detector(script):
    from app.detector import PersonDetector
    det = object.__new__(PersonDetector)
    det._backend = _FakeBackend(script)
    det.person_class_id = 0
    det.conf = 0.25
    det.imgsz = 640
    det.device = "cpu"
    det.half = False
    det.occlusion_grace = PersonDetector.OCCLUSION_GRACE_SECONDS
    det._tracks = {}
    det._tracker_cfg_path = "bytetrack.yaml"
    det._tracker = det._make_tracker()
    return det


def test_detector_batched_path_tracks_and_offsets():
    person = np.array([[100, 100, 200, 300, 0.9, 0]], dtype=np.float32)
    det = _batched_detector([person] * 4)
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    out = None
    for _ in range(3):                                   # ByteTrack cần vài khung để xác nhận
        out = asyncio.run(det.detect_persons_async(frame, (10, 20)))
    assert out["count"] == 1
    assert out["boxes"][0] == (110, 120, 210, 320)       # + offset ROI
    assert out["track_ids"][0] >= 0


def test_detector_trackers_are_independent_per_camera():
    a = np.array([[100, 100, 200, 300, 0.9, 0]], dtype=np.float32)
    b = np.array([[400, 50, 500, 250, 0.9, 0]], dtype=np.float32)
    det1, det2 = _batched_detector([a] * 5), _batched_detector([b] * 5)
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    for _ in range(4):
        o1 = asyncio.run(det1.detect_persons_async(frame))
        o2 = asyncio.run(det2.detect_persons_async(frame))
    assert o1["boxes"][0][0] < 250 and o2["boxes"][0][0] > 300   # không lẫn box giữa camera
    assert det1._tracker is not det2._tracker


def test_detector_reset_clears_tracker():
    person = np.array([[100, 100, 200, 300, 0.9, 0]], dtype=np.float32)
    det = _batched_detector([person] * 6)
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    for _ in range(3):
        out = asyncio.run(det.detect_persons_async(frame))
    first_id = out["track_ids"][0]
    det._hub = None
    det.reset()
    for _ in range(3):
        out = asyncio.run(det.detect_persons_async(frame))
    assert out["track_ids"][0] != first_id               # ID mới sau reset


def test_face_rec_batches_across_calls():
    from app.face_engine import FaceEngine
    seen = []

    class Rec:
        input_size = (112, 112)

        def get_feat(self, crops):
            seen.append(len(crops))
            return [np.full(512, 1.0, np.float32) for _ in crops]

    class Det:
        def detect(self, img, max_num=0, metric="default"):
            b = np.array([[10, 10, 60, 60, 0.9]], dtype=np.float32)
            k = np.array([[[20, 25], [50, 25], [35, 40], [25, 52], [48, 52]]], dtype=np.float32)
            return b, k

    class App:
        models = {"detection": Det(), "recognition": Rec()}

    fe = object.__new__(FaceEngine)
    fe.app, fe._apps = App(), {}
    from app.gpu_sched import MicroBatcher
    rec = App.models["recognition"]
    fe._batchers = {None: MicroBatcher(lambda c: list(rec.get_feat(c)), max_batch=8, max_wait_s=0.05)}
    frame = np.zeros((100, 100, 3), np.uint8)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda _: fe._faces(frame, None), range(4)))
    assert all(len(r) == 1 and r[0].embedding.shape == (512,) for r in res)
    assert max(seen) >= 2          # embedding của nhiều camera gộp cùng lượt


# ------------------------------------------------------------------ TensorRT mặt không chặn pipeline

def test_trt_profile_options_fixed_det_and_dynamic_rec():
    d = hw.trt_profile_options("input.1", "det", 960)
    assert d["trt_profile_min_shapes"] == d["trt_profile_max_shapes"] == "input.1:1x3x960x960"
    r = hw.trt_profile_options("input.1", "rec")
    assert r["trt_profile_min_shapes"] == "input.1:1x3x112x112"
    assert r["trt_profile_max_shapes"] == f"input.1:{hw.FACE_REC_MAX_BATCH}x3x112x112"
    assert hw.FACE_REC_MAX_BATCH >= hw.FACE_REC_OPT_BATCH >= 1


def test_warm_shapes_cover_extremes():
    from app import face_trt
    rec = face_trt.warm_shapes("rec", 960, 8, 32)
    assert (1, 3, 112, 112) in rec and (32, 3, 112, 112) in rec
    assert face_trt.warm_shapes("det", 640, 8, 32) == [(1, 3, 640, 640)]


class _Sess:
    def __init__(self, tag, providers, fail=False, delay=0.0):
        self.tag, self.providers, self.fail, self.delay, self.shapes = tag, providers, fail, delay, []

    def get_providers(self):
        return self.providers

    def run(self, _o, feed):
        time.sleep(self.delay)
        if self.fail:
            raise RuntimeError("boom")
        self.shapes.append(next(iter(feed.values())).shape)
        return [self.tag]


def test_switch_stays_on_cuda_while_trt_warms_then_switches():
    from app import face_trt
    cuda = _Sess("cuda", ["CUDAExecutionProvider"])
    sw = face_trt.SwitchSession(cuda)
    trt = _Sess("trt", ["TensorrtExecutionProvider", "CUDAExecutionProvider"], delay=0.05)
    gate = threading.Event()

    def make():
        gate.wait(2)
        return trt

    t = face_trt.start_warm(sw, make, "in", [(1, 3, 112, 112), (32, 3, 112, 112)], "t", log=lambda m: None)
    assert sw.run(None, {"in": np.zeros(1)}) == ["cuda"]      # đang dựng: vẫn CUDA, không chặn
    gate.set(); t.join(5)
    assert sw.backend == "tensorrt-fp16" and sw.run(None, {"in": np.zeros(1)}) == ["trt"]
    assert trt.shapes[:2] == [(1, 3, 112, 112), (32, 3, 112, 112)]  # đã chạy thử các biên


@pytest.mark.parametrize("bad", ["build", "run", "noprovider"])
def test_switch_keeps_cuda_when_trt_fails(bad):
    from app import face_trt
    sw = face_trt.SwitchSession(_Sess("cuda", ["CUDAExecutionProvider"]))
    logs = []

    def make():
        if bad == "build":
            raise RuntimeError("no libnvinfer")
        if bad == "noprovider":
            return _Sess("x", ["CUDAExecutionProvider"])
        return _Sess("x", ["TensorrtExecutionProvider"], fail=True)

    assert face_trt.warm_switch(sw, make, "in", [(1, 3, 112, 112)], "t", log=logs.append) is False
    assert sw.backend == "cuda" and sw.run(None, {"in": np.zeros(1)}) == ["cuda"]
    assert logs and "giữ CUDA" in logs[0]


def test_result_or_direct_falls_back_on_timeout_and_error():
    from app import face_trt
    never = Future()
    assert face_trt.result_or_direct(never, lambda: "direct", timeout_s=0.05) == "direct"
    err = Future(); err.set_exception(RuntimeError("x"))
    assert face_trt.result_or_direct(err, lambda: "direct") == "direct"
    ok = Future(); ok.set_result("batched")
    assert face_trt.result_or_direct(ok, lambda: "direct") == "batched"


def test_batcher_stop_joins_worker():
    b = MicroBatcher(lambda x: x, max_batch=2, max_wait_s=0.0)
    b.stop()
    assert not b._thread.is_alive()
