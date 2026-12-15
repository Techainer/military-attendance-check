"""Đường xử lý trên GPU (NVDEC / motion / canh mặt / nvJPEG) và LUI VỀ CPU — chạy được
không cần GPU (tensor CPU đóng vai tensor CUDA).

Chạy: uv run python tests/test_gpu_e2e.py
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
import numpy as np
import torch

import app.video_processor as vp
from app import gpu_frame, gpu_jpeg, nvdec
from app.gpu_frame import GpuFrame, LazyOverlayFrame, to_numpy

failures = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"   {extra}" if extra and not cond else ""))
    if not cond:
        failures.append(name)


rng = np.random.default_rng(0)
bgr = rng.integers(0, 255, (120, 200, 3), dtype=np.uint8)
rgb_chw = torch.from_numpy(np.ascontiguousarray(bgr[:, :, ::-1])).permute(2, 0, 1).contiguous()
gf = GpuFrame(rgb_chw)

print("GpuFrame")
check("shape giống ndarray", gf.shape == (120, 200, 3) and gf.shape[:2] == (120, 200))
check("cpu() = BGR gốc", np.array_equal(gf.cpu(), bgr))
check("cpu() nhớ lại (không tải lần hai)", gf.cpu() is gf.cpu())
check("np.asarray ra BGR", np.array_equal(np.asarray(gf), bgr))
crop = gf[10:50, 20:80]
check("cắt vùng là GpuFrame đúng cỡ", isinstance(crop, GpuFrame) and crop.shape == (40, 60, 3))
check("cắt vùng khớp numpy", np.array_equal(crop.cpu(), bgr[10:50, 20:80]))
check("copy() là numpy ghi được", isinstance(gf.copy(), np.ndarray) and gf.copy().flags.writeable)
check("crop_frame: ndarray -> chép, GpuFrame -> view",
      gpu_frame.crop_frame(bgr, 0, 0, 10, 10).base is None and isinstance(gpu_frame.crop_frame(gf, 0, 0, 10, 10), GpuFrame))
rz = gf.resize(100, 60)
ref = cv2.resize(bgr, (100, 60), interpolation=cv2.INTER_AREA)
check("resize area gần cv2.INTER_AREA", rz.shape == (60, 100, 3) and
      np.abs(rz.cpu().astype(int) - ref.astype(int)).mean() < 2.0)

print("LazyOverlayFrame")
calls = []
lazy = LazyOverlayFrame(gf, {"x": 1}, lambda img, r: (calls.append(1), img)[1])
check("chưa dựng khi chưa cần", not calls)
check("get() dựng đúng một lần", lazy.get().shape == bgr.shape and lazy.get() is lazy.get() and len(calls) == 1)
check("to_numpy nhận mọi loại", to_numpy(bgr) is bgr and to_numpy(None) is None and
      to_numpy(gf).shape == bgr.shape and to_numpy(lazy).shape == bgr.shape)

print("MotionGate trên GPU khớp CPU")
cpu_gate, gpu_gate = vp.MotionGate(), vp.MotionGate()
seq_cpu, seq_gpu = [], []
base = rng.integers(0, 255, (240, 320, 3), dtype=np.uint8)
for i in range(12):
    f = base.copy()
    if i >= 6:                       # từ khung 6 có vật chuyển động
        f[40:200, 50 + i * 8:150 + i * 8] = 255
    seq_cpu.append(cpu_gate.update(f))
    t = torch.from_numpy(np.ascontiguousarray(f[:, :, ::-1])).permute(2, 0, 1).contiguous()
    seq_gpu.append(gpu_gate.update(GpuFrame(t)))
check("cùng quyết định có/không động", seq_cpu == seq_gpu, f"{seq_cpu} vs {seq_gpu}")
check("có phát hiện động và có khung tĩnh", any(seq_gpu) and not all(seq_gpu))
gpu_gate.reset()
check("reset bỏ nền GPU", gpu_gate._avg_gpu is None)

print("Canh mặt (warp affine) trên GPU")
src = rng.integers(0, 255, (300, 400, 3), dtype=np.uint8)
src = cv2.GaussianBlur(src, (0, 0), 3)
M = np.array([[0.8, 0.15, 12.0], [-0.15, 0.8, 30.0]], np.float64)
ref = cv2.warpAffine(src, M, (112, 112), borderValue=0.0)
t = torch.from_numpy(np.ascontiguousarray(src[:, :, ::-1])).permute(2, 0, 1).contiguous()
out = gpu_frame.warp_affine_batch(t, M[None], 112)[0].round().clamp(0, 255).byte().flip(0).permute(1, 2, 0).numpy()
check("gần cv2.warpAffine", np.abs(out.astype(int) - ref.astype(int)).mean() < 1.5,
      f"mean abs diff {np.abs(out.astype(int) - ref.astype(int)).mean():.2f}")

print("Giải mã: chọn NVDEC hay CPU")
os.environ["VIDEO_DECODER"] = "cpu"
nvdec.reset_for_tests()
check("VIDEO_DECODER=cpu -> không NVDEC", not nvdec.should_use("rtsp://x/y") and nvdec.make_reader("rtsp://x/y") is None)
os.environ["VIDEO_DECODER"] = "auto"
nvdec.reset_for_tests()
check("tệp cục bộ không dùng NVDEC", not nvdec.should_use("/tmp/a.mp4"))
os.environ["VIDEO_DECODER"] = "bogus"
check("mode lạ -> auto", nvdec.mode() == "auto")
os.environ["VIDEO_DECODER"] = "auto"
nvdec._probe = lambda: (False, "giả lập: thiếu libnvcuvid")
nvdec.reset_for_tests()
check("thiếu thư viện -> rơi về CPU, không ném lỗi", nvdec.should_use("rtsp://x/y") is False)
nvdec._probe = lambda: (True, "giả")
nvdec.reset_for_tests()
os.environ["NVDEC_AUTO_MAX_CORES"] = "100000"
check("probe ok -> NVDEC", nvdec.should_use("rtsp://x/y") is True)
os.environ["NVDEC_AUTO_MAX_CORES"] = "0"
check("auto + máy nhiều nhân -> CPU", nvdec.should_use("rtsp://x/y") is False)
os.environ["VIDEO_DECODER"] = "nvdec"
check("nvdec ép bật dù nhiều nhân", nvdec.should_use("rtsp://x/y") is True)
os.environ["VIDEO_DECODER"] = "auto"
os.environ.pop("NVDEC_AUTO_MAX_CORES")
cmd = nvdec.ffmpeg_cmd("rtsp://u:p@cam/s")
check("RTSP ép TCP, chỉ copy không giải mã", "-rtsp_transport" in cmd and cmd[cmd.index("-rtsp_transport") + 1] == "tcp"
      and "copy" in cmd and "-re" not in cmd)
check("tệp lặp vô hạn khi loop", "-stream_loop" in nvdec.ffmpeg_cmd("/a.mp4", loop=True))
nvdec.reset_for_tests()
os.environ.pop("VIDEO_DECODER", None)

print("nvJPEG tắt được, lớp phủ vẽ trên bản nhỏ")
os.environ["GPU_JPEG"] = "0"
check("GPU_JPEG=0 -> enabled() False", gpu_jpeg.enabled() is False)
big = rng.integers(0, 255, (1080, 1920, 3), dtype=np.uint8)
gbig = GpuFrame(torch.from_numpy(np.ascontiguousarray(big[:, :, ::-1])).permute(2, 0, 1).contiguous())
result = {"zones": [], "tracks": [{"box": (400, 300, 700, 900), "confidence": 0.9, "in_zone": True,
                                    "occluded": False, "intrusion": False, "identity": None, "track_id": 1}],
          "matched_face_boxes": [(450, 320, 520, 400)], "hud": {"camera_name": "CAM", "time_str": "t",
                                                               "stat_line": "s", "source_label": "src"}}
ov, cl = vp._render_pair(gbig, result)
dec = cv2.imdecode(np.frombuffer(ov, np.uint8), cv2.IMREAD_COLOR)
check("JPEG luồng bản GPU thu về 960px", dec is not None and dec.shape[1] == vp.STREAM_MAX_WIDTH, str(None if dec is None else dec.shape))
ov2, cl2 = vp._render_pair(big, result)
d2 = cv2.imdecode(np.frombuffer(ov2, np.uint8), cv2.IMREAD_COLOR)
check("cùng kích thước với đường numpy", d2.shape == dec.shape)
sr = vp._scale_result(result, 0.5)
check("scale box theo tỉ lệ", sr["tracks"][0]["box"] == (200, 150, 350, 450) and result["tracks"][0]["box"][0] == 400)
vp.publish_frame("t_gpu", None, None, raw=gbig, result=None)
check("lấy ảnh theo yêu cầu từ khung GPU", vp.get_frame("t_gpu", overlay=False) is not None)
os.environ.pop("GPU_JPEG", None)

print()
if failures:
    print(f"{len(failures)} FAIL: {failures}")
    sys.exit(1)
print("OK")
