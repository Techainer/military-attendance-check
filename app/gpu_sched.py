"""Logic thuần (không import torch/CUDA) cho đa GPU và gộp batch chéo camera.

- ``GpuAssigner``: chia camera cho các GPU, ưu tiên GPU ít việc nhất (có trọng số).
- ``MicroBatcher``: gom yêu cầu từ nhiều camera thành lô nhỏ trong vài ms rồi gọi
  một hàm ``infer_fn(list) -> list`` một lần. Mỗi camera chỉ có một yêu cầu đang
  chờ tại một thời điểm (vòng AI của camera chờ kết quả rồi mới gửi khung kế),
  nên không cần hàng đợi "khung mới nhất" riêng: khung luôn mới.

Tách riêng để test được trên CPU với model giả (tests/test_gpu_sched.py).
"""

import queue
import threading
import time
from concurrent.futures import Future
from typing import Callable, Dict, List, Optional, Sequence


class GpuAssigner:
    """Chia camera cho GPU theo "ít tải nhất"; hoà thì lấy GPU chỉ số nhỏ hơn.

    ``acquire(token)`` trả chỉ số GPU và nhớ gán (idempotent theo token);
    ``release(token)`` trả lại. Token là khoá duy nhất cho mỗi detector (không
    dùng camera_id để một detector mới cùng camera không bị release nhầm)."""

    def __init__(self, gpus: Sequence[int], weights: Optional[Dict[int, float]] = None):
        if not gpus:
            raise ValueError("cần ít nhất một GPU")
        self.gpus = tuple(gpus)
        self.weights = {g: float((weights or {}).get(g, 1.0)) for g in self.gpus}
        self._owner: Dict[object, int] = {}
        self._lock = threading.Lock()

    def loads(self) -> Dict[int, int]:
        with self._lock:
            return self._loads_locked()

    def _loads_locked(self) -> Dict[int, int]:
        out = {g: 0 for g in self.gpus}
        for g in self._owner.values():
            out[g] += 1
        return out

    def acquire(self, token) -> int:
        with self._lock:
            if token in self._owner:
                return self._owner[token]
            loads = self._loads_locked()
            # tải / trọng số: GPU mạnh hơn (trọng số cao) nhận nhiều camera hơn
            gpu = min(self.gpus, key=lambda g: (loads[g] / self.weights[g], g))
            self._owner[token] = gpu
            return gpu

    def release(self, token) -> None:
        with self._lock:
            self._owner.pop(token, None)

    def gpu_of(self, token) -> Optional[int]:
        with self._lock:
            return self._owner.get(token)


class MicroBatcher:
    """Một luồng worker gom yêu cầu thành lô.

    ``submit(item)`` trả ``concurrent.futures.Future``. Worker lấy yêu cầu đầu
    tiên (chặn), rồi chờ thêm tối đa ``max_wait_s`` hoặc tới khi đủ ``max_batch``
    thì gọi ``infer_fn(items)``. ``infer_fn`` phải trả list cùng độ dài; ném lỗi
    thì mọi future trong lô nhận lỗi đó (không làm chết worker).
    """

    def __init__(self, infer_fn: Callable[[List], List], max_batch: int = 16,
                 max_wait_s: float = 0.004, name: str = "batcher",
                 finish_fn: Optional[Callable] = None):
        # finish_fn đặt -> chạy 2 tầng gối đầu (pipeline): luồng gom lô gọi
        # infer_fn(items) -> handle (tiền xử lý + đẩy việc lên GPU, không chờ),
        # rồi một luồng thứ hai gọi finish_fn(handle) -> results (chạy model, chờ
        # kết quả). Lúc luồng 2 chờ GPU, luồng 1 đã gom + tiền xử lý lô kế tiếp.
        self.infer_fn = infer_fn
        self.finish_fn = finish_fn
        self._q2: "queue.Queue" = queue.Queue(maxsize=2)
        self.max_batch = max(1, int(max_batch))
        self.max_wait_s = max(0.0, float(max_wait_s))
        self._q: "queue.Queue" = queue.Queue()
        self._stop = threading.Event()
        self.batch_sizes: List[int] = []   # lịch sử gần đây, cho thống kê
        self.batches = 0
        self.items = 0
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()
        self._thread2 = None
        if finish_fn is not None:
            self._thread2 = threading.Thread(target=self._run2, name=name + "-fin", daemon=True)
            self._thread2.start()

    def submit(self, item) -> Future:
        fut: Future = Future()
        if self._stop.is_set():
            fut.set_exception(RuntimeError("batcher đã dừng"))
            return fut
        self._q.put((item, fut))
        return fut

    def collect(self) -> Optional[list]:
        """Gom một lô (item, future); None nếu đã dừng. Tách ra để test."""
        while not self._stop.is_set():
            try:
                first = self._q.get(timeout=0.2)
                break
            except queue.Empty:
                continue
        else:
            return None
        batch = [first]
        deadline = time.monotonic() + self.max_wait_s
        while len(batch) < self.max_batch:
            try:  # đã có sẵn thì lấy ngay, không chờ
                batch.append(self._q.get_nowait())
                continue
            except queue.Empty:
                pass
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                batch.append(self._q.get(timeout=remaining))
            except queue.Empty:
                break
        return batch

    def run_batch(self, batch: list) -> None:
        items = [b[0] for b in batch]
        futs = [b[1] for b in batch]
        self.batches += 1
        self.items += len(items)
        self.batch_sizes.append(len(items))
        if len(self.batch_sizes) > 512:
            del self.batch_sizes[:256]
        try:
            results = self.infer_fn(items)
            if self.finish_fn is not None:
                self._q2.put((results, futs))
                return
            if len(results) != len(futs):
                raise RuntimeError(f"infer_fn trả {len(results)} kết quả cho {len(futs)} yêu cầu")
        except BaseException as e:  # noqa: BLE001 — chuyển lỗi cho người gọi
            for f in futs:
                if not f.done():
                    f.set_exception(e)
            return
        for f, r in zip(futs, results):
            if not f.done():
                f.set_result(r)

    def _run2(self) -> None:
        while not self._stop.is_set():
            try:
                handle, futs = self._q2.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                results = self.finish_fn(handle)
                if len(results) != len(futs):
                    raise RuntimeError(f"finish_fn trả {len(results)} kết quả cho {len(futs)} yêu cầu")
            except BaseException as e:  # noqa: BLE001
                for f in futs:
                    if not f.done():
                        f.set_exception(e)
                continue
            for f, r in zip(futs, results):
                if not f.done():
                    f.set_result(r)

    def _run(self) -> None:
        while True:
            batch = self.collect()
            if batch is None:
                return
            self.run_batch(batch)

    def stats(self) -> dict:
        sizes = self.batch_sizes[-256:]
        return {
            "batches": self.batches, "items": self.items,
            "avg_batch": round(sum(sizes) / len(sizes), 2) if sizes else 0.0,
            "max_batch": max(sizes) if sizes else 0,
            "queued": self._q.qsize(),
        }

    def stop(self) -> None:
        self._stop.set()
        # đợi worker thoát để không còn việc GPU đang chạy khi tiến trình dọn (tránh
        # crash lúc thoát do ORT/CUDA bị huỷ dưới chân luồng daemon)
        for t in (self._thread, self._thread2):
            if t is not None and t is not threading.current_thread():
                t.join(3.0)
        # xả hàng đợi còn lại để không ai chờ mãi
        while True:
            try:
                _item, fut = self._q.get_nowait()
            except queue.Empty:
                break
            if not fut.done():
                fut.set_exception(RuntimeError("batcher đã dừng"))
