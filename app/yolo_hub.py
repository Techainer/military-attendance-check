"""YOLO dùng chung cho mọi camera: mỗi GPU một model + một bộ gom lô.

Mỗi camera gửi khung (ROI) vào hàng đợi của GPU được gán; worker gom khung của
nhiều camera thành một lô, letterbox/chuẩn hoá NGAY TRÊN GPU (khung uint8 tải
lên rồi resize bằng torch — CPU không phải resize/đổi màu), chạy engine TensorRT
FP16 (hoặc PyTorch CUDA nếu chưa có/dựng lỗi), NMS, rồi trả box theo toạ độ gốc
của từng khung. Tracker (ByteTrack) vẫn là của từng camera, nằm ở
``PersonDetector`` — hub chỉ trả detection thô nên trạng thái track không lẫn.

Hai tầng gối đầu (xem ``MicroBatcher(finish_fn=...)``): tầng 1 gom + tải ảnh +
tiền xử lý lô N+1 trong lúc tầng 2 còn chờ GPU chạy lô N.
"""

import logging
import os
import threading
import time
from collections import deque
from typing import Dict, List, Optional

import numpy as np

from app import hw
from app.gpu_sched import GpuAssigner, MicroBatcher

logger = logging.getLogger("horus.yolo")

PAD_VALUE = 114.0 / 255.0  # giống LetterBox của ultralytics


def letterbox_params(h: int, w: int, size: int):
    """(ratio, new_h, new_w, pad_top, pad_left) — letterbox vuông ``size``, đệm
    giữa. Thuần số học, dùng cả để dịch box ngược về khung gốc."""
    r = min(size / h, size / w)
    nh, nw = int(round(h * r)), int(round(w * r))
    top = int(round((size - nh) / 2 - 0.1))
    left = int(round((size - nw) / 2 - 0.1))
    return r, nh, nw, top, left


def unletterbox_boxes(boxes: np.ndarray, meta, clip_hw) -> np.ndarray:
    """Box (n,>=4) theo toạ độ letterbox -> toạ độ khung gốc (cắt trong khung)."""
    r, _nh, _nw, top, left = meta
    out = boxes.copy()
    out[:, [0, 2]] = (out[:, [0, 2]] - left) / r
    out[:, [1, 3]] = (out[:, [1, 3]] - top) / r
    h, w = clip_hw
    out[:, [0, 2]] = out[:, [0, 2]].clip(0, w)
    out[:, [1, 3]] = out[:, [1, 3]].clip(0, h)
    return out


class _TorchRunner:
    """Lưới an toàn: PyTorch CUDA FP16 cùng giao diện với TrtRunner."""

    def __init__(self, model_path: str, gpu: int):
        import torch
        from ultralytics import YOLO
        self.device = torch.device("cuda", gpu)
        net = YOLO(model_path).model.fuse()
        self.net = net.to(self.device).half().eval()
        self.input_dtype = torch.float16
        self.max_batch = 1 << 30

    def __call__(self, x):
        import torch
        with torch.inference_mode():
            out = self.net(x)
        return out[0] if isinstance(out, (list, tuple)) else out


class YoloBackend:
    """Một GPU: model + MicroBatcher. ``submit(frame)`` -> Future[np.ndarray (n,6)]."""

    def __init__(self, gpu: int, model_path: str, imgsz: int, max_batch: int,
                 wait_ms: float, conf: float, iou: float, use_trt: bool,
                 cache_dir: str, person_class: int = 0):
        import torch
        self.torch = torch
        self.gpu = gpu
        self.device = torch.device("cuda", gpu)
        torch.cuda.set_device(gpu)
        self.imgsz = imgsz
        self.max_batch = max_batch
        self.conf, self.iou = conf, iou
        self.person_class = person_class
        self.model_path = model_path
        self.cache_dir = cache_dir
        self.stream = torch.cuda.Stream(device=self.device)
        self.backend_name = "pytorch"
        self._runner_lock = threading.Lock()
        self.runner = _TorchRunner(model_path, gpu)  # dùng được ngay; TRT thay sau
        self.infer_ms: deque = deque(maxlen=512)
        self.batch_hist: deque = deque(maxlen=512)
        self._warm(self.runner, (1, min(4, max_batch)))
        self.batcher = MicroBatcher(self._stage1, max_batch=max_batch, max_wait_s=wait_ms / 1000.0,
                                    name=f"yolo-gpu{gpu}", finish_fn=self._stage2)
        if use_trt:
            threading.Thread(target=self._upgrade_to_trt, name=f"trt-build-gpu{gpu}",
                             daemon=True).start()

    # -- TensorRT: dựng nền rồi đổi runner, camera không bị chặn lúc dựng --------
    def _upgrade_to_trt(self) -> None:
        try:
            from app import trt_engine
            if trt_engine.trt_version() is None:
                raise RuntimeError("không import được tensorrt")
            t0 = time.time()
            path = trt_engine.ensure_engine(self.model_path, self.cache_dir, self.gpu,
                                            self.imgsz, self.max_batch)
            runner = trt_engine.TrtRunner(str(path), self.gpu)
            self._warm(runner, (1, self.max_batch))
            with self._runner_lock:
                old, self.runner = self.runner, runner
                self.backend_name = "tensorrt-fp16"
            del old
            self.torch.cuda.empty_cache()
            logger.warning("[yolo] GPU%d: dùng TensorRT FP16 (%s, %.0fs)", self.gpu, path.name,
                           time.time() - t0)
            print(f"[YoloHub] GPU{self.gpu}: TensorRT FP16 sẵn sàng ({path.name}, {time.time() - t0:.0f}s)")
        except Exception as e:
            logger.error("[yolo] GPU%d: TensorRT KHÔNG dùng được, tiếp tục bằng PyTorch CUDA: %s",
                         self.gpu, e)
            print(f"[YoloHub] GPU{self.gpu}: TensorRT lỗi -> PyTorch CUDA FP16 ({e})")

    def _warm(self, runner, sizes) -> None:
        torch = self.torch
        with torch.cuda.stream(self.stream):
            for b in dict.fromkeys(sizes):
                b = min(b, runner.max_batch)
                x = torch.zeros((b, 3, self.imgsz, self.imgsz), dtype=runner.input_dtype,
                                device=self.device)
                for _ in range(2):
                    runner(x)
        self.stream.synchronize()

    # -- tầng 1: tải ảnh + letterbox trên GPU ------------------------------------
    def _stage1(self, frames: List[np.ndarray]):
        torch = self.torch
        F = torch.nn.functional
        S = self.imgsz
        with torch.cuda.stream(self.stream):
            dtype = self.runner.input_dtype
            batch = torch.full((len(frames), 3, S, S), PAD_VALUE, dtype=dtype, device=self.device)
            metas = []
            for i, f in enumerate(frames):
                h, w = f.shape[:2]
                meta = letterbox_params(h, w, S)
                _r, nh, nw, top, left = meta
                t = torch.from_numpy(np.ascontiguousarray(f)).to(self.device, non_blocking=True)
                t = t.permute(2, 0, 1).flip(0).unsqueeze(0).to(dtype).div_(255.0)  # BGR->RGB
                if (nh, nw) != (h, w):
                    t = F.interpolate(t, size=(nh, nw), mode="bilinear", align_corners=False)
                batch[i, :, top:top + nh, left:left + nw] = t[0]
                metas.append((meta, (h, w)))
            ev = torch.cuda.Event()
            ev.record(self.stream)
        return batch, metas, ev, time.perf_counter()

    # -- tầng 2: model + NMS + trả CPU -------------------------------------------
    def _stage2(self, handle):
        torch = self.torch
        from ultralytics.utils.nms import non_max_suppression
        batch, metas, ev, _t_prep = handle
        t0 = time.perf_counter()
        with torch.cuda.stream(self.stream):
            self.stream.wait_event(ev)
            with self._runner_lock:
                runner = self.runner
            parts = []
            for s in range(0, batch.shape[0], runner.max_batch):
                parts.append(runner(batch[s:s + runner.max_batch].contiguous()))
            pred = parts[0] if len(parts) == 1 else torch.cat(parts, 0)
            dets = non_max_suppression(pred.float(), self.conf, self.iou,
                                       classes=[self.person_class], max_det=300)
            cpu = [d.cpu() for d in dets]  # đồng bộ stream tại đây
        self.stream.synchronize()
        out = []
        for d, (meta, hw_) in zip(cpu, metas):
            arr = d.numpy().astype(np.float32).reshape(-1, 6)
            if len(arr):
                arr[:, :4] = unletterbox_boxes(arr[:, :4], meta, hw_)
            out.append(arr)
        self.infer_ms.append((time.perf_counter() - t0) * 1000.0)
        self.batch_hist.append(len(out))
        return out

    def submit(self, frame: np.ndarray):
        return self.batcher.submit(frame)

    def stats(self) -> dict:
        ms = sorted(self.infer_ms)
        s = self.batcher.stats()
        s.update({
            "gpu": self.gpu, "backend": self.backend_name,
            "exec_ms_p50": round(ms[len(ms) // 2], 1) if ms else 0.0,
            "exec_ms_p95": round(ms[int(len(ms) * 0.95)], 1) if ms else 0.0,
        })
        return s


class YoloHub:
    """Singleton: gán camera -> GPU, tạo YoloBackend theo GPU khi cần."""

    _inst: Optional["YoloHub"] = None
    _inst_lock = threading.Lock()

    def __init__(self):
        s = hw.settings()
        self.settings = s
        self.assigner = GpuAssigner(s.gpus)
        self.backends: Dict[int, YoloBackend] = {}
        self._lock = threading.Lock()
        self._model_path = os.environ.get("YOLO_MODEL", "").strip() or s.yolo_model
        import atexit
        atexit.register(self.shutdown)
        print(f"[YoloHub] GPU {list(s.gpus)} | batch<= {s.yolo_max_batch} | trt={s.yolo_trt} | "
              f"imgsz={s.yolo_imgsz}")

    def shutdown(self) -> None:
        """Dừng worker và nhả model TRƯỚC khi interpreter thoát (tránh segfault lúc
        thoát khi luồng daemon còn chạy CUDA/TensorRT)."""
        for be in list(self.backends.values()):
            try:
                be.batcher.stop()
                be.runner = None
            except Exception:
                pass
        self.backends = {}

    @classmethod
    def get(cls) -> "YoloHub":
        with cls._inst_lock:
            if cls._inst is None:
                cls._inst = YoloHub()
            return cls._inst

    @classmethod
    def reset(cls) -> None:
        with cls._inst_lock:
            cls._inst = None

    def backend(self, gpu: int, conf: float, iou: float, imgsz: Optional[int] = None) -> YoloBackend:
        with self._lock:
            be = self.backends.get(gpu)
            if be is None:
                s = self.settings
                be = YoloBackend(gpu, self._model_path, imgsz or s.yolo_imgsz, s.yolo_max_batch,
                                 s.batch_wait_ms, conf, iou, s.yolo_trt, s.trt_cache_dir)
                self.backends[gpu] = be
            return be

    def attach(self, token, conf: float, iou: float, imgsz: Optional[int] = None):
        """Gán GPU cho một detector (``token`` duy nhất) -> (gpu, backend)."""
        gpu = self.assigner.acquire(token)
        return gpu, self.backend(gpu, conf, iou, imgsz)

    def detach(self, token) -> None:
        self.assigner.release(token)

    def stats(self) -> dict:
        return {"loads": self.assigner.loads(),
                "gpus": {g: b.stats() for g, b in self.backends.items()}}
