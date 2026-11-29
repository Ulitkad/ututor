"""Small Telegram Bot API adapter.

The application deliberately does not depend on a polling framework.  Updates
are accepted through a webhook and the few Bot API calls used by uTutor are
made with the standard library.  This keeps the web process and the bot on the
same deployment and makes the integration work behind a single reverse proxy.
"""
import hashlib
import hmac
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from fastapi import HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m


BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
BOT_USERNAME = os.getenv("TELEGRAM_BOT_USERNAME", "")
WEBAPP_URL = os.getenv("TELEGRAM_WEBAPP_URL", "")
WEBHOOK_SECRET = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")


def bot_api(method, payload=None):
    if not BOT_TOKEN:
        return None
    body = json.dumps(payload or {}).encode()
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            data = json.loads(response.read())
            return data.get("result") if data.get("ok") else None
    except (OSError, ValueError):
        return None


def invite_url(token):
    username = BOT_USERNAME or "your_tutor_bot"
    return f"https://t.me/{username}?start={urllib.parse.quote(token)}"


def mini_app_url(student_id=None):
    base = WEBAPP_URL.rstrip("/") if WEBAPP_URL else ""
    if not base:
        # This is useful in development and is still an explicit configuration
        # error for Telegram itself (Web Apps require an HTTPS URL).
        base = "/mini-app"
    if student_id is not None:
        separator = "&" if "?" in base else "?"
        signature = hmac.new(BOT_TOKEN.encode(), str(student_id).encode(), hashlib.sha256).hexdigest()[:24]
        base += f"{separator}student={student_id}.{signature}"
    return base


def validate_webapp_init_data(init_data: str):
    """Return the Telegram user from WebApp initData or raise 401."""
    if not BOT_TOKEN or not init_data:
        raise HTTPException(401, "Откройте приложение из Telegram.")
    values = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
    received = values.pop("hash", "")
    if not received:
        raise HTTPException(401, "Недействительные данные Telegram.")
    check_string = "\n".join(f"{key}={values[key]}" for key in sorted(values))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(received, expected):
        raise HTTPException(401, "Недействительные данные Telegram.")
    try:
        if int(values.get("auth_date", "0")) < int(datetime.now(timezone.utc).timestamp()) - 86400:
            raise HTTPException(401, "Сессия Telegram устарела. Откройте приложение заново.")
    except ValueError:
        raise HTTPException(401, "Недействительные данные Telegram.")
    try:
        user = json.loads(values["user"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(401, "В данных Telegram нет пользователя.")
    if not user.get("id"):
        raise HTTPException(401, "В данных Telegram нет пользователя.")
    return user


def mini_student(request: Request, db: Session):
    user = validate_webapp_init_data(request.headers.get("X-Telegram-Init-Data", ""))
    telegram_id = str(user["id"])
    requested = request.headers.get("X-Telegram-Student") or request.query_params.get("student")
    requested_id = None
    if requested:
        try:
            raw_id, signature = requested.split(".", 1)
            expected = hmac.new(BOT_TOKEN.encode(), raw_id.encode(), hashlib.sha256).hexdigest()[:24]
            if not hmac.compare_digest(signature, expected):
                raise ValueError()
            requested_id = int(raw_id)
        except (ValueError, TypeError):
            raise HTTPException(401, "Недействительный ученик.")
    query = select(m.TelegramStudent).where(m.TelegramStudent.telegram_user_id == telegram_id)
    if requested_id:
        try:
            query = query.where(m.TelegramStudent.id == requested_id)
        except ValueError:
            raise HTTPException(401, "Недействительный ученик.")
    elif len(db.scalars(query).all()) > 1:
        raise HTTPException(401, "Не удалось определить преподавателя. Откройте приложение по кнопке из бота.")
    student = db.scalar(query)
    if not student:
        raise HTTPException(403, "Сначала перейдите в бота по приглашению преподавателя.")
    if student.blocked:
        raise HTTPException(403, "Доступ к боту отозван преподавателем.")
    # Keep names/usernames fresh without trusting them for authentication.
    student.first_name = user.get("first_name", "")[:120]
    student.last_name = user.get("last_name", "")[:120]
    student.username = user.get("username")
    student.last_seen_at = datetime.now(timezone.utc)
    db.commit()
    return student


def avatar_url_for(telegram_user_id):
    photos = bot_api("getUserProfilePhotos", {"user_id": int(telegram_user_id), "limit": 1})
    if not photos or not photos.get("photos"):
        return None
    photo = photos["photos"][0][-1]
    file_info = bot_api("getFile", {"file_id": photo.get("file_id")})
    if not file_info or not file_info.get("file_path"):
        return None
    # Keep the bot token out of browser-visible HTML and network requests.
    signature = hmac.new(BOT_TOKEN.encode(), str(telegram_user_id).encode(), hashlib.sha256).hexdigest()[:24]
    return f"/api/telegram/students/avatar/{telegram_user_id}?sig={signature}"


def avatar_response(telegram_user_id, signature):
    expected = hmac.new(BOT_TOKEN.encode(), str(telegram_user_id).encode(), hashlib.sha256).hexdigest()[:24]
    if not signature or not hmac.compare_digest(signature, expected):
        raise HTTPException(404, "Аватар не найден.")
    photos = bot_api("getUserProfilePhotos", {"user_id": int(telegram_user_id), "limit": 1})
    if not photos or not photos.get("photos") or not BOT_TOKEN:
        raise HTTPException(404, "Аватар не найден.")
    file_info = bot_api("getFile", {"file_id": photos["photos"][0][-1].get("file_id")})
    if not file_info or not file_info.get("file_path"):
        raise HTTPException(404, "Аватар не найден.")
    request = urllib.request.Request(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_info['file_path']}")
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            content = response.read(3 * 1024 * 1024 + 1)
            if len(content) > 3 * 1024 * 1024:
                raise HTTPException(413, "Аватар слишком большой.")
            return Response(content, media_type=response.headers.get("Content-Type", "image/jpeg"),
                            headers={"Cache-Control": "public, max-age=3600"})
    except HTTPException:
        raise
    except (OSError, ValueError):
        raise HTTPException(404, "Аватар временно недоступен.")


def student_from_update(update, db: Session, invite_token):
    message = update.get("message") or update.get("edited_message")
    if not message or not message.get("from") or not message.get("chat"):
        return None
    tg_user = message["from"]
    owner = db.scalar(select(m.User).join(m.TelegramInvite, m.TelegramInvite.owner_id == m.User.id).where(m.TelegramInvite.token == invite_token))
    if not owner:
        return None
    student = db.scalar(select(m.TelegramStudent).where(
        m.TelegramStudent.owner_id == owner.id,
        m.TelegramStudent.telegram_user_id == str(tg_user["id"]),
    ))
    if not student:
        student = m.TelegramStudent(owner_id=owner.id, telegram_user_id=str(tg_user["id"]), chat_id=str(message["chat"]["id"]))
        db.add(student)
    elif student.blocked:
        if student.blocked_invite_token == invite_token:
            db.rollback()
            return None, owner
        # A new invitation (normally after a reset) explicitly re-allows a
        # previously kicked Telegram account.
        student.blocked = False
        student.blocked_invite_token = None
    student.chat_id = str(message["chat"]["id"])
    student.first_name = tg_user.get("first_name", "")[:120]
    student.last_name = tg_user.get("last_name", "")[:120]
    student.username = tg_user.get("username")
    student.last_seen_at = datetime.now(timezone.utc)
    db.flush()
    # Telegram does not include the avatar in an ordinary message update.
    # Fetch it best-effort; a missing photo is a normal and supported state.
    student.avatar_url = avatar_url_for(student.telegram_user_id)
    db.commit()
    return student, owner


def handle_update(update, db: Session):
    message = update.get("message") or update.get("edited_message")
    if not message:
        return
    text = (message.get("text") or "").strip()
    token = ""
    if text.startswith("/start"):
        token = text[6:].strip().split()[0] if text[6:].strip() else ""
    elif text:
        # An unknown chat must never become a student just by messaging the bot.
        existing = db.scalar(select(m.TelegramStudent).where(m.TelegramStudent.telegram_user_id == str(message.get("from", {}).get("id", ""))))
        if not existing:
            bot_api("sendMessage", {"chat_id": message["chat"]["id"], "text": "Для использования бота, вы должны иметь приглашение"})
        return
    if not token:
        bot_api("sendMessage", {"chat_id": message["chat"]["id"], "text": "Для использования бота, вы должны иметь приглашение"})
        return
    created = student_from_update(update, db, token)
    if created is None:
        bot_api("sendMessage", {"chat_id": message["chat"]["id"], "text": "Для использования бота, вы должны иметь приглашение"})
        return
    student, owner = created
    if student is None:
        bot_api("sendMessage", {"chat_id": message["chat"]["id"], "text": "Доступ к боту отозван преподавателем."})
        return
    bot_api("sendMessage", {
        "chat_id": message["chat"]["id"],
        "text": f"Добро пожаловать! Ваш преподаватель: {owner.name}",
        "reply_markup": {"inline_keyboard": [[{"text": "Запустить", "web_app": {"url": mini_app_url(student.id)}}]]},
    })
