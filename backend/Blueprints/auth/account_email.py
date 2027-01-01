import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from threading import Thread

from Blueprints.auth.mail_settings import MailSettings
from Blueprints.main.seo_helpers import SITE_NAME
from i18n.markers import translatable
from i18n.messages import translate

PASSWORD_RESET_SUBJECT = translatable("Crie uma nova senha no BoostConvert")
PASSWORD_RESET_TEXT = translatable("""Recebemos um pedido para criar uma nova senha da sua conta no BoostConvert.

Abra este link para escolher a senha:
{link}

O link funciona uma vez só e vale por {minutes} minutos. Se ele vencer, use "Esqueci minha senha" de novo.
Se não foi você, ignore esta mensagem: sua senha continua a mesma.
""")

TEAM_INVITE_SUBJECT = translatable("Convite para o BoostConvert PRO Equipe")
TEAM_INVITE_TEXT = translatable("""{owner_email} convidou você para usar o BoostConvert PRO na equipe.

Abra este link e entre com o e-mail {recipient}:
{link}

Você não paga nada. Se não esperava este convite, ignore esta mensagem.
""")

DOCUMENTS_RECEIVED_SUBJECT = translatable("Documentos recebidos: {title}")
DOCUMENTS_RECEIVED_TEXT = translatable("""Os documentos do pedido "{title}" chegaram.

Abra este link para ver e baixar tudo em PDF:
{link}

Os arquivos são apagados na data do pedido. Baixe antes disso.
""")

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
    message["Subject"] = translate(PASSWORD_RESET_SUBJECT)
    message.set_content(translate(PASSWORD_RESET_TEXT, link=link, minutes=minutes))

    return message


def build_team_invite_email(
    settings: MailSettings,
    recipient: str,
    owner_email: str,
    link: str,
) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr((SITE_NAME, settings.username))
    message["To"] = recipient
    message["Subject"] = translate(TEAM_INVITE_SUBJECT)
    message.set_content(
        translate(
            TEAM_INVITE_TEXT,
            owner_email=owner_email,
            recipient=recipient,
            link=link,
        )
    )

    return message


def build_documents_received_email(
    settings: MailSettings,
    recipient: str,
    title: str,
    link: str,
) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr((SITE_NAME, settings.username))
    message["To"] = recipient
    message["Subject"] = translate(DOCUMENTS_RECEIVED_SUBJECT, title=title)
    message.set_content(translate(DOCUMENTS_RECEIVED_TEXT, title=title, link=link))

    return message


def send_in_background(settings: MailSettings, *messages: EmailMessage) -> None:
    Thread(
        target=deliver,
        args=(settings, *messages),
        name="account-email",
        daemon=True,
    ).start()


def deliver(settings: MailSettings, *messages: EmailMessage) -> None:
    try:
        with smtplib.SMTP(settings.host, settings.port, timeout=settings.timeout_seconds) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(settings.username, settings.password)

            for message in messages:
                send_or_log(smtp, message)
    except (OSError, smtplib.SMTPException) as error:
        logger.error("Falha ao enviar e-mail de conta: %s", type(error).__name__)


def send_or_log(smtp: smtplib.SMTP, message: EmailMessage) -> None:
    try:
        smtp.send_message(message)
    except smtplib.SMTPResponseException as error:
        logger.error("E-mail de conta recusado pelo servidor: %s", error.smtp_code)
    except smtplib.SMTPRecipientsRefused:
        logger.error("E-mail de conta com destinatário recusado")
