"""Create and configure independent Flask application instances."""

from pathlib import Path

from dotenv import load_dotenv
from flask import Flask

from .api import register_blueprints
from .api.docs import register_api_docs
from .config import get_config
from .errors import register_error_handlers
from .extensions import db, migrate
from .logging import configure_logging
from .shared.deprecation import register_api_deprecation
from .shared.monitoring import register_monitoring
from .shared.rate_limit import register_rate_limiter
from .shared.security import register_security_headers


def create_app(config: dict | None = None) -> Flask:
    """Initialize the scaffold; business endpoints will be added later."""
    load_dotenv(Path.cwd() / ".env")

    app = Flask(__name__)
    app.config.from_mapping(get_config())
    if config is not None:
        app.config.update(config)

    db.init_app(app)

    # Register all ERD tables before Alembic or the CLI accesses metadata.
    from .modules.auth import models as auth_models  # noqa: F401
    from .modules.chat.auth import ChatAuthAdapter
    from .modules.chat import models as chat_models  # noqa: F401
    from .modules.chat.summary_adapter import DocumentChatAdapter
    from .modules.documents import models as document_models  # noqa: F401
    from .modules.documents.auth import DocumentAuthAdapter
    from .modules.documents.ai import DocumentAIAdapter
    from .modules.grade_planning import models as grade_models  # noqa: F401
    from .modules.quiz_review import models as quiz_models  # noqa: F401
    from .modules.recommendations import models as recommendation_models  # noqa: F401

    # Use the real token/consent implementation, preserving explicit overrides.
    # Portal authorization remains a separate verifier for course/source access.
    app.config.setdefault("CHAT_AUTH", ChatAuthAdapter())
    app.config.setdefault("DOCUMENT_AUTH", DocumentAuthAdapter())
    app.config.setdefault("DOCUMENT_AI", DocumentAIAdapter())
    app.config.setdefault("DOCUMENT_CHAT", DocumentChatAdapter())
    if app.config.get("LOCAL_DEMO_ENABLED") and "PORTAL_ACCESS" not in app.config:
        from .integrations.local_demo import LocalDemoPortalAccess

        app.config["PORTAL_ACCESS"] = LocalDemoPortalAccess(
            app.config["LOCAL_DEMO_OWNER_ID"],
            [course.strip() for course in app.config["LOCAL_DEMO_COURSE_IDS"].split(",") if course.strip()],
        )
        app.logger.warning("Local demo: manual single-owner Portal grants enabled; not school-verified.")

    migrate.init_app(app, db, directory="migrations")
    configure_logging(app)
    register_monitoring(app)
    register_security_headers(app)
    register_api_deprecation(app)
    register_rate_limiter(app)
    register_error_handlers(app)
    register_blueprints(app)
    register_api_docs(app)
    from .seed import register_seed_commands

    register_seed_commands(app)
    return app
