import smtplib
import ssl
import subprocess
import sys
from getpass import getpass
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.auth.mail_settings import MailSettings
from Blueprints.main.seo_helpers import SUPPORT_EMAIL

ENV_PATH = BACKEND_ROOT / ".env"
PASSWORD_KEY = "MAIL_PASSWORD="
SERVICE_NAME = "boostconvert"


def main() -> None:
    password = "".join(getpass(f"Senha de app do Gmail de {SUPPORT_EMAIL} (não aparece ao digitar): ").split())

    if not password:
        sys.exit("Nenhuma senha informada. Nada mudou.")

    if not is_accepted_by_gmail(MailSettings(username=SUPPORT_EMAIL, password=password)):
        sys.exit("O Gmail recusou essa senha. Nada mudou.")

    save_password(password)
    subprocess.run(["systemctl", "restart", SERVICE_NAME], check=True)
    print("Pronto: o Gmail aceitou e o Esqueci minha senha está no ar.")


def is_accepted_by_gmail(settings: MailSettings) -> bool:
    try:
        with smtplib.SMTP(settings.host, settings.port, timeout=settings.timeout_seconds) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(settings.username, settings.password)
    except smtplib.SMTPAuthenticationError:
        return False

    return True


def save_password(password: str) -> None:
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    kept = [line for line in lines if not line.startswith(PASSWORD_KEY)]
    ENV_PATH.write_text("\n".join([*kept, f"{PASSWORD_KEY}{password}", ""]), encoding="utf-8")


if __name__ == "__main__":
    main()
