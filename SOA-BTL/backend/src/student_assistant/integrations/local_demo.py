"""Operator-configured, single-owner grants for a localhost demonstration.

This is a manual development allowlist, not verification against the school.
The default application remains closed when this mode is not enabled.
"""

import re
from uuid import UUID


class LocalDemoPortalAccess:
    def __init__(self, owner_id, course_ids):
        raw_owner = str(owner_id).strip() if owner_id is not None else ""
        self.allow_any_owner = raw_owner == "*"
        self.owner_id = None if self.allow_any_owner else UUID(raw_owner)
        self.course_ids = frozenset(course_ids)
        if not self.course_ids or any(course != "*" and not re.fullmatch(r"[0-9]+", course) for course in self.course_ids):
            raise ValueError("LOCAL_DEMO_COURSE_IDS must contain numeric Portal course IDs or *")

    def can_access_course(self, owner_id, course_id):
        owner_ok = isinstance(owner_id, UUID) if self.allow_any_owner else owner_id == self.owner_id
        return (owner_ok and isinstance(course_id, str)
                and re.fullmatch(r"[0-9]+", course_id) is not None
                and ("*" in self.course_ids or course_id in self.course_ids))

    def can_access_source(self, owner_id, course_id, external_doc_id):
        if not self.can_access_course(owner_id, course_id):
            return False
        # A manual grant to this course covers its numeric file IDs and the
        # extension's canonical course-page snapshots, still bound to this course.
        return bool(re.fullmatch(r"[0-9]+", external_doc_id) or re.fullmatch(
            rf"page-courses-{re.escape(course_id)}(?:-(?:modules(?:-(?:items-)?[0-9]+)?|pages-[a-zA-Z0-9_-]+|assignments-syllabus|files(?:-[a-zA-Z0-9_-]+)?))?",
            external_doc_id,
        ))
