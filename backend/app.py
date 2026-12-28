import mimetypes
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

load_dotenv()

import pip_system_certs.wrapt_requests  # noqa: F401
from Blueprints.auth.session_guard import load_session_user
from Blueprints.main.seo_helpers import LOGO_PATH, organization_schema, public_url, robots_for_path
from Blueprints.main.tool_search import build_tool_search_index
from Blueprints.main.tools_registry import build_tool_counts
from Blueprints.services.convertions_services.runtime.file_cleanup import (
    ensure_cleanup_running,
)
from Blueprints.services.convertions_services.runtime.media_dependencies import (
    configure_media_dependencies,
)
from Blueprints.services.privacy.file_retention import localize_removed_filename
from assets import init_assets
from commands import register_cli
from config import Config
from error_pages import register_error_handlers
from extensions import db, lm, oauth
from flask_migrate import Migrate
from i18n.cache import cached_by_language
from i18n.languages import LANGUAGES
from i18n.request_language import current_language
from i18n.setup import init_i18n
from models import utc_now
from register_blueprints import register_blueprints
from security import init_security
from trailing_slash import init_trailing_slash_redirect

migrate = Migrate()

def create_app() -> Flask:
    configure_media_dependencies()
    mimetypes.add_type("image/webp", ".webp")

    app = Flask(
        __name__,
        template_folder="../frontend/templates",
        static_folder="../frontend/static",
    )
    app.config.from_object(Config)
    app.config.setdefault("CONVERSION_PROCESS_STARTED_AT", utc_now())
    app.secret_key = app.config["SECRET_KEY"]

    db.init_app(app)
    migrate.init_app(app, db)
    lm.init_app(app)
    init_security(app)
    init_i18n(app)
    app.jinja_env.filters["visible_filename"] = localize_removed_filename
    init_assets(app)
    init_trailing_slash_redirect(app)

    oauth.init_app(app)
    oauth.register(
        name="google",
        client_id=app.config["GOOGLE_CLIENT_ID"],
        client_secret=app.config["GOOGLE_CLIENT_SECRET"],
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )

    @lm.user_loader
    def user_loader(user_id: str):
        return load_session_user(user_id)

    @cached_by_language(maxsize=len(LANGUAGES))
    def get_cached_tool_search_index():
        return build_tool_search_index(current_language())

    @lru_cache(maxsize=1)
    def get_asset_versions():
        favicon_path = Path(app.static_folder) / "img" / "favicon-192.png"
        css_path = Path(app.static_folder) / "css"
        js_path = Path(app.static_folder) / "js"
        css_version = (
            int(max(path.stat().st_mtime for path in css_path.rglob("*.css")))
            if css_path.exists()
            else 0
        )
        js_version = (
            int(max(path.stat().st_mtime for path in js_path.rglob("*.js")))
            if js_path.exists()
            else 0
        )

        return {
            "favicon_version": int(favicon_path.stat().st_mtime) if favicon_path.exists() else 0,
            "css_version": css_version,
            "js_version": js_version,
        }

    @app.context_processor
    def inject_global_template_data():
        asset_versions = get_asset_versions()

        return {
            **asset_versions,
            "tool_search_index": get_cached_tool_search_index(),
            "tool_counts": build_tool_counts(),
            "default_canonical_url": public_url(request.path),
            "default_og_image_url": public_url(LOGO_PATH),
            "default_robots": robots_for_path(request.path),
            "site_schemas": [organization_schema()],
            "drive_picker": app.config["DRIVE_PICKER"],
        }

    @app.before_request
    def cleanup_conversion_files() -> None:
        ensure_cleanup_running(app)

    @app.get("/favicon.ico")
    def favicon():
        return send_from_directory(
            app.static_folder,
            "img/favicon.ico",
            mimetype="image/vnd.microsoft.icon",
            max_age=86400,
        )

    @app.get("/health")
    def health():
        try:
            db.session.execute(text("SELECT 1"))
        except SQLAlchemyError:
            db.session.rollback()
            return jsonify({"status": "unavailable"}), 503

        return jsonify({"status": "ok"}), 200

    @app.get("/google8d88adeac885fa39.html")
    def google_search_console_verification():
        project_root = Path(__file__).resolve().parent.parent

        return send_from_directory(project_root, "google8d88adeac885fa39.html")

    register_blueprints(app)
    register_error_handlers(app)
    register_cli(app)

    return app
