"""Giải mã H.264/HEVC bằng NVDEC (chip giải mã phần cứng của GPU), khung ra thẳng
thành tensor CUDA — CPU không giải mã, không đổi màu, không chép ảnh.

Cách làm: mỗi camera một tiến trình ``ffmpeg -c copy`` chỉ NHẬN gói RTSP (TCP) rồi
chuyển tiếp nguyên bitstream (không giải mã, ~1% CPU), thư viện PyNvVideoCodec đọc
dòng đó qua callback, giải mã bằng NVDEC và xuất RGB planar ngay trên GPU. Dùng
ffmpeg ngoài vì demuxer của PyNvVideoCodec không cho đặt rtsp_transport=tcp/timeout.
Camera rớt mạng: ffmpeg thoát -> nối lại có backoff, vẫn chỉ giữ khung MỚI NHẤT.

Bật/tắt: ``VIDEO_DECODER=auto|nvdec|cpu`` (mặc định auto = NVDEC nếu dùng được,
không thì cv2/FFMPEG trên CPU như cũ). ``available()`` ghi log lý do khi không dùng được.
"""

import logging
import os
import select
import shutil
import subprocess
import threading
import time
from typing import Optional, Tuple

from app.gpu_frame import GpuFrame

logger = logging.getLogger("horus.nvdec")

STREAM_STALE_S = float(os.environ.get("STREAM_STALE_S", "8"))
OPEN_WAIT_S = float(os.environ.get("NVDEC_OPEN_WAIT_S", "6"))
RECONNECT_BACKOFF_MIN_S = float(os.environ.get("RECONNECT_BACKOFF_MIN_S", "1"))
RECONNECT_BACKOFF_MAX_S = float(os.environ.get("RECONNECT_BACKOFF_MAX_S", "30"))
# Sau ngần ấy lần liên tiếp KHỞI TẠO decoder lỗi (codec lạ, 10-bit, hết phiên NVDEC)
# thì bỏ NVDEC cho camera này và để phía gọi rơi về CPU.
MAX_DECODER_INIT_FAILS = int(os.environ.get("NVDEC_MAX_INIT_FAILS", "2"))

_avail_lock = threading.Lock()
_avail: Optional[Tuple[bool, str]] = None
_logged_mode = False
_logged_cores = False


def _current_cuda_ctx() -> int:
    """Handle CUcontext đang gắn với thread (= primary context mà torch dùng) hoặc 0.

    Để decoder dùng CHUNG context với torch: mỗi decoder tự tạo context riêng thì
    GPU phải chia lát thời gian giữa hàng chục context (không MPS) -> YOLO/TensorRT
    bị đứng hàng trăm ms khi có nhiều camera."""
    if os.environ.get("NVDEC_SHARE_CTX", "1") == "0":
        return 0
    try:
        import ctypes
        import torch
        torch.zeros(1, device="cuda")       # đảm bảo primary context đã gắn vào thread
        cu = ctypes.CDLL("libcuda.so.1")
        ctx = ctypes.c_void_p()
        if cu.cuCtxGetCurrent(ctypes.byref(ctx)) != 0:
            return 0
        return int(ctx.value or 0)
    except Exception:
        return 0


def mode() -> str:
    m = os.environ.get("VIDEO_DECODER", "auto").strip().lower()
    return m if m in ("auto", "nvdec", "cpu") else "auto"


def _probe() -> Tuple[bool, str]:
    if shutil.which("ffmpeg") is None:
        return False, "không có ffmpeg trong PATH"
    try:
        import torch
        if not torch.cuda.is_available():
            return False, "torch không thấy CUDA"
    except Exception as e:
        return False, f"không import được torch: {e}"
    try:
        import PyNvVideoCodec as nvc  # noqa: F401  (lỗi ở đây = thiếu gói hoặc thiếu libnvcuvid/libnvidia-encode)
    except Exception as e:
        first = str(e).strip().splitlines()[0][:200] if str(e).strip() else type(e).__name__
        return False, f"không nạp được PyNvVideoCodec ({first})"
    return True, "PyNvVideoCodec " + str(getattr(nvc, "__version__", "?"))


def available(refresh: bool = False) -> bool:
    """NVDEC dùng được trên máy này không (kết quả nhớ lại; log đúng một lần)."""
    global _avail, _logged_mode
    with _avail_lock:
        if _avail is None or refresh:
            m = mode()
            _avail = (False, "VIDEO_DECODER=cpu") if m == "cpu" else _probe()
            if not _logged_mode or refresh:
                _logged_mode = True
                ok, why = _avail
                if ok:
                    msg = f"[Decoder] NVDEC (GPU) bật: {why}, mode={m}"
                else:
                    msg = f"[Decoder] giải mã CPU (cv2/FFMPEG): {why}, mode={m}"
                    if m == "nvdec":
                        msg += "  <-- VIDEO_DECODER=nvdec nhưng NVDEC KHÔNG dùng được!"
                logger.warning(msg)
                print(msg)
        return _avail[0]


def reset_for_tests() -> None:
    global _avail, _logged_mode, _logged_cores
    with _avail_lock:
        _avail, _logged_mode, _logged_cores = None, False, False


def should_use(uri: str) -> bool:
    """Nguồn mạng + NVDEC sẵn sàng + không bị tắt => dùng NVDEC."""
    if mode() == "cpu" or "://" not in uri:
        return False
    if not available():
        return False
    # auto: NVDEC để GIẢI PHÓNG CPU — máy nhiều nhân (CPU không phải điểm nghẽn) thì giải
    # mã CPU hiện vẫn cho thông lượng cao hơn khi >=16 camera, nên
    # chỉ tự bật trên máy ít nhân. VIDEO_DECODER=nvdec luôn bật.
    if mode() == "auto":
        limit = int(os.environ.get("NVDEC_AUTO_MAX_CORES", "16"))
        cores = os.cpu_count() or 1
        if cores > limit:
            global _logged_cores
            if not _logged_cores:
                _logged_cores = True
                msg = (f"[Decoder] auto: máy {cores} nhân > NVDEC_AUTO_MAX_CORES={limit} -> giải mã CPU "
                       f"(đặt VIDEO_DECODER=nvdec để ép NVDEC)")
                logger.warning(msg)
                print(msg)
            return False
    return True


def ffmpeg_cmd(uri: str, loop: bool = False) -> list:
    """Lệnh ffmpeg chuyển tiếp bitstream (không giải mã) sang MPEG-TS trên stdout."""
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin"]
    if uri.startswith("rtsp"):
        # TCP: UDP rớt gói qua tunnel/VPN; timeout socket (micro giây) để không treo vĩnh viễn
        cmd += ["-rtsp_transport", "tcp", "-timeout", str(int(STREAM_STALE_S * 1e6))]
    else:
        cmd += ["-re"] + (["-stream_loop", "-1"] if loop else [])
    cmd += ["-i", uri, "-map", "0:v:0", "-c:v", "copy", "-an", "-sn",
            "-f", "mpegts", "-flush_packets", "1", "-muxdelay", "0", "-muxpreload", "0", "pipe:1"]
    return cmd


def make_reader(uri: str, gpu: Optional[int] = None):
    """Reader NVDEC nếu dùng được, ngược lại ``None`` (phía gọi dùng reader CPU)."""
    if not should_use(uri):
        return None
    return NvdecStreamReader(uri, gpu or 0)


# Lớp đọc kế thừa FrameSource (video_processor) -> nhập lười để tránh vòng nhập
def _frame_source_cls():
    from app.video_processor import FrameSource
    return FrameSource


def NvdecStreamReader(uri: str, gpu: int = 0, loop: bool = False):  # noqa: N802 (khởi tạo như lớp)
    return _make_cls()(uri, gpu, loop)


_cls = None


def _make_cls():
    global _cls
    if _cls is not None:
        return _cls
    Base = _frame_source_cls()

    class _NvdecStreamReader(Base):
        """Đọc luồng mạng bằng NVDEC trong một thread riêng; ``read()`` trả
        ``GpuFrame`` mới nhất (khung cũ bị bỏ)."""

        decoder_name = "nvdec"

        def __init__(self, uri: str, gpu: int = 0, loop: bool = False):
            super().__init__()
            self.rtsp_url = uri
            self.gpu = int(gpu)
            self.loop = loop
            self.thread: Optional[threading.Thread] = None
            self._stop_flag = False
            self._stop_event = threading.Event()
            self._proc: Optional[subprocess.Popen] = None
            self._first = threading.Event()   # đã có khung đầu hoặc đã biết lỗi chắc chắn
            self._init_fails = 0
            # Phía gọi: True = NVDEC hỏng hẳn với nguồn này, hãy dùng reader CPU
            self.fallback_to_cpu = False
            self.width = self.height = 0
            self.codec = ""

        # -- vòng đời ----------------------------------------------------------
        def start(self):
            if self.started:
                return self
            self.started = True
            self.thread = threading.Thread(target=self._run, name="nvdec-reader", daemon=True)
            self.thread.start()
            # Chờ khung đầu để báo lỗi mở luồng sớm như reader CPU (cv2 cũng chặn lúc mở)
            self._first.wait(OPEN_WAIT_S)
            if self.fallback_to_cpu:
                self.started = False
            return self

        def stop(self) -> None:
            self._stop_flag = True
            self._stop_event.set()
            self.started = False
            self._kill_proc()
            if self.thread:
                self.thread.join(timeout=3.0)

        def _kill_proc(self) -> None:
            p = self._proc
            if p is not None and p.poll() is None:
                try:
                    p.kill()
                except Exception:
                    pass

        # -- một phiên kết nối + giải mã ---------------------------------------
        def _session(self) -> bool:
            """Chạy tới khi ffmpeg thoát/lỗi. Trả True nếu đã giải mã được >= 1 khung."""
            import PyNvVideoCodec as nvc
            import torch
            from app.video_processor import mask_credentials

            torch.cuda.set_device(self.gpu)
            proc = subprocess.Popen(ffmpeg_cmd(self.rtsp_url, self.loop), stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, bufsize=0)
            self._proc = proc
            fd = proc.stdout.fileno()
            last_data = [time.monotonic()]

            def read_cb(buf):
                # Chờ có dữ liệu nhưng không quá STREAM_STALE_S: camera treo thì coi như hết dòng
                while not self._stop_flag:
                    r, _, _ = select.select([fd], [], [], 1.0)
                    if r:
                        d = os.read(fd, len(buf))
                        if not d:
                            return 0
                        buf[:len(d)] = d
                        last_data[0] = time.monotonic()
                        return len(d)
                    if time.monotonic() - last_data[0] > STREAM_STALE_S:
                        return 0
                return 0

            got = False
            stream = None
            try:
                demux = nvc.CreateDemuxer(read_cb)
                codec = demux.GetNvCodecId()
                self.width, self.height = int(demux.Width()), int(demux.Height())
                self.codec = str(codec).split(".")[-1]
                stream = torch.cuda.Stream(device=self.gpu, priority=-1)
                try:
                    dec = nvc.CreateDecoder(
                        gpuid=self.gpu, codec=codec, cudacontext=_current_cuda_ctx(), cudastream=int(stream.cuda_stream),
                        usedevicememory=True, outputColorType=nvc.OutputColorType.RGBP,
                        latency=(nvc.DisplayDecodeLatencyType.LOW if os.environ.get("NVDEC_LATENCY", "native").lower() == "low"
                                 else nvc.DisplayDecodeLatencyType.NATIVE))
                except Exception as e:
                    self._init_fails += 1
                    logger.error("[nvdec] khởi tạo decoder lỗi (%s %dx%d): %s",
                                 self.codec, self.width, self.height, e)
                    if self._init_fails >= MAX_DECODER_INIT_FAILS:
                        self.fallback_to_cpu = True
                        self.error = f"NVDEC không giải mã được luồng ({self.codec}): {e}"
                        self._first.set()
                    return False
                self._init_fails = 0
                for packet in demux:
                    if self._stop_flag:
                        break
                    last = None
                    for fr in dec.Decode(packet):
                        last = fr          # chỉ giữ khung mới nhất của lượt này
                    if last is None:
                        continue
                    # Stream riêng mỗi camera: không xếp hàng sau việc của camera khác trên
                    # stream mặc định (một stream chung làm các camera chờ nhau)
                    if stream is None:
                        stream = torch.cuda.Stream(device=self.gpu, priority=-1)
                    with torch.cuda.stream(stream):
                        t = torch.from_dlpack(last)
                        own = t.clone()    # bề mặt của decoder được tái dùng -> chép sang bộ nhớ của mình
                    stream.synchronize()
                    got = True
                    if self.stale:
                        self.stale = False
                        print(f"[Camera] Đã nối lại luồng: {mask_credentials(self.rtsp_url)}")
                    self._publish(GpuFrame(own))
                    self._first.set()
            finally:
                self._kill_proc()
                try:
                    proc.stdout.close()
                except Exception:
                    pass
                err = b""
                try:
                    err = proc.stderr.read(2000) or b""
                    proc.stderr.close()
                except Exception:
                    pass
                if err and not self._stop_flag:
                    msg = err.decode("utf-8", "replace").strip().splitlines()[-1][:200]
                    self.error = f"ffmpeg: {msg}"
                    logger.warning("[nvdec] %s: %s", mask_credentials(self.rtsp_url), msg)
            return got

        def _run(self) -> None:
            from app.video_processor import mask_credentials
            backoff = RECONNECT_BACKOFF_MIN_S
            last_good = time.monotonic()
            while not self._stop_flag and not self.fallback_to_cpu:
                try:
                    ok = self._session()
                except Exception as e:
                    ok = False
                    first = (str(e).strip().splitlines() or [type(e).__name__])[0][:160]
                    self.error = f"NVDEC: {first}"
                    if first != getattr(self, "_last_err", None):   # không in lặp mỗi lần thử nối lại
                        self._last_err = first
                        logger.warning("[nvdec] %s: phiên lỗi: %s", mask_credentials(self.rtsp_url), first)
                if self._stop_flag or self.fallback_to_cpu:
                    break
                now = time.monotonic()
                if ok:
                    last_good = now
                    backoff = RECONNECT_BACKOFF_MIN_S
                if now - last_good > STREAM_STALE_S and not self.stale:
                    self.stale = True
                    print(f"[Camera] Mất tín hiệu, thử nối lại: {mask_credentials(self.rtsp_url)}")
                    self._first.set()  # start() không chờ mãi nếu luồng không mở được
                if self._stop_event.wait(backoff):
                    break
                self.reconnects += 1
                backoff = min(RECONNECT_BACKOFF_MAX_S, backoff * 2)
            self._first.set()

    _cls = _NvdecStreamReader
    return _cls
