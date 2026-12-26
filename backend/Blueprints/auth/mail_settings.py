import os
from dataclasses import dataclass

from Blueprints.main.seo_helpers import SUPPORT_EMAIL

GMAIL_HOST = "smtp.gmail.com"
STARTTLS_PORT = 587


@dataclass(frozen=True)
class MailSettings:
    username: str
    password: str
    host: str = GMAIL_HOST
    port: int = STARTTLS_PORT
    timeout_seconds: float = 20.0

    @classmethod
    def from_env(cls) -> "MailSettings":
        return cls(
            username=os.getenv("MAIL_USERNAME", "").strip() or SUPPORT_EMAIL,
            password="".join(os.getenv("MAIL_PASSWORD", "").split()),
            host=os.getenv("MAIL_HOST", "").strip() or GMAIL_HOST,
            port=int(os.getenv("MAIL_PORT", "").strip() or STARTTLS_PORT),
        )

    @property
    def enabled(self) -> bool:
        return bool(self.password)
