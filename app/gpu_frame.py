"""Khung hình nằm trên GPU + các phép xử lý ảnh chạy ngay trên GPU.

``GpuFrame`` bọc một tensor CUDA uint8 (3,H,W) RGB (đúng định dạng NVDEC trả ra)
và giả lập vừa đủ giao diện ndarray (``.shape``, cắt ``frame[y1:y2, x1:x2]``) để
phần lớn code cũ chạy nguyên. Bản numpy BGR (cv2 dùng) chỉ được tải về GPU->CPU
LƯỜI khi có nơi thật sự cần (``.cpu()``): ghi bằng chứng, vẽ lớp phủ, cắt ảnh mặt.

Mọi hàm ở đây chạy được cả với tensor CPU nên test không cần GPU.
"""

import threading
from typing import Optional, Tuple

import numpy as np


def _torch():
    import torch
    return torch


class GpuFrame:
    """Khung RGB uint8 (3,H,W) trên GPU, kèm bản numpy BGR (H,W,3) tải về lười."""

    __slots__ = ("_t", "_cpu", "_lock")

    def __init__(self, tensor):
        if tensor.ndim != 3 or tensor.shape[0] != 3:
            raise ValueError("GpuFrame cần tensor (3,H,W)")
        self._t = tensor
        self._cpu: Optional[np.ndarray] = None
        self._lock = threading.Lock()

    # -- giao diện giống ndarray --------------------------------------------------
    @property
    def gpu(self):
        """Tensor (3,H,W) uint8 RGB."""
        return self._t

    @property
    def device(self):
        return self._t.device

    @property
    def shape(self) -> Tuple[int, int, int]:
        return (int(self._t.shape[1]), int(self._t.shape[2]), 3)

    @property
    def ndim(self) -> int:
        return 3

    @property
    def size(self) -> int:
        return int(self._t.numel())

    @property
    def dtype(self):
        return np.dtype(np.uint8)

    @property
    def cpu_materialized(self) -> bool:
        return self._cpu is not None

    def cpu(self) -> np.ndarray:
        """ndarray BGR (H,W,3) liên tục. Tải một lần rồi nhớ — KHÔNG sửa tại chỗ
        (dùng ``copy()`` nếu cần vẽ lên)."""
        if self._cpu is None:
            with self._lock:
                if self._cpu is None:
                    self._cpu = np.ascontiguousarray(
                        self._t.flip(0).permute(1, 2, 0).contiguous().cpu().numpy())
        return self._cpu

    numpy = cpu

    def copy(self) -> np.ndarray:
        """Bản numpy BGR chép mới (để vẽ lên) — khác ndarray.copy() ở chỗ KẾT QUẢ
        là numpy, không phải GpuFrame."""
        return self.cpu().copy()

    def __array__(self, dtype=None, copy=None):
        a = self.cpu()
        return a.astype(dtype) if dtype is not None else a

    def __len__(self) -> int:
        return int(self._t.shape[1])

    def __getitem__(self, key) -> "GpuFrame":
        """Chỉ hỗ trợ cắt vùng ``frame[y1:y2, x1:x2]`` (view, không chép)."""
        if not isinstance(key, tuple):
            key = (key,)
        if len(key) > 3 or not all(isinstance(k, slice) for k in key[:2]):
            raise TypeError("GpuFrame chỉ hỗ trợ cắt vùng frame[y1:y2, x1:x2]")
        ys = key[0]
        xs = key[1] if len(key) > 1 else slice(None)
        return GpuFrame(self._t[:, ys, xs])

    def crop(self, x1: int, y1: int, x2: int, y2: int) -> "GpuFrame":
        return self[y1:y2, x1:x2]

    def resize(self, new_w: int, new_h: int, mode: str = "bilinear") -> "GpuFrame":
        F = _torch().nn.functional
        x = self._t.unsqueeze(0).float()
        kw = {} if mode == "area" else {"align_corners": False}
        y = F.interpolate(x, size=(new_h, new_w), mode=mode, **kw)
        return GpuFrame(y[0].round_().clamp_(0, 255).to(_torch().uint8))


class LazyOverlayFrame:
    """Khung đã vẽ lớp phủ HUD nhưng CHƯA dựng: chỉ dựng (tải về CPU + vẽ) khi một
    nơi thật sự cần ảnh (bằng chứng, sự kiện). Hầu hết khung AI không cần."""

    __slots__ = ("_src", "_result", "_draw", "_img", "_lock")

    def __init__(self, src, result, draw_fn):
        self._src = src
        self._result = result
        self._draw = draw_fn
        self._img: Optional[np.ndarray] = None
        self._lock = threading.Lock()

    @property
    def shape(self):
        return self._src.shape

    def get(self) -> np.ndarray:
        if self._img is None:
            with self._lock:
                if self._img is None:
                    self._img = self._draw(to_numpy(self._src).copy(), self._result)
        return self._img

    def copy(self) -> np.ndarray:
        return self.get().copy()

    def __array__(self, dtype=None, copy=None):
        a = self.get()
        return a.astype(dtype) if dtype is not None else a


def is_gpu_frame(x) -> bool:
    return isinstance(x, GpuFrame)


def to_numpy(x):
    """ndarray BGR cho cv2 — nhận ndarray (trả nguyên), GpuFrame, LazyOverlayFrame."""
    if x is None or isinstance(x, np.ndarray):
        return x
    if isinstance(x, GpuFrame):
        return x.cpu()
    if isinstance(x, LazyOverlayFrame):
        return x.get()
    return np.asarray(x)


def crop_frame(frame, x1: int, y1: int, x2: int, y2: int):
    """Cắt vùng: ndarray -> bản chép liên tục (như code cũ), GpuFrame -> view."""
    if isinstance(frame, GpuFrame):
        return frame.crop(x1, y1, x2, y2)
    return frame[y1:y2, x1:x2].copy()


# ---------------------------------------------------------------------------
# Motion gate trên GPU
# ---------------------------------------------------------------------------

def gray_small(t_rgb_chw, width: int):
    """Tensor (3,H,W) uint8 RGB -> ảnh xám float32 (h,w) thu về bề ngang ``width``
    (trung bình theo diện tích, tương đương cv2.INTER_AREA)."""
    torch = _torch()
    F = torch.nn.functional
    h, w = int(t_rgb_chw.shape[1]), int(t_rgb_chw.shape[2])
    x = t_rgb_chw.float()
    gray = x[0] * 0.299 + x[1] * 0.587 + x[2] * 0.114
    nh = max(1, round(h * width / max(1, w)))
    return F.interpolate(gray[None, None], size=(nh, width), mode="area")[0, 0]


# ---------------------------------------------------------------------------
# Biến đổi affine (canh mặt 5 điểm) trên GPU
# ---------------------------------------------------------------------------

def warp_affine_batch(src_chw, mats, out_size: int):
    """Tương đương cv2.warpAffine(img, M, (S,S)) (nội suy song tuyến, viền 0) cho
    nhiều ma trận cùng lúc, trên ảnh nguồn một tensor (3,H,W) float/uint8.

    ``mats``: ndarray (N,2,3) ánh xạ TỌA ĐỘ NGUỒN -> TỌA ĐỘ ĐÍCH (như tham số M
    của cv2.warpAffine, không có WARP_INVERSE_MAP). Trả (N,3,S,S) float32 cùng
    thang giá trị với ``src_chw``.
    """
    torch = _torch()
    F = torch.nn.functional
    dev = src_chw.device
    n = len(mats)
    h, w = int(src_chw.shape[1]), int(src_chw.shape[2])
    S = out_size
    M = np.zeros((n, 3, 3), np.float64)
    M[:, :2, :] = np.asarray(mats, np.float64).reshape(n, 2, 3)
    M[:, 2, 2] = 1.0
    inv = np.linalg.inv(M)  # đích -> nguồn (pixel)
    # lưới đích theo pixel (tâm pixel = chỉ số nguyên, như OpenCV)
    ys, xs = torch.meshgrid(torch.arange(S, device=dev, dtype=torch.float32),
                            torch.arange(S, device=dev, dtype=torch.float32), indexing="ij")
    ones = torch.ones_like(xs)
    dst = torch.stack([xs, ys, ones], 0).reshape(3, -1)  # (3,S*S)
    invt = torch.as_tensor(inv, dtype=torch.float32, device=dev)  # (N,3,3)
    sp = invt @ dst  # (N,3,S*S)
    sx, sy = sp[:, 0], sp[:, 1]
    # pixel -> [-1,1] với align_corners=True (mép pixel đầu/cuối = -1/+1)
    gx = sx / max(1, w - 1) * 2 - 1
    gy = sy / max(1, h - 1) * 2 - 1
    grid = torch.stack([gx, gy], -1).reshape(n, S, S, 2)
    src = src_chw.float()[None].expand(n, -1, -1, -1)
    return F.grid_sample(src, grid, mode="bilinear", padding_mode="zeros", align_corners=True)


_streams = {}


def side_stream(device):
    """Stream phụ dùng chung cho việc nhỏ (motion...) — tránh xếp hàng trên stream
    mặc định cùng mọi thread khác. CPU tensor -> None (torch.cuda.stream(None) không làm gì)."""
    torch = _torch()
    if getattr(device, "type", "cpu") != "cuda":
        return None
    key = (device.index or 0, threading.get_ident())
    st = _streams.get(key)
    if st is None:
        st = _streams[key] = torch.cuda.Stream(device=device, priority=-1)  # ưu tiên cao: việc nhỏ không chờ hết lô TensorRT
    return st

