from Blueprints.admin.routes import admin_bp
from Blueprints.auth.authentication import auth_bp
from Blueprints.auth.password_reset import password_reset_bp
from Blueprints.auth.devices import init_devices
from Blueprints.billing.routes import init_billing
from Blueprints.main.tool_intro import register_tool_intro_helpers
from Blueprints.services.access.upload_limits import register_upload_limit_helpers
from Blueprints.converter_routes import CONVERTER_BLUEPRINTS
from Blueprints.document_requests.routes import document_requests_bp
from Blueprints.main.home import home_bp
from Blueprints.main.planos import planos_bp
from Blueprints.routines.routes import routines_bp
from Blueprints.teams.routes import teams_bp

MAIN_BLUEPRINTS = (
    auth_bp,
    password_reset_bp,
    home_bp,
    planos_bp,
    teams_bp,
    routines_bp,
    document_requests_bp,
    admin_bp,
)

ALL_BLUEPRINTS = (
    *MAIN_BLUEPRINTS,
    *CONVERTER_BLUEPRINTS,
)


def register_blueprints(app):
    for blueprint in ALL_BLUEPRINTS:
        app.register_blueprint(blueprint)

    init_billing(app)
    init_devices(app)
    register_upload_limit_helpers(app)
    register_tool_intro_helpers(app)
