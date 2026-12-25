import sys
import tempfile
import uuid
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app import create_app
from config import Config
from extensions import db
from models import ConversionJob, utc_now
from security import CSRF_FIELD_NAME, CSRF_SESSION_KEY, clear_rate_limit_state

CSRF_TOKEN = "test-csrf-token-with-enough-length-123"
VISITOR_ID = "visitante-a"


class QaApp:
    def __init__(self) -> None:
        clear_rate_limit_state()
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        self.app = create_app()
        self.app.config.update(TESTING=True)
        self.app.instance_path = self.temp_dir.name
        self.conversions_root = Path(self.temp_dir.name) / "conversions"

        with self.app.app_context():
            db.create_all()

    def close(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

        self.temp_dir.cleanup()

    def visitor(self, visitor_id: str = VISITOR_ID, user_id: int | None = None):
        client = self.app.test_client()

        with client.session_transaction() as session:
            session[CSRF_SESSION_KEY] = CSRF_TOKEN
            session["anon_id"] = visitor_id

            if user_id is not None:
                session["_user_id"] = str(user_id)
                session["_fresh"] = True

        return client

    def add_job(self, status: str = "queued", content: bytes = b"resultado", **fields) -> str:
        job_id = str(uuid.uuid4())
        job_dir = self.conversions_root / job_id
        job_dir.mkdir(parents=True)
        input_path = job_dir / "input.txt"
        output_path = job_dir / "output.pdf"
        input_path.write_text("entrada", encoding="utf-8")

        if status == "done":
            output_path.write_bytes(content)

        values = {
            "session_id": VISITOR_ID,
            "tool_name": "text_to_pdf",
            "original_filename": "Petição inicial.txt",
            "output_filename": "Petição inicial.pdf",
            "created_at": utc_now(),
            "finished_at": utc_now() if status in ("done", "failed") else None,
            **fields,
        }

        with self.app.app_context():
            db.session.add(
                ConversionJob(
                    id=job_id,
                    status=status,
                    input_path=str(input_path),
                    output_path=str(output_path),
                    **values,
                )
            )
            db.session.commit()

        return job_id

    def job(self, job_id: str) -> ConversionJob:
        with self.app.app_context():
            job = db.session.get(ConversionJob, job_id)
            db.session.expunge(job)

            return job


def with_csrf(data: dict | None = None) -> dict:
    return {**(data or {}), CSRF_FIELD_NAME: CSRF_TOKEN}
