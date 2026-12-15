"""InsightFace + TensorRT EP không chặn pipeline.

TensorRT EP dựng engine LAZY ở lần ``run`` đầu (vài chục giây - vài phút) và dựng
lại nếu gặp hình dạng ngoài profile. Nên: model chạy NGAY bằng session CUDA; một
luồng nền dựng session TensorRT với profile cố định, chạy thử ở các hình dạng
biên (det 1xDxD; rec batch 1/opt/max), rồi mới đổi ``SwitchSession`` sang
TensorRT. Lỗi ở bất kỳ bước nào -> giữ CUDA, ghi log, không ném lỗi ra pipeline.
Phần này thuần Python (nhận hàm tạo session) để test được trên CPU.
"""

import threading
import time
from typing import Callable, List, Optional, Sequence

import numpy as np


class SwitchSession:
    """Bọc một onnxruntime.InferenceSession, đổi session đang dùng một cách nguyên tử.
    Mọi thuộc tính/phương thức khác chuyển thẳng sang session hiện tại."""

    def __init__(self, active):
        self._active = active
        self.backend = "cuda"

    def set_active(self, session, backend: str) -> None:
        self._active, self.backend = session, backend

    def run(self, *a, **kw):
        return self._active.run(*a, **kw)

    def __getattr__(self, name):
        return getattr(self._active, name)


def warm_shapes(kind: str, det_size: int, rec_opt: int, rec_max: int) -> List[tuple]:
    """Hình dạng đầu vào cần chạy thử để engine dựng đủ khoảng profile."""
    if kind == "det":
        return [(1, 3, det_size, det_size)]
    return [(1, 3, 112, 112), (rec_opt, 3, 112, 112), (rec_max, 3, 112, 112), (1, 3, 112, 112)]


def warm_switch(switch: SwitchSession, make_trt_session: Callable[[], object], input_name: str,
                shapes: Sequence[tuple], label: str, log: Callable[[str], None] = print) -> bool:
    """Dựng + làm nóng session TensorRT rồi đổi sang. True nếu đổi được."""
    t0 = time.time()
    try:
        sess = make_trt_session()
        if "TensorrtExecutionProvider" not in sess.get_providers():
            raise RuntimeError(f"không có TensorrtExecutionProvider (providers={sess.get_providers()})")
        for shp in shapes:
            sess.run(None, {input_name: np.zeros(shp, dtype=np.float32)})
        switch.set_active(sess, "tensorrt-fp16")
        log(f"[FaceEngine] {label}: TensorRT FP16 sẵn sàng ({time.time() - t0:.0f}s)")
        return True
    except Exception as e:  # noqa: BLE001 — không bao giờ làm hỏng pipeline
        log(f"[FaceEngine] {label}: TensorRT không dùng được, giữ CUDA ({e})")
        return False


def start_warm(switch, make_trt_session, input_name, shapes, label, log=print) -> threading.Thread:
    t = threading.Thread(target=warm_switch, args=(switch, make_trt_session, input_name, shapes, label, log),
                         name=f"face-trt-{label}", daemon=True)
    t.start()
    return t


def result_or_direct(fut, direct: Callable[[], object], timeout_s: float = 20.0):
    """Lấy kết quả từ bộ gom batch; quá hạn / lỗi thì tính trực tiếp (không ném
    TimeoutError ra pipeline)."""
    try:
        return fut.result(timeout_s)
    except Exception:  # noqa: BLE001 (TimeoutError, lỗi batch...)
        fut.cancel()
        return direct()
