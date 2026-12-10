"""
src/mailer.py

The e-mails of the accounts: checking an address, resetting a forgotten
password. Sent through the web API of a sending service when one is set
(MAIL_API: Brevo or Resend, with MAIL_API_KEY), else through the SMTP server
of .env (SMTP_*): STARTTLS on port 587, TLS from the start on 465. Without
either nothing is sent and the interface says so.

Each e-mail is written in the language of the interface that asked for it
(English when unknown), as plain text with its link on a line of its own.
"""
from __future__ import annotations

import logging
import smtplib
import ssl

import requests
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from src import config

logger = logging.getLogger(__name__)

TIMEOUT_S = 15


class MailError(RuntimeError):
    """The e-mail could not be sent: the message says what to check."""


# The web APIs of the sending services: where to post, and how the key is given
API_URLS = {"brevo": "https://api.brevo.com/v3/smtp/email", "resend": "https://api.resend.com/emails"}


def configured() -> bool:
    if config.MAIL_API:
        return bool(config.MAIL_API_KEY and config.MAIL_FROM)
    return bool(config.SMTP_HOST and config.MAIL_FROM)


_TEXTS = {
    "verify": {
        "en": ("Confirm your address for OStudy",
               "Hello{name},\n\nTo confirm that {email} is your address, open this link (valid 24 hours):\n\n"
               "{link}\n\nIf you did not ask for it, ignore this e-mail.\n\nOStudy"),
        "fr": ("Confirmez votre adresse pour OStudy",
               "Bonjour{name},\n\nPour confirmer que {email} est bien votre adresse, ouvrez ce lien "
               "(valable 24 heures) :\n\n{link}\n\nSi vous n'avez rien demandé, ignorez cet e-mail.\n\nOStudy"),
        "es": ("Confirma tu dirección para OStudy",
               "Hola{name}:\n\nPara confirmar que {email} es tu dirección, abre este enlace (válido 24 horas):\n\n"
               "{link}\n\nSi no lo pediste, ignora este correo.\n\nOStudy"),
        "ar": ("أكّد عنوانك في OStudy",
               "مرحبًا{name}،\n\nلتأكيد أن {email} هو عنوانك، افتح هذا الرابط (صالح 24 ساعة):\n\n"
               "{link}\n\nإن لم تطلب ذلك، تجاهل هذه الرسالة.\n\nOStudy"),
    },
    "reset": {
        "en": ("Choose a new OStudy password",
               "Hello{name},\n\nTo choose a new password for {email}, open this link (valid 1 hour):\n\n"
               "{link}\n\nEvery device signed in to this account will be signed out.\n"
               "If you did not ask for it, ignore this e-mail: your password stays the same.\n\nOStudy"),
        "fr": ("Choisissez un nouveau mot de passe OStudy",
               "Bonjour{name},\n\nPour choisir un nouveau mot de passe pour {email}, ouvrez ce lien "
               "(valable 1 heure) :\n\n{link}\n\nTous les appareils connectés à ce compte seront déconnectés.\n"
               "Si vous n'avez rien demandé, ignorez cet e-mail : votre mot de passe ne change pas.\n\nOStudy"),
        "es": ("Elige una nueva contraseña de OStudy",
               "Hola{name}:\n\nPara elegir una nueva contraseña para {email}, abre este enlace (válido 1 hora):\n\n"
               "{link}\n\nSe cerrará la sesión en todos los dispositivos de esta cuenta.\n"
               "Si no lo pediste, ignora este correo: tu contraseña no cambia.\n\nOStudy"),
        "ar": ("اختر كلمة مرور جديدة لـ OStudy",
               "مرحبًا{name}،\n\nلاختيار كلمة مرور جديدة لـ {email}، افتح هذا الرابط (صالح ساعة واحدة):\n\n"
               "{link}\n\nسيُسجَّل خروج كل الأجهزة المتصلة بهذا الحساب.\n"
               "إن لم تطلب ذلك، تجاهل هذه الرسالة: كلمة مرورك لا تتغير.\n\nOStudy"),
    },
}


def compose(kind: str, lang: str, email: str, name: str | None, link: str) -> tuple[str, str]:
    """(subject, body) of an e-mail of `kind` ("verify" or "reset")."""
    texts = _TEXTS[kind]
    subject, body = texts.get(lang) or texts["en"]
    return subject, body.format(name=f" {name}" if name else "", email=email, link=link)


def _api_request(to: str, subject: str, body: str) -> tuple[dict, dict]:
    """The headers and the JSON body each service documents for one plain-text e-mail."""
    if config.MAIL_API == "brevo":
        return ({"api-key": config.MAIL_API_KEY, "accept": "application/json"},
                {"sender": {"name": "OStudy", "email": config.MAIL_FROM}, "to": [{"email": to}],
                 "subject": subject, "textContent": body})
    return ({"Authorization": f"Bearer {config.MAIL_API_KEY}"},
            {"from": formataddr(("OStudy", config.MAIL_FROM)), "to": [to], "subject": subject, "text": body})


def _send_by_api(to: str, subject: str, body: str) -> None:
    headers, payload = _api_request(to, subject, body)
    service = config.MAIL_API.capitalize()
    try:
        reply = requests.post(API_URLS[config.MAIL_API], json=payload, headers=headers, timeout=TIMEOUT_S)
    except requests.RequestException as e:
        logger.error(f"E-mail not sent: {type(e).__name__}")
        raise MailError("The e-mail could not be sent now. Try again in a moment.") from e
    if reply.status_code in (401, 403):
        logger.error("%s refused the e-mail (%s): check MAIL_API_KEY and that MAIL_FROM is verified there",
                     service, reply.status_code)
        raise MailError(f"{service} refused the e-mail: check MAIL_API_KEY, and that the address MAIL_FROM "
                        "is verified there.")
    if reply.status_code >= 400:
        logger.error("%s did not send the e-mail (%s)", service, reply.status_code)
        raise MailError("The e-mail could not be sent now. Try again in a moment.")
    logger.info("E-mail sent through %s (%s)", service, subject)


def send(to: str, subject: str, body: str) -> None:
    if not configured():
        raise MailError("E-mail sending is not set up on this server.")
    if config.MAIL_API:
        _send_by_api(to, subject, body)
        return
    message = EmailMessage()
    message["From"] = formataddr(("OStudy", config.MAIL_FROM))
    message["To"] = to
    message["Subject"] = subject
    message["Message-ID"] = make_msgid(domain=config.MAIL_FROM.rsplit("@", 1)[-1])
    message.set_content(body)
    context = ssl.create_default_context()
    try:
        if config.SMTP_PORT == 465:
            server = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=TIMEOUT_S, context=context)
        else:
            server = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=TIMEOUT_S)
        with server:
            if config.SMTP_PORT != 465:
                server.starttls(context=context)
            if config.SMTP_USER:
                server.login(config.SMTP_USER, config.SMTP_PASSWORD or "")
            server.send_message(message)
    except smtplib.SMTPAuthenticationError as e:
        logger.error("SMTP refused the sign-in (check SMTP_USER and the app password)")
        raise MailError("The e-mail server refused the sign-in: check SMTP_USER and SMTP_PASSWORD.") from e
    except (smtplib.SMTPException, OSError) as e:
        logger.error(f"E-mail not sent: {type(e).__name__}")
        raise MailError("The e-mail could not be sent now. Try again in a moment.") from e
    logger.info("E-mail sent (%s)", subject)
