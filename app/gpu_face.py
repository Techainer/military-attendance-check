"""Đường nhận diện mặt chạy NGAY TRÊN GPU cho khung ``GpuFrame`` (NVDEC):

  resize + đệm + chuẩn hoá cho SCRFD (torch) -> onnxruntime IOBinding (tensor CUDA vào
  thẳng, không qua CPU) -> giải mã box/kps (số liệu nhỏ, numpy) -> canh mặt 5 điểm
  (grid_sample) -> w600k_r50 qua IOBinding, gộp lô chéo camera (MicroBatcher).

Chỉ ảnh mặt 112x112 đã canh (vài chục KB) được tải về CPU để lưu mẫu/hiển thị. Hỏng
chỗ nào thì ``faces()`` ném lỗi, FaceEngine tải khung về CPU rồi chạy đường cũ.
Tắt: ``FACE_GPU_PIPELINE=0``.
"""
import logging
import os
import threading
from typing import Dict, List, Optional

import numpy as np

from app import gpu_frame
from app.gpu_frame import GpuFrame

logger = logging.getLogger("horus.gpuface")
# Lần chạy đầu của TensorRT EP có thể dựng engine theo cỡ lô mới (vài chục giây)
REC_TIMEOUT_S = float(os.environ.get("FACE_REC_TIMEOUT_S", "120"))


def enabled() -> bool:
    return os.environ.get("FACE_GPU_PIPELINE", "1").strip().lower() not in ("0", "false", "off")


def _torch():
    import torch
    return torch


def _bind_run(session, input_name: str, tensor, output_names: List[str], device_id: int):
    """Chạy ORT với đầu vào là tensor CUDA (IOBinding), đầu ra về CPU."""
    torch = _torch()
    tensor = tensor.contiguous()
    # Tensor sinh trên stream mặc định của torch; ORT chạy stream riêng -> đồng bộ trước
    torch.cuda.current_stream(tensor.device).synchronize()
    io = session.io_binding()
    io.bind_input(input_name, "cuda", device_id, np.float32, tuple(tensor.shape), tensor.data_ptr())
    for o in output_names:
        io.bind_output(o, "cpu")
    session.run_with_iobinding(io)
    return io.copy_outputs_to_cpu()


def _device_id(t) -> int:
    return int(t.device.index or 0)


# ---------------------------------------------------------------------------
# SCRFD
# ---------------------------------------------------------------------------

def _scrfd_candidates(det, g: GpuFrame, input_size):
    """Như ``SCRFD._detect_candidates`` của insightface nhưng tiền xử lý trên GPU."""
    torch = _torch()
    F = torch.nn.functional
    h, w = g.shape[:2]
    im_ratio = float(h) / w
    model_ratio = float(input_size[1]) / input_size[0]
    if im_ratio > model_ratio:
        new_h = input_size[1]
        new_w = int(new_h / im_ratio)
    else:
        new_w = input_size[0]
        new_h = int(new_w * im_ratio)
    det_scale = float(new_h) / h
    x = g.gpu.unsqueeze(0).float()
    x = F.interpolate(x, size=(new_h, new_w), mode="bilinear", align_corners=False)
    canvas = torch.zeros((1, 3, input_size[1], input_size[0]), dtype=torch.float32, device=x.device)
    canvas[:, :, :new_h, :new_w] = x
    canvas = (canvas - det.input_mean) / det.input_std          # RGB sẵn (swapRB đã thoả)
    outs = _bind_run(det.session, det.input_name, canvas, det.output_names, _device_id(canvas))
    scores_list, bboxes_list, kpss_list = _scrfd_decode(det, outs, input_size[1], input_size[0])
    if len(scores_list) == 0 or sum(s.size for s in scores_list) == 0:
        kshape = (0, 5, 2) if det.use_kps else None
        return (np.empty((0, 5), np.float32),
                np.empty(kshape, np.float32) if kshape else None)
    scores = np.vstack(scores_list)
    order = scores.ravel().argsort()[::-1]
    bboxes = np.vstack(bboxes_list) / det_scale
    kpss = np.vstack(kpss_list) / det_scale if det.use_kps else None
    pre_det = np.hstack((bboxes, scores)).astype(np.float32, copy=False)[order, :]
    return pre_det, (kpss[order, :, :] if kpss is not None else None)


def _scrfd_decode(det, net_outs, in_h: int, in_w: int):
    """Phần giải mã đầu ra của ``SCRFD.forward`` (giữ nguyên công thức)."""
    from insightface.model_zoo.scrfd import distance2bbox, distance2kps
    scores_list, bboxes_list, kpss_list = [], [], []
    fmc = det.fmc
    thr = det.det_thresh
    for idx, stride in enumerate(det._feat_stride_fpn):
        if det.batched:
            scores = net_outs[idx][0]
            bbox_preds = net_outs[idx + fmc][0] * stride
            kps_preds = net_outs[idx + fmc * 2][0] * stride if det.use_kps else None
        else:
            scores = net_outs[idx]
            bbox_preds = net_outs[idx + fmc] * stride
            kps_preds = net_outs[idx + fmc * 2] * stride if det.use_kps else None
        height, width = in_h // stride, in_w // stride
        key = (height, width, stride)
        anchor_centers = det.center_cache.get(key)
        if anchor_centers is None:
            anchor_centers = np.stack(np.mgrid[:height, :width][::-1], axis=-1).astype(np.float32)
            anchor_centers = (anchor_centers * stride).reshape((-1, 2))
            if det._num_anchors > 1:
                anchor_centers = np.stack([anchor_centers] * det._num_anchors, axis=1).reshape((-1, 2))
            if len(det.center_cache) < 100:
                det.center_cache[key] = anchor_centers
        pos = np.where(scores >= thr)[0]
        bboxes = distance2bbox(anchor_centers, bbox_preds)
        scores_list.append(scores[pos])
        bboxes_list.append(bboxes[pos])
        if det.use_kps:
            kpss = distance2kps(anchor_centers, kps_preds).reshape((-1, kps_preds.shape[1] // 2, 2))
            kpss_list.append(kpss[pos])
    return scores_list, bboxes_list, kpss_list


def detect(det, g: GpuFrame, max_num: int = 0):
    """Như ``SCRFD.detect(img, max_num=0)`` với ``img`` là GpuFrame."""
    pre_list, kps_list = [], []
    for size in det._resolve_input_sizes(None):
        pre, kps = _scrfd_candidates(det, g, size)
        if pre.shape[0] == 0:
            continue
        pre_list.append(pre)
        if det.use_kps and kps is not None:
            kps_list.append(kps)
    if not pre_list:
        return (np.empty((0, 5), np.float32),
                np.empty((0, 5, 2), np.float32) if det.use_kps else None)
    pre_det = np.vstack(pre_list).astype(np.float32, copy=False)
    order = pre_det[:, 4].argsort()[::-1]
    pre_det = pre_det[order, :]
    kpss = np.vstack(kps_list)[order, :, :] if det.use_kps and len(kps_list) == len(pre_list) else None
    keep = det.nms(pre_det)
    pre_det = pre_det[keep, :]
    if kpss is not None:
        kpss = kpss[keep, :, :]
    return pre_det, kpss


# ---------------------------------------------------------------------------
# Canh mặt + embedding
# ---------------------------------------------------------------------------

def align(g: GpuFrame, kpss: np.ndarray, size: int = 112):
    """(N,3,S,S) float32 RGB 0..255 trên GPU — tương đương face_align.norm_crop."""
    from insightface.utils import face_align
    mats = np.stack([face_align.estimate_norm(np.asarray(k, np.float32), size) for k in kpss])
    return gpu_frame.warp_affine_batch(g.gpu, mats, size)


def aligned_bgr(crops_rgb) -> List[np.ndarray]:
    """(N,3,S,S) RGB float -> danh sách ảnh BGR uint8 (S,S,3) trên CPU."""
    arr = crops_rgb.round().clamp(0, 255).to(_torch().uint8).flip(1).permute(0, 2, 3, 1).contiguous().cpu().numpy()
    return [arr[i] for i in range(arr.shape[0])]


class RecRunner:
    """Chạy w600k_r50 trên tensor CUDA; gộp lô chéo camera qua MicroBatcher."""

    def __init__(self, rec, gpu: Optional[int], batch_wait_s: float):
        from app.gpu_sched import MicroBatcher
        self.rec = rec
        self.device_id = int(gpu or 0)
        self.batcher = MicroBatcher(self._infer, max_batch=64, max_wait_s=batch_wait_s,
                                    name=f"face-rec-gpu{gpu}-t")

    def _infer(self, items: List):
        torch = _torch()
        x = torch.stack([i.to(f"cuda:{self.device_id}") for i in items]).float()
        x = (x - self.rec.input_mean) / self.rec.input_std
        out = _bind_run(self.rec.session, self.rec.input_name, x, self.rec.output_names[:1], self.device_id)[0]
        return [out[i].astype(np.float32) for i in range(out.shape[0])]

    def submit(self, crop_chw):
        return self.batcher.submit(crop_chw)


_runners: Dict[tuple, RecRunner] = {}
_runners_lock = threading.Lock()


def _runner(rec, gpu, wait_s: float) -> RecRunner:
    key = (id(rec), gpu)
    with _runners_lock:
        r = _runners.get(key)
        if r is None:
            r = _runners[key] = RecRunner(rec, gpu, wait_s)
        return r


def faces(app, g: GpuFrame, gpu: Optional[int], batch_wait_s: float = 0.004, use_rec: bool = True):
    """Danh sách ``insightface.app.common.Face`` (bbox, kps, det_score, embedding) cho
    khung GPU. ``embedding`` None nếu không có recognition (FACE_REC_MODEL ngoài);
    ``_aligned`` = ảnh mặt 112x112 BGR uint8 đã canh."""
    import torch
    with torch.cuda.stream(gpu_frame.side_stream(g.device)):
        return _faces_impl(app, g, gpu, batch_wait_s, use_rec)


def _faces_impl(app, g: GpuFrame, gpu, batch_wait_s: float, use_rec: bool):
    from insightface.app.common import Face
    det = app.models.get("detection")
    if det is None:
        raise RuntimeError("không có model detection")
    if "CUDAExecutionProvider" not in det.session.get_providers() and \
            "TensorrtExecutionProvider" not in det.session.get_providers():
        raise RuntimeError("detection không chạy trên GPU")
    bboxes, kpss = detect(det, g, max_num=0)
    if bboxes.shape[0] == 0:
        return []
    out = []
    if kpss is None:
        for i in range(bboxes.shape[0]):
            out.append(Face(bbox=bboxes[i, :4], kps=None, det_score=bboxes[i, 4]))
        return out
    crops = align(g, kpss, 112)
    bgr = aligned_bgr(crops)
    rec = app.models.get("recognition") if use_rec else None
    futs = None
    if rec is not None:
        run = _runner(rec, gpu, batch_wait_s)
        futs = [run.submit(crops[i].detach()) for i in range(crops.shape[0])]
    for i in range(bboxes.shape[0]):
        f = Face(bbox=bboxes[i, :4], kps=kpss[i], det_score=bboxes[i, 4])
        f._aligned = bgr[i]
        if futs is not None:
            f.embedding = futs[i].result(REC_TIMEOUT_S)
        out.append(f)
    return out
