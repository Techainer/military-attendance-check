"""JPEG bằng nvJPEG (``torchvision.io.encode_jpeg`` với tensor CUDA): ảnh không
rời GPU, chỉ bytes JPEG nhỏ được chép về CPU. Lỗi/không có thì phía gọi rơi về cv2.

``GPU_JPEG=auto|0|1`` (mặc định auto: dùng nếu nvJPEG chạy được).
"""
import logging
import os
import threading
from typing import List, Optional

logger = logging.getLogger("horus.gpujpeg")

_lock = threading.Lock()
_ok: Optional[bool] = None


def enabled() -> bool:
    """nvJPEG dùng được không — thử mã hoá thật một ảnh nhỏ lần đầu rồi nhớ kết quả."""
    global _ok
    if os.environ.get("GPU_JPEG", "auto").strip().lower() in ("0", "false", "off", "cpu"):
        return False
    with _lock:
        if _ok is None:
            try:
                import torch
                from torchvision.io import encode_jpeg
                if not torch.cuda.is_available():
                    raise RuntimeError("không có CUDA")
                x = torch.zeros((3, 16, 16), dtype=torch.uint8, device="cuda")
                out = encode_jpeg(x, quality=80)
                _ok = int(out.numel()) > 0
                msg = "[JPEG] nvJPEG (GPU) bật" if _ok else "[JPEG] nvJPEG trả rỗng -> cv2"
            except Exception as e:
                _ok = False
                msg = f"[JPEG] mã hoá JPEG bằng cv2 (CPU): nvJPEG không dùng được ({str(e)[:120]})"
            logger.warning(msg)
            print(msg)
        return bool(_ok)


def encode(t_rgb_chw, quality: int = 85) -> Optional[bytes]:
    """Tensor CUDA uint8 (3,H,W) RGB -> bytes JPEG; ``None`` nếu lỗi (gọi lại bằng cv2)."""
    global _ok
    try:
        from torchvision.io import encode_jpeg
        out = encode_jpeg(t_rgb_chw.contiguous(), quality=int(quality))
        return out.cpu().numpy().tobytes()
    except Exception as e:
        logger.error("[jpeg] nvJPEG lỗi, tắt và dùng cv2: %s", e)
        _ok = False
        return None


def encode_many(tensors: List, quality: int = 85) -> Optional[List[bytes]]:
    """Mã hoá một lô (nvJPEG gộp lượt chạy). ``None`` nếu lỗi."""
    global _ok
    try:
        from torchvision.io import encode_jpeg
        outs = encode_jpeg([t.contiguous() for t in tensors], quality=int(quality))
        return [o.cpu().numpy().tobytes() for o in outs]
    except Exception as e:
        logger.error("[jpeg] nvJPEG lỗi, tắt và dùng cv2: %s", e)
        _ok = False
        return None
