"""Benchmark cả đường ống (giải mã -> motion -> YOLO -> mặt -> dựng JPEG luồng xem)
cho N camera giả, so sánh giải mã CPU (cv2/FFMPEG) với NVDEC (khung ở GPU), kèm %CPU
(tiến trình + ffmpeg con) và thời gian từng chặng.

Mỗi camera phát lặp một tệp H.264/HEVC đúng nhịp thời gian thực của tệp (như camera
thật), AI chạy ở --fps, luồng xem dựng ở --stream-fps.

  python scripts/bench_e2e.py --decode nvdec --video h264_1080p.mp4 --cams 16 --fps 10 --secs 25
  python scripts/bench_e2e.py --decode cpu   --video h264_1080p.mp4 --cams 16 --fps 10 --secs 25
Biến môi trường như app thật: AI_TRT, AI_GPUS, FACE_GPU_PIPELINE, GPU_JPEG, ...
"""
import argparse, asyncio, os, subprocess, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2, numpy as np


def gpu_stats():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=index,utilization.gpu,memory.used,utilization.decoder",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout
        return [tuple(int(float(x)) for x in l.split(",")) for l in out.strip().splitlines()]
    except Exception:
        return []


def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(len(v) * p))] if v else 0.0


def make_cpu_loop_reader(path):
    """Reader CPU giống RTSPStreamReader (cv2.CAP_FFMPEG) nhưng lặp tệp, phát đúng nhịp."""
    from app.video_processor import FrameSource

    class R(FrameSource):
        def __init__(self):
            super().__init__()
            self.cap = cv2.VideoCapture(path, cv2.CAP_FFMPEG)
            self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 15.0
            self._stop = False

        def start(self):
            self.started = True
            threading.Thread(target=self._run, daemon=True).start()
            return self

        def _run(self):
            nxt = time.monotonic()
            while not self._stop:
                ok, f = self.cap.read()
                if not ok:
                    self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    continue
                self._publish(f)
                nxt += 1.0 / self.fps
                d = nxt - time.monotonic()
                if d > 0:
                    time.sleep(d)
                else:
                    nxt = time.monotonic()

        def stop(self):
            self._stop = True
            time.sleep(0.05)
            self.cap.release()
    return R()


async def cam_loop(i, reader, det, fe, gate, fps, stream_fps, t_end, st, record):
    import app.video_processor as vp
    period, nxt = 1.0 / fps, time.perf_counter()
    next_render = time.perf_counter()
    last_seq = -1
    result = {"zones": [], "tracks": [{"box": (400, 300, 700, 900), "confidence": 0.9, "in_zone": True,
                                        "occluded": False, "intrusion": False, "identity": None, "track_id": 1}],
              "matched_face_boxes": [], "hud": {"camera_name": f"CAM{i}", "time_str": "t", "stat_line": "s",
                                                "source_label": "bench"}}

    async def timed(key, coro):
        t = time.perf_counter()
        r = await coro
        if record:
            st[key].append((time.perf_counter() - t) * 1000)
        return r

    while time.perf_counter() < t_end:
        ok, frame, seq, cap_ts = reader.read()
        if not ok or seq == last_seq:
            await asyncio.sleep(0.005)
            continue
        last_seq = seq
        nxt += period
        t0 = time.perf_counter()
        if record:
            st["frame_age"].append((time.monotonic() - cap_ts) * 1000)
        tm = time.perf_counter()
        gate.update(frame)
        if record:
            st["motion"].append((time.perf_counter() - tm) * 1000)
        coros = [timed("yolo", det.detect_persons_async(frame, (0, 0)))]
        if fe is not None:
            coros.append(timed("face", asyncio.to_thread(fe.recognize_faces_in_frame, frame, det.gpu)))
        await asyncio.gather(*coros)
        if not NO_RENDER and time.perf_counter() >= next_render:
            next_render += 1.0 / stream_fps
            await timed("render", asyncio.to_thread(vp._render_pair, frame, result))
        if record:
            st["total"].append((time.perf_counter() - t0) * 1000)
            st["done"][i] += 1
        d = nxt - time.perf_counter()
        if d > 0:
            await asyncio.sleep(d)
        else:
            nxt = time.perf_counter()


NO_RENDER = False


def cpu_seconds(proc):
    import psutil
    t = proc.cpu_times()
    tot = t.user + t.system
    kids = 0.0
    for c in proc.children(recursive=True):
        try:
            ct = c.cpu_times()
            kids += ct.user + ct.system
        except psutil.Error:
            pass
    return tot, kids


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--decode", choices=["cpu", "nvdec"], default="nvdec")
    ap.add_argument("--cams", type=int, default=8); ap.add_argument("--fps", type=int, default=10)
    ap.add_argument("--stream-fps", type=int, default=5)
    ap.add_argument("--secs", type=int, default=25); ap.add_argument("--video", required=True)
    ap.add_argument("--no-face", action="store_true"); ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args()
    global NO_RENDER
    NO_RENDER = a.no_render
    import psutil, concurrent.futures
    asyncio.get_running_loop().set_default_executor(concurrent.futures.ThreadPoolExecutor(128))
    from app import hw, nvdec
    from app.detector import PersonDetector
    from app.video_processor import MotionGate
    print(hw.describe())
    os.environ["VIDEO_DECODER"] = "nvdec" if a.decode == "nvdec" else "cpu"
    if a.decode == "nvdec" and not nvdec.available():
        sys.exit("NVDEC không dùng được trên máy này (xem log [Decoder])")
    fe = None
    if not a.no_face:
        from app.face_engine import FaceEngine
        import tempfile
        fe = FaceEngine(data_dir=tempfile.mkdtemp())
        fe.registered_faces = [{"id": "x"}]
        fe.recognize_faces_in_frame = lambda f, gpu=None: fe._faces(f, gpu)
    dets = [PersonDetector(camera_id=f"cam{i}") for i in range(a.cams)]
    from app.yolo_hub import YoloHub
    for _ in range(900):
        stt = YoloHub.get().stats()["gpus"] if dets[0]._backend else {}
        if all(g["backend"] != "pytorch" for g in stt.values()) or not hw.settings().yolo_trt:
            break
        await asyncio.sleep(1)
    print("backends:", {g: s["backend"] for g, s in (YoloHub.get().stats()["gpus"].items() if dets[0]._backend else {})},
          "gpu assign:", [d.gpu for d in dets], "decode:", a.decode)
    readers = []
    for i, d in enumerate(dets):
        r = nvdec.NvdecStreamReader(a.video, d.gpu or 0, loop=True) if a.decode == "nvdec" else make_cpu_loop_reader(a.video)
        r.start(); readers.append(r)
    gates = [MotionGate() for _ in dets]
    mk = lambda: {"yolo": [], "face": [], "motion": [], "render": [], "total": [], "frame_age": [], "done": [0] * a.cams}
    warm = time.perf_counter() + 6
    await asyncio.gather(*[cam_loop(i, readers[i], d, fe, gates[i], a.fps, a.stream_fps, warm, mk(), False)
                           for i, d in enumerate(dets)])
    proc = psutil.Process()
    c0, k0 = cpu_seconds(proc)
    st = mk()
    t0 = time.perf_counter(); t_end = t0 + a.secs
    gs = []
    sys0 = psutil.cpu_times()
    async def sampler():
        while time.perf_counter() < t_end:
            gs.append(gpu_stats()); await asyncio.sleep(1)
    await asyncio.gather(sampler(), *[cam_loop(i, readers[i], d, fe, gates[i], a.fps, a.stream_fps, t_end, st, True)
                                      for i, d in enumerate(dets)])
    el = time.perf_counter() - t0
    c1, k1 = cpu_seconds(proc)
    cap_fps = sum(r.capture_rate.rate() for r in readers) / len(readers)
    done = sorted(n / el for n in st["done"])
    print(f"RESULT decode={a.decode} cams={a.cams} ai_fps={a.fps} per_cam_fps min/med/max="
          f"{done[0]:.1f}/{done[len(done)//2]:.1f}/{done[-1]:.1f} total_fps={sum(st['done'])/el:.0f} "
          f"capture_fps/cam={cap_fps:.1f}")
    print(f"  CPU: python={100*(c1-c0)/el:.0f}% children(ffmpeg)={100*(k1-k0)/el:.0f}% "
          f"total={100*(c1-c0+k1-k0)/el:.0f}% (100%=1 core, host {os.cpu_count()} cores)")
    for k in ("frame_age", "motion", "yolo", "face", "render", "total"):
        v = st[k]
        if v:
            print(f"  {k:9s} p50={pct(v,.5):7.1f}ms p95={pct(v,.95):7.1f}ms n={len(v)}")
    if gs:
        for g in range(len(gs[0])):
            u = [s[g][1] for s in gs if len(s) > g]; m = max(s[g][2] for s in gs if len(s) > g)
            dc = [s[g][3] for s in gs if len(s) > g and len(s[g]) > 3]
            print(f"  gpu{g}: util avg {sum(u)/len(u):.0f}% mem {m}MiB nvdec util avg {sum(dc)/max(1,len(dc)):.0f}%")
    if dets[0]._backend:
        print("  hub:", YoloHub.get().stats()["gpus"])
    for r in readers:
        r.stop()
    os._exit(0)

asyncio.run(main())
