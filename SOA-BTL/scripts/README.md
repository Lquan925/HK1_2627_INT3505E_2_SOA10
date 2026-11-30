# Script dự án

Dành cho các script setup, phát triển cục bộ, kiểm tra và quản trị cơ sở dữ liệu.

Script kiểm tra cấu hình và gọi thử AI nằm tại
[`backend/scripts/check_ai.py`](../backend/scripts/check_ai.py); xem
[hướng dẫn chạy](../backend/scripts/README.md). Mặc định chỉ kiểm tra cấu hình;
gọi provider thật cần truyền các cờ tương ứng và có API key hợp lệ.

Mỗi script cần ghi rõ cách chạy và cấu hình cần thiết. Nhận secret từ cấu hình cục bộ; không nhúng API key hoặc dữ liệu sinh viên trong script.
