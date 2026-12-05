from uuid import UUID, uuid4

import pytest

from student_assistant import create_app
from student_assistant.integrations.local_demo import LocalDemoPortalAccess


def test_demo_grants_only_configured_owner_course_and_source_namespace():
    owner = uuid4()
    access = LocalDemoPortalAccess(owner, ["7040"])
    for source in ["1566719", "page-courses-7040", "page-courses-7040-modules", "page-courses-7040-files-1566719"]:
        assert access.can_access_source(owner, "7040", source)
        assert not access.can_access_source(uuid4(), "7040", source)
        assert not access.can_access_source(owner, "999", source)
    for source in ["page-courses-70401", "page-courses-999", "other", "https://example.com", "", "-1"]:
        assert not access.can_access_source(owner, "7040", source)


def test_demo_requires_explicit_valid_configuration():
    with pytest.raises(ValueError):
        LocalDemoPortalAccess("invalid", ["7040"])
    with pytest.raises(ValueError):
        LocalDemoPortalAccess(uuid4(), [])
    with pytest.raises(ValueError):
        LocalDemoPortalAccess(uuid4(), ["any-course"])


def test_all_course_demo_stays_bound_to_one_owner_and_current_course_sources():
    owner = uuid4()
    access = LocalDemoPortalAccess(owner, ["*"])
    for course in ["7040", "6870", "99999"]:
        assert access.can_access_course(owner, course)
        assert access.can_access_source(owner, course, "1566719")
        assert access.can_access_source(owner, course, f"page-courses-{course}-modules")
        assert not access.can_access_course(uuid4(), course)
        assert not access.can_access_source(owner, course, "page-courses-123")
    for course in ["*", "", "SOA", "6870/../7040"]:
        assert not access.can_access_course(owner, course)


def test_factory_demo_is_opt_in_and_preserves_injected_verifier():
    settings = {"SQLALCHEMY_DATABASE_URI": "sqlite://", "LOCAL_DEMO_ENABLED": False}
    assert "PORTAL_ACCESS" not in create_app(settings).config
    owner = uuid4()
    settings.update(LOCAL_DEMO_ENABLED=True, LOCAL_DEMO_OWNER_ID=str(owner), LOCAL_DEMO_COURSE_IDS="7040")
    verifier = create_app(settings).config["PORTAL_ACCESS"]
    assert verifier.can_access_course(UUID(str(owner)), "7040")
    assert not verifier.can_access_course(uuid4(), "7040")
    override = object()
    assert create_app({**settings, "PORTAL_ACCESS": override}).config["PORTAL_ACCESS"] is override


def test_wildcard_owner_and_course_allows_any_active_uuid_session_locally():
    access = LocalDemoPortalAccess("*", ["*"])
    for owner in (uuid4(), uuid4()):
        assert access.can_access_course(owner, "6870")
        assert access.can_access_course(owner, "7040")
        assert access.can_access_source(owner, "7040", "1566719")
        assert access.can_access_source(owner, "7040", "page-courses-7040-modules")
        assert not access.can_access_source(owner, "7040", "page-courses-6870")
    assert not access.can_access_course("not-a-uuid", "7040")
    assert not access.can_access_course(uuid4(), "SOA")
