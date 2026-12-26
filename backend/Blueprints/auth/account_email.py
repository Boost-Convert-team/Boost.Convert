import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from threading import Thread

from Blueprints.auth.mail_settings import MailSettings
from Blueprints.main.seo_helpers import SITE_NAME

PASSWORD_RESET_SUBJECT = "Crie uma nova senha no BoostConvert"
PASSWORD_RESET_TEXT = """Recebemos um pedido para criar uma nova senha da sua conta no BoostConvert.

Abra este link para escolher a senha:
{link}

O link funciona uma vez só e vale por {minutes} minutos. Se ele vencer, use "Esqueci minha senha" de novo.
Se não foi você, ignore esta mensagem: sua senha continua a mesma.
"""

logger = logging.getLogger(__name__)


def build_password_reset_email(
    settings: MailSettings,
    recipient: str,
    link: str,
    minutes: int,
) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr((SITE_NAME, settings.username))
    message["To"] = recipient
    message["Subject"] = PASSWORD_RESET_SUBJECT
    message.set_content(PASSWORD_RESET_TEXT.format(link=link, minutes=minutes))

    return message


def send_in_background(settings: MailSettings, message: EmailMessage) -> None:
    Thread(
        target=deliver,
        args=(settings, message),
        name="account-email",
        daemon=True,
    ).start()


def deliver(settings: MailSettings, message: EmailMessage) -> None:
    try:
        with smtplib.SMTP(settings.host, settings.port, timeout=settings.timeout_seconds) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(settings.username, settings.password)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as error:
        logger.error("Falha ao enviar e-mail de conta: %s", type(error).__name__)
