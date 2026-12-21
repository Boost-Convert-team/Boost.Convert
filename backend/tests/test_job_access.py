import sys
import unittest
from pathlib import Path

from flask import Flask, session
from flask_login import login_user
from werkzeug.exceptions import NotFound


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.main.job_access import MAX_BATCH_JOB_IDS, can_access_job, parse_batch_job_ids
from extensions import db, lm
from models import ConversionJob, Usuario


class JobAccessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = Flask(__name__)
        self.app.config.update(
            SECRET_KEY="test-secret-with-enough-length-123",
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
        )
        db.init_app(self.app)
        lm.init_app(self.app)
        lm.user_loader(lambda user_id: db.session.get(Usuario, int(user_id)))

        with self.app.app_context():
            db.create_all()

    def tearDown(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def build_job(self, user_id: int | None, session_id: str | None) -> ConversionJob:
        return ConversionJob(
            id="job-1",
            user_id=user_id,
            session_id=session_id,
            tool_name="png_to_jpg",
            original_filename="foto.png",
            output_filename="foto.jpg",
            input_path="",
            output_path="",
        )

    def test_anonymous_visitor_without_session_cannot_open_logged_user_job(self) -> None:
        job = self.build_job(user_id=7, session_id=None)

        with self.app.test_request_context("/"):
            self.assertFalse(can_access_job(job))

    def test_anonymous_visitor_opens_only_own_session_job(self) -> None:
        job = self.build_job(user_id=None, session_id="anon-a")

        with self.app.test_request_context("/"):
            session["anon_id"] = "anon-a"
            self.assertTrue(can_access_job(job))

            session["anon_id"] = "anon-b"
            self.assertFalse(can_access_job(job))

    def test_logged_user_opens_only_own_job(self) -> None:
        with self.app.app_context():
            owner = Usuario(email="dono@example.com")
            other = Usuario(email="outro@example.com")
            db.session.add_all([owner, other])
            db.session.commit()
            job = self.build_job(user_id=owner.id, session_id=None)

            with self.app.test_request_context("/"):
                login_user(owner)
                self.assertTrue(can_access_job(job))

            with self.app.test_request_context("/"):
                login_user(other)
                self.assertFalse(can_access_job(job))

    def test_batch_with_too_many_ids_is_refused(self) -> None:
        job_ids = ",".join(f"job-{index}" for index in range(MAX_BATCH_JOB_IDS + 1))

        with self.assertRaises(NotFound):
            parse_batch_job_ids(job_ids)

        self.assertEqual(["a", "b"], parse_batch_job_ids("a,,b"))


if __name__ == "__main__":
    unittest.main()
