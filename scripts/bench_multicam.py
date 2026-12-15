"""Benchmark pipeline AI thật (YOLO + ByteTrack + InsightFace) với N camera giả.

Mỗi camera là một luồng đọc vòng tròn từ tệp video (hoặc khung sinh sẵn nếu không
có), gọi đúng PersonDetector.detect_persons_async + FaceEngine.recognize_faces_in_frame
ở nhịp --fps. In fps thực mỗi camera, độ trễ p50/p95, GPU util/mem, CPU.

  python scripts/bench_multicam.py --cams 16 --fps 10 --secs 30 [--video x.mp4]
  Biến môi trường như app thật: AI_TRT=0/1, YOLO_BATCH=0/1, AI_GPUS=0,1, YOLO_IMGSZ...
"""
import argparse, asyncio, os, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2, numpy as np


def gpu_stats():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=index,utilization.gpu,memory.used",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout
        return [tuple(int(x) for x in l.split(",")) for l in out.strip().splitlines()]
    except Exception:
        return []


def load_frames(video, w, h, n=60):
    frames = []
    if video and os.path.exists(video):
        cap = cv2.VideoCapture(video)
        while len(frames) < n:
            ok, f = cap.read()
            if not ok:
                break
            frames.append(cv2.resize(f, (w, h)))
    if not frames:
        rng = np.random.default_rng(0)
        base = rng.integers(0, 255, (h, w, 3), dtype=np.uint8)
        for i in range(n):
            f = base.copy()
            cv2.rectangle(f, (100 + i * 5, 200), (260 + i * 5, 620), (30, 120, 200), -1)
            cv2.circle(f, (180 + i * 5, 250), 40, (200, 200, 220), -1)
            frames.append(f)
    return frames


async def cam_loop(i, det, fe, frames, fps, t_end, lat, done, gate=None):
    period, nxt, k = 1.0 / fps, time.perf_counter(), i * 7
    while time.perf_counter() < t_end:
        f = frames[k % len(frames)]; k += 1
        if gate is not None:  # MotionGate thật của app: cảnh tĩnh -> hạ về AI_IDLE_FPS
            from app.video_processor import AI_IDLE_FPS
            period = 1.0 / (fps if gate.update(f) else AI_IDLE_FPS)
        nxt += period
        t0 = time.perf_counter()
        coros = [det.detect_persons_async(f, (0, 0))]
        if fe is not None:
            coros.append(asyncio.to_thread(fe.recognize_faces_in_frame, f, det.gpu))
        await asyncio.gather(*coros)
        lat.append((time.perf_counter() - t0) * 1000); done[i] += 1
        d = nxt - time.perf_counter()
        if d > 0:
            await asyncio.sleep(d)
        else:
            nxt = time.perf_counter()  # không theo kịp: bỏ nợ, đo fps thực


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cams", type=int, default=8); ap.add_argument("--fps", type=int, default=10)
    ap.add_argument("--secs", type=int, default=30); ap.add_argument("--video", default="")
    ap.add_argument("--width", type=int, default=1920); ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--no-face", action="store_true")
    ap.add_argument("--static", action="store_true", help="cảnh tĩnh (1 khung lặp lại) + motion gating")
    a = ap.parse_args()
    import psutil, concurrent.futures
    asyncio.get_running_loop().set_default_executor(concurrent.futures.ThreadPoolExecutor(128))
    from app import hw
    from app.detector import PersonDetector
    print(hw.describe())
    fe = None
    if not a.no_face:
        from app.face_engine import FaceEngine
        import tempfile
        fe = FaceEngine(data_dir=tempfile.mkdtemp())
        fe.registered_faces = [{"id": "x"}]  # để không thoát sớm
        fe._gallery = lambda: np.zeros((1, 512), np.float32) if False else None
    frames = load_frames(a.video, a.width, a.height)
    if a.static:
        frames = frames[:1]
    dets = [PersonDetector(camera_id=f"cam{i}") for i in range(a.cams)]
    if fe is not None:
        # recognize_faces_in_frame thoát sớm nếu không có CSDL: gọi thẳng app.get để đo đúng tải mặt
        orig = fe.app_for
        fe.recognize_faces_in_frame = lambda f, gpu=None: fe._faces(f, gpu)
    # chờ engine TRT dựng xong (nếu bật) rồi khởi động nóng
    from app.yolo_hub import YoloHub
    for _ in range(900):
        st = YoloHub.get().stats()["gpus"] if dets[0]._backend else {}
        if all(g["backend"] != "pytorch" for g in st.values()) or not hw.settings().yolo_trt:
            break
        await asyncio.sleep(1)
    print("backends:", {g: s["backend"] for g, s in (YoloHub.get().stats()["gpus"].items() if dets[0]._backend else {})},
          "gpu assign:", [d.gpu for d in dets])
    from app.video_processor import MotionGate as MG
    lat, done = [], [0] * a.cams
    warm = time.perf_counter() + 5
    await asyncio.gather(*[cam_loop(i, d, fe, frames, a.fps, warm, [], [0] * a.cams) for i, d in enumerate(dets)])
    proc = psutil.Process(); proc.cpu_percent(None)
    t0 = time.perf_counter(); t_end = t0 + a.secs
    gs = []
    async def sampler():
        while time.perf_counter() < t_end:
            gs.append(gpu_stats()); await asyncio.sleep(1)
    await asyncio.gather(sampler(), *[cam_loop(i, d, fe, frames, a.fps, t_end, lat, done, MG() if a.static else None) for i, d in enumerate(dets)])
    el = time.perf_counter() - t0
    cpu = proc.cpu_percent(None)
    fps = sorted(n / el for n in done)
    l = sorted(lat)
    print(f"RESULT cams={a.cams} target_fps={a.fps} per_cam_fps min/med/max="
          f"{fps[0]:.1f}/{fps[len(fps)//2]:.1f}/{fps[-1]:.1f} total_fps={sum(done)/el:.0f} "
          f"lat_p50={l[len(l)//2]:.0f}ms p95={l[int(len(l)*.95)]:.0f}ms cpu={cpu:.0f}%(of 100/core)")
    if gs:
        for g in range(len(gs[0])):
            u = [s[g][1] for s in gs if len(s) > g]; m = max(s[g][2] for s in gs if len(s) > g)
            print(f"  gpu{g}: util avg {sum(u)/len(u):.0f}% mem {m}MiB")
    if dets[0]._backend:
        print("  hub:", YoloHub.get().stats()["gpus"])

asyncio.run(main())
