from authlib.integrations.flask_client import OAuth
from flask_login import LoginManager

from db import db


lm = LoginManager()
lm.login_view = "auth.login"
lm.session_protection = "strong"

oauth = OAuth()

__all__ = ["db", "lm", "oauth"]
