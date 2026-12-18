"""Đặt mật khẩu tài khoản dựng sẵn cho các bài kiểm (app/auth.py không còn mật
khẩu mặc định trong mã nguồn). Chạy trước khi bất kỳ test nào nạp app.auth."""

import os

os.environ.setdefault("CBQH_PASSWORD", "cbqh@2026")
os.environ.setdefault("QTHT_PASSWORD", "qtht@2026")
