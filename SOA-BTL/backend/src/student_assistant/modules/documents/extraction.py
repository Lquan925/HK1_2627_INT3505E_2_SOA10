"""Extract bounded text input while preserving page labels where available."""

from io import BytesIO
from pathlib import PurePath

from .errors import DocumentError
from .schemas import MAX_FILE_BYTES, MAX_TEXT_CHARS


def unreadable():
    return DocumentError(422, "DOCUMENT_UNREADABLE", "Không đọc được nội dung văn bản của tài liệu.")


def extract_upload(upload):
    payload = upload.stream.read(MAX_FILE_BYTES + 1)
    if len(payload) > MAX_FILE_BYTES:
        raise DocumentError(413, "DOCUMENT_TOO_LARGE", "File vượt giới hạn 8 MiB.")
    extension = PurePath(upload.filename or "").suffix.lower()
    if extension == ".txt":
        try:
            content = payload.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise unreadable() from exc
        if not content.strip() or "\x00" in content:
            raise unreadable()
        return [(content[:MAX_TEXT_CHARS], None)], len(content) > MAX_TEXT_CHARS
    if extension == ".pdf" and payload.startswith(b"%PDF-"):
        return extract_pdf(payload)
    raise unreadable()


def extract_pdf(payload):
    try:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError
    except ImportError as exc:
        raise DocumentError(
            503, "PDF_READER_UNAVAILABLE", "Hãy đồng bộ văn bản đã trích xuất hoặc cài thư viện đọc PDF.",
        ) from exc

    sections = []
    remaining = MAX_TEXT_CHARS
    try:
        reader = PdfReader(BytesIO(payload))
        if reader.is_encrypted:
            raise unreadable()
        partial = len(reader.pages) > 500
        for index, page in enumerate(reader.pages[:500], start=1):
            stream = page.get_contents()
            if stream is None or len(stream.get_data()) > 1024 * 1024:
                partial = True
                continue
            content = page.extract_text().replace("\x00", "").strip()
            if not content:
                partial = True
                continue
            if not remaining:
                partial = True
                break
            partial |= len(content) > remaining
            sections.append((content[:remaining], f"Trang {index}"))
            remaining -= min(len(content), remaining)
    except (PyPdfError, ValueError, KeyError, TypeError, IndexError, RecursionError) as exc:
        raise unreadable() from exc
    if not sections:
        raise unreadable()
    return sections, partial
