"""Local COURSE_CONTEXT demo with an explicit, narrowly scoped source allowlist.

Run from backend/: set DEMO_OWNER_ID to a real client-session UUID, then run
.venv/Scripts/python.exe demo_server.py. This does not verify a real Portal.
"""

import os
from pathlib import Path
from uuid import UUID

from dotenv import load_dotenv
from flask import request

from student_assistant import create_app
from student_assistant.errors import ApiError
from student_assistant.shared.auth import has_consent, read_session_token, resolve_session


def register_demo_diagnostics(app, owner_id):
    """Explain demo sync denials without logging tokens or document content."""
    @app.after_request
    def explain_sync_denial(response):
        if request.path != "/api/v1/documents/sync" or response.status_code != 403:
            return response
        try:
            session = resolve_session(read_session_token())
        except ApiError:
            session = None
        data = (request.get_json(silent=True) or {}) if request.is_json else request.form
        if not isinstance(data, dict) and request.is_json:
            return response
        course = data.get("course_id")
        source = data.get("external_doc_id")
        purpose = data.get("purpose")
        details = {
            "expected_client_session_id": str(owner_id),
            "actual_client_session_id": str(session.id) if session is not None else None,
            "session_matches_demo_owner": session is not None and session.id == owner_id,
            "course_is_SOA": course == "SOA",
            "source_is_demo_soa_01": source == "demo-soa-01",
            "purpose_is_KNOWLEDGE_QA": purpose == "KNOWLEDGE_QA",
            "has_matching_consent": session is not None and has_consent(
                session.id, "COURSE_DOCUMENTS", purpose, course,
            ),
        }
        body = response.get_json()
        if isinstance(body, dict):
            body["demo_checks"] = details
            response.set_data(app.json.dumps(body))
        return response


class DemoPortalAccess:
    def __init__(self, owner_id: UUID):
        self.owner_id = owner_id

    def can_access_course(self, owner_id: UUID, course_id: str) -> bool:
        return owner_id == self.owner_id and course_id == "SOA"

    def can_access_source(self, owner_id: UUID, course_id: str, external_doc_id: str) -> bool:
        return (self.can_access_course(owner_id, course_id)
                and external_doc_id == "demo-soa-01")


def main():
    # create_app loads .env relative to cwd; keep this local entrypoint stable
    # when invoked from the repository root too. Existing env vars take priority.
    load_dotenv(Path(__file__).resolve().parent / ".env", override=False)
    try:
        owner_id = UUID(os.environ.get("DEMO_OWNER_ID", ""))
    except ValueError:
        raise SystemExit("Set DEMO_OWNER_ID to the client_session_id issued by POST /api/v1/client-sessions.") from None

    app = create_app({"PORTAL_ACCESS": DemoPortalAccess(owner_id)})
    register_demo_diagnostics(app, owner_id)
    print("Local demo only: one owner, SOA, demo-soa-01. Real Portal access is not verified.")
    print(f"Demo client_session_id: {owner_id}")
    app.run(host="127.0.0.1", port=8001, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
