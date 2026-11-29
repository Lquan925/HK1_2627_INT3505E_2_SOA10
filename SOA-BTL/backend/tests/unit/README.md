# Unit test cho Documents

Các ca trong [test_documents.py](test_documents.py) dùng dữ liệu giả lập và chạy được khi Docker tắt. Bộ test cần Python 3.11 trở lên và các dependency phát triển của backend.

## Cách chạy

Mở PowerShell tại thư mục `SOA-BTL/backend`. Nếu đã cài môi trường `.venv` và dependency phát triển, có thể chạy ngay hai lệnh pytest.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest tests/unit/test_documents.py -v
.\.venv\Scripts\python.exe -m pytest tests/unit -q
```

Trên Linux/macOS, dùng `.venv/bin/python` thay cho `.\.venv\Scripts\python.exe`.

## Kết quả kiểm thử

| Phạm vi | Kết quả lần chạy trên Windows, Python 3.12.8 |
| --- | --- |
| Documents | **8/8 qua** trong 0,84 giây |
| Toàn bộ unit test backend | **11/11 qua** trong 0,80 giây, gồm 8 ca Documents và 3 ca cấu hình có sẵn |

| Nội dung | Ca kiểm tra |
| --- | --- |
| Chia chunk | Giữ phần chồng lấn và nhãn vị trí nguồn qua nhiều section |
| Validation | Từ chối khi gửi đồng thời `raw_text` và `sections`, hoặc tìm kiếm thiếu phạm vi tài liệu |
| Đọc TXT | Đọc được tiếng Việt UTF-8 có BOM và báo lỗi khi byte đầu vào sai mã hóa |
| Trích dẫn | Giữ đúng tài liệu, chunk và vị trí. Từ chối chunk lạ hoặc câu trích không có trong nguồn |

Luồng HTTP, phân quyền qua các adapter và truy vấn PostgreSQL/pgvector cần được kiểm tra bằng integration test.
