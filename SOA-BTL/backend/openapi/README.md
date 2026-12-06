# File OpenAPI tổng

File nộp: `openapi.bundled.yaml` (OpenAPI 3.0.3). File chứa đầy đủ các mô-đun và chỉ dùng tham chiếu nội bộ.

## Chạy thử API

1. Từ thư mục gốc dự án, chạy `docker compose up --build -d` theo hướng dẫn trong `backend/README.md` (bao gồm migration database nếu chưa thực hiện).
2. Mở `http://localhost:8000/docs/` để thử API trên Swagger UI cùng backend, tránh vấn đề CORS hoặc quyền truy cập mạng local từ Swagger Editor.
3. Gọi `POST /client-sessions` không cần body hoặc token. Kết quả thành công là HTTP `201`.
4. Sao chép `session_token` trong kết quả, nhấn **Authorize** và nhập token để Swagger gửi header `X-Session-Token` cho các API cần phiên.

Nếu nhập bản tổng vào Swagger Editor, server mặc định là `http://localhost:8000/api/v1`, không phải `https://editor.swagger.io/api/v1`. Backend phải đang chạy trên máy dùng trình duyệt. Nếu backend ở máy/cổng khác, chọn server tùy chỉnh và sửa `baseUrl`.

Swagger Editor chỉ hiển thị đặc tả, không chạy backend. Gọi từ Editor sang backend local có thể bị trình duyệt chặn do CORS hoặc quyền mạng local; khi đó dùng `/docs/` của backend như bước 2. Không cần thay đổi cấu hình bảo mật backend để thử bằng cách này.

Các endpoint có trong đặc tả không đồng nghĩa tất cả đã triển khai. Xem trạng thái triển khai trong `openapi_modular/openapi_modular/README.md`.

## Tạo lại file

Từ thư mục gốc, dùng môi trường Python của backend đã cài PyYAML:

```powershell
.\backend\.venv\Scripts\python.exe backend/scripts/bundle_openapi.py
```

Sửa các file mô-đun rồi tạo lại bản tổng; không sửa trực tiếp file sinh tự động.
