"""YOLO -> ONNX -> TensorRT FP16 engine: dựng, cache theo GPU, và chạy.

Engine TensorRT gắn với kiến trúc GPU (sm_xx) + phiên bản TensorRT nên KHÔNG
mang từ máy này sang máy khác được: dựng ngay trên máy đích ở lần chạy đầu (hoặc
bằng ``python -m app.trt_engine warm``), lưu vào ``TRT_CACHE_DIR`` (mặc định
data/models/trt, nằm trong volume ./data) với khoá = tên GPU + bản TRT + imgsz +
batch tối đa. Không cần Internet: ONNX xuất từ .pt có sẵn trong image bằng
ultralytics (gói ``onnx`` cài sẵn), engine dựng bằng thư viện ``tensorrt`` cài sẵn.

Dựng chạy trong tiến trình con (``python -m app.trt_engine build``) để: bộ nhớ
dựng được trả hết khi xong, lỗi/crash của TensorRT không kéo sập app, và có thể
đặt thời hạn. Có khoá file nên hai tiến trình/GPU cùng khoá không dựng đôi.
"""

import argparse
import fcntl
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger("horus.trt")


# ------------------------------------------------------------------ khoá cache

def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()


def engine_key(model_stem: str, gpu_name: str, trt_version: str, imgsz: int,
               max_batch: int, half: bool = True) -> str:
    """Tên tệp engine. Thuần chuỗi để test được không cần GPU."""
    return (f"{slug(model_stem)}_{slug(gpu_name)}_trt{slug(trt_version)}"
            f"_s{int(imgsz)}_b{int(max_batch)}_{'fp16' if half else 'fp32'}")


def gpu_name(index: int = 0) -> str:
    try:
        import torch
        return torch.cuda.get_device_name(index)
    except Exception:
        return "unknown-gpu"


def trt_version() -> Optional[str]:
    try:
        import tensorrt as trt
        return trt.__version__
    except Exception:
        return None


def cache_paths(cache_dir: str, model_path: str, gpu_index: int, imgsz: int,
                max_batch: int) -> tuple:
    ver = trt_version() or "none"
    key = engine_key(Path(model_path).stem, gpu_name(gpu_index), ver, imgsz, max_batch)
    d = Path(cache_dir)
    return d / f"{key}.engine", d / f"{Path(model_path).stem}_s{imgsz}_dyn.onnx", d / f"{key}.lock"


# ------------------------------------------------------------------ dựng

def build_engine(model_path: str, engine_path: Path, onnx_path: Path, imgsz: int,
                 max_batch: int, gpu_index: int = 0, workspace_gb: int = 4) -> Path:
    """Dựng engine FP16 batch động 1..max_batch, H/W cố định = imgsz."""
    import tensorrt as trt
    import torch

    engine_path.parent.mkdir(parents=True, exist_ok=True)
    torch.cuda.set_device(gpu_index)
    t0 = time.time()

    if not onnx_path.exists():
        from ultralytics import YOLO
        logger.info("[trt] xuất ONNX từ %s (imgsz=%d, batch động)", model_path, imgsz)
        out = YOLO(model_path).export(format="onnx", imgsz=imgsz, dynamic=True, simplify=False,
                                      opset=17, half=False, device=gpu_index, verbose=False)
        shutil.move(str(out), str(onnx_path))

    tlog = trt.Logger(trt.Logger.WARNING)
    builder = trt.Builder(tlog)
    network = builder.create_network(0)  # TRT10: explicit batch mặc định
    parser = trt.OnnxParser(network, tlog)
    if not parser.parse_from_file(str(onnx_path)):
        errs = "; ".join(str(parser.get_error(i)) for i in range(parser.num_errors))
        raise RuntimeError(f"không đọc được ONNX: {errs}")
    config = builder.create_builder_config()
    config.set_memory_pool_limit(trt.MemoryPoolType.WORKSPACE, workspace_gb << 30)
    config.set_flag(trt.BuilderFlag.FP16)
    profile = builder.create_optimization_profile()
    opt_b = max(1, max_batch // 2)
    for i in range(network.num_inputs):
        name = network.get_input(i).name
        profile.set_shape(name, (1, 3, imgsz, imgsz), (opt_b, 3, imgsz, imgsz),
                          (max_batch, 3, imgsz, imgsz))
    config.add_optimization_profile(profile)
    logger.info("[trt] dựng engine FP16 batch 1..%d @%d (TensorRT %s) — vài phút, chỉ lần đầu",
                max_batch, imgsz, trt.__version__)
    blob = builder.build_serialized_network(network, config)
    if blob is None:
        raise RuntimeError("TensorRT build_serialized_network trả None")
    tmp = engine_path.with_suffix(".tmp")
    tmp.write_bytes(bytes(blob))
    os.replace(tmp, engine_path)
    engine_path.with_suffix(".json").write_text(json.dumps({
        "model": model_path, "imgsz": imgsz, "max_batch": max_batch, "trt": trt.__version__,
        "gpu": gpu_name(gpu_index), "build_s": round(time.time() - t0, 1),
    }))
    logger.info("[trt] xong %s (%.0fs, %.1f MB)", engine_path.name, time.time() - t0,
                engine_path.stat().st_size / 1e6)
    return engine_path


def ensure_engine(model_path: str, cache_dir: str, gpu_index: int, imgsz: int,
                  max_batch: int, timeout_s: int = 1800) -> Path:
    """Trả đường dẫn engine hợp lệ, dựng (trong tiến trình con) nếu chưa có."""
    engine, onnx_path, lock = cache_paths(cache_dir, model_path, gpu_index, imgsz, max_batch)
    if engine.exists():
        return engine
    engine.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "w") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)  # tiến trình khác dựng xong thì ta dùng luôn
        if engine.exists():
            return engine
        cmd = [sys.executable, "-m", "app.trt_engine", "build", "--model", model_path,
               "--cache", cache_dir, "--gpu", str(gpu_index), "--imgsz", str(imgsz),
               "--batch", str(max_batch)]
        logger.info("[trt] chạy dựng engine: %s", " ".join(cmd))
        r = subprocess.run(cmd, timeout=timeout_s, capture_output=True, text=True)
        if r.returncode != 0 or not engine.exists():
            tail = (r.stdout + r.stderr)[-1500:]
            raise RuntimeError(f"dựng engine thất bại (rc={r.returncode}): {tail}")
    return engine


# ------------------------------------------------------------------ chạy

class TrtRunner:
    """Chạy engine với tensor torch (cùng stream torch), batch động."""

    def __init__(self, engine_path: str, gpu_index: int = 0):
        import tensorrt as trt
        import torch
        self.torch = torch
        self.device = torch.device("cuda", gpu_index)
        torch.cuda.set_device(gpu_index)
        self.trt = trt
        rt = trt.Runtime(trt.Logger(trt.Logger.WARNING))
        self.engine = rt.deserialize_cuda_engine(Path(engine_path).read_bytes())
        if self.engine is None:
            raise RuntimeError(f"không nạp được engine {engine_path}")
        self.context = self.engine.create_execution_context()
        names = [self.engine.get_tensor_name(i) for i in range(self.engine.num_io_tensors)]
        self.in_name = next(n for n in names if self.engine.get_tensor_mode(n) == trt.TensorIOMode.INPUT)
        self.out_name = next(n for n in names if self.engine.get_tensor_mode(n) == trt.TensorIOMode.OUTPUT)
        self.max_batch = self.engine.get_tensor_profile_shape(self.in_name, 0)[2][0]
        self._out_dtype = {trt.DataType.HALF: torch.float16, trt.DataType.FLOAT: torch.float32}[
            self.engine.get_tensor_dtype(self.out_name)]
        self._in_dtype = {trt.DataType.HALF: torch.float16, trt.DataType.FLOAT: torch.float32}[
            self.engine.get_tensor_dtype(self.in_name)]

    @property
    def input_dtype(self):
        return self._in_dtype

    def __call__(self, x):
        torch = self.torch
        assert x.is_cuda and x.dtype == self._in_dtype and x.is_contiguous()
        b = x.shape[0]
        self.context.set_input_shape(self.in_name, tuple(x.shape))
        out_shape = tuple(self.context.get_tensor_shape(self.out_name))
        out = torch.empty(out_shape, dtype=self._out_dtype, device=self.device)
        self.context.set_tensor_address(self.in_name, x.data_ptr())
        self.context.set_tensor_address(self.out_name, out.data_ptr())
        stream = torch.cuda.current_stream(self.device)
        if not self.context.execute_async_v3(stream.cuda_stream):
            raise RuntimeError(f"TensorRT execute_async_v3 thất bại (batch {b})")
        return out


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.trt_engine")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("build", "warm"):
        p = sub.add_parser(name)
        p.add_argument("--model", default=os.environ.get("YOLO_MODEL", "yolo11s.pt"))
        p.add_argument("--cache", default=os.environ.get("TRT_CACHE_DIR", "data/models/trt"))
        p.add_argument("--gpu", type=int, default=0)
        p.add_argument("--imgsz", type=int, default=0)
        p.add_argument("--batch", type=int, default=0)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if a.cmd == "warm":
        from app import hw
        s = hw.settings()
        imgsz = a.imgsz or s.yolo_imgsz
        batch = a.batch or s.yolo_max_batch
        for g in s.gpus:
            e = ensure_engine(a.model, a.cache, g, imgsz, batch)
            print(f"[warm] gpu{g}: {e}")
        if s.face_trt:
            import tempfile
            from app.face_engine import FaceEngine
            fe = FaceEngine(data_dir=tempfile.mkdtemp())
            print("[warm] InsightFace:", fe.wait_trt_ready())
            fe.close()
        sys.stdout.flush()
        return 0
    engine, onnx_path, _lock = cache_paths(a.cache, a.model, a.gpu, a.imgsz, a.batch)
    build_engine(a.model, engine, onnx_path, a.imgsz, a.batch, a.gpu)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
