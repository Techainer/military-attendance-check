"""Đọc/ghi các file JSON dạng danh sách dùng chung (thời khoá biểu, nhật ký điểm danh)."""

import json
import os
import tempfile
from pathlib import Path
from typing import List


def read_json_list(path: Path) -> List[dict]:
    """Đọc file JSON dạng danh sách. File thiếu hoặc hỏng thì trả về danh sách rỗng."""
    if not path.exists():
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception as e:
        print(f"[storage] Lỗi đọc {path.name}: {e}")
        return []


def write_json_list(path: Path, data: List[dict]) -> None:
    """Ghi danh sách ra file JSON, NGUYÊN TỬ: ghi file tạm cùng thư mục rồi
    ``os.replace``. Ghi thẳng bằng ``open(path, "w")`` cắt file về rỗng trước
    khi ghi — một luồng khác đọc đúng lúc đó (hoặc máy mất điện giữa chừng) sẽ
    thấy file rỗng/hỏng, ``read_json_list`` trả ``[]`` rồi ghi đè → mất sạch dữ liệu.
    """
    path = Path(path)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        tmp = None
    except Exception as e:
        print(f"[storage] Lỗi ghi {path.name}: {e}")
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass
