"""Local COURSE_CONTEXT demo with an explicit, narrowly scoped source allowlist.

Run from backend/: set DEMO_OWNER_ID to a real client-session UUID, then run
.venv/Scripts/python.exe demo_server.py. This does not verify a real Portal.
"""

import os
from pathlib import Path
from uuid import UUID

from dotenv import load_dotenv

from student_assistant import create_app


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
    print("Local demo only: one owner, SOA, demo-soa-01. Real Portal access is not verified.")
    app.run(host="127.0.0.1", port=8001, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
