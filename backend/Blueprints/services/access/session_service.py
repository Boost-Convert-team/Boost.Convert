import uuid

from flask import session

ANONYMOUS_SESSION_KEY = "anon_id"


def get_anonymous_session_id() -> str:
    if ANONYMOUS_SESSION_KEY not in session:
        session[ANONYMOUS_SESSION_KEY] = str(uuid.uuid4())

    return session[ANONYMOUS_SESSION_KEY]
