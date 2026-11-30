"""Ranh giới tích hợp Portal bằng API chính thức nếu nhà trường cung cấp.

Chưa triển khai; không thu thập mật khẩu, cookie hay token phiên đăng nhập Portal.
Dữ liệu DOM được Extension lấy sau khi sinh viên cấp quyền, không do adapter này cào.
"""

from typing import Protocol
from uuid import UUID


class PortalAccess(Protocol):
    """Configure PORTAL_ACCESS with a server-side verifier when available.

    Neither consent nor a client-provided course/document ID is proof of Portal
    authorization. Implementations must verify current access independently.
    No permissive default or Portal network implementation is supplied here.
    """

    def can_access_course(self, owner_id: UUID, course_id: str) -> bool: ...

    def can_access_source(self, owner_id: UUID, course_id: str, external_doc_id: str) -> bool: ...
