import hashlib
import hmac
import json
import time
from urllib.parse import parse_qs, urlencode, urlparse

from app import telegram as tg
from test_api import post


BOT_TOKEN = "telegram-test-bot-token"
TELEGRAM_USER = {
    "id": 7042,
    "first_name": "Олег",
    "last_name": "Ученик",
    "username": "oleg_test",
}


def init_data(user=None, auth_date=None):
    user = user or TELEGRAM_USER
    values = {
        "auth_date": str(auth_date or int(time.time())),
        "query_id": "AAH-test-query",
        "user": json.dumps(user, ensure_ascii=False, separators=(",", ":")),
    }
    check_string = "\n".join(f"{key}={values[key]}" for key in sorted(values))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    values["hash"] = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(values)


def mini_headers(student_id, user=None):
    signature = hmac.new(BOT_TOKEN.encode(), str(student_id).encode(), hashlib.sha256).hexdigest()[:24]
    return {
        "X-Telegram-Init-Data": init_data(user),
        "X-Telegram-Student": f"{student_id}.{signature}",
    }


def test_telegram_invite_homework_mini_app_and_reset(client, teacher, monkeypatch):
    monkeypatch.setattr(tg, "BOT_TOKEN", BOT_TOKEN)
    monkeypatch.setattr(tg, "BOT_USERNAME", "ututor_test_bot")
    monkeypatch.setattr(tg, "WEBAPP_URL", "https://ututor.example/mini-app")
    monkeypatch.setattr(tg, "WEBHOOK_SECRET", "webhook-test-secret")
    monkeypatch.setattr(tg, "avatar_url_for", lambda _telegram_user_id: None)
    sent = []

    def fake_bot_api(method, payload=None):
        sent.append((method, payload))
        return None

    monkeypatch.setattr(tg, "bot_api", fake_bot_api)

    invite_response = client.get("/api/telegram/invite", headers=teacher)
    assert invite_response.status_code == 200
    assert invite_response.json()["configured"]
    invite_url = invite_response.json()["url"]
    invite_token = parse_qs(urlparse(invite_url).query)["start"][0]

    update = {
        "update_id": 1,
        "message": {
            "chat": {"id": 9001, "type": "private"},
            "from": TELEGRAM_USER,
            "text": f"/start {invite_token}",
        },
    }
    assert client.post("/api/telegram/webhook", json=update).status_code == 403
    response = client.post("/api/telegram/webhook", json=update,
                           headers={"X-Telegram-Bot-Api-Secret-Token": "webhook-test-secret"})
    assert response.status_code == 200
    assert sent[-1][0] == "sendMessage"
    assert sent[-1][1]["text"] == "Добро пожаловать! Ваш преподаватель: Анна"
    assert "." in sent[-1][1]["reply_markup"]["inline_keyboard"][0][0]["web_app"]["url"]

    student = client.get("/api/telegram/students", headers=teacher).json()[0]
    folder = post(client, "/folders", teacher, name="Домашняя орфография", category="spelling")
    task_list = post(client, f"/folders/{folder['id']}/lists", teacher,
                     name="Мышь", raw="мыш(ь,)")
    profile = client.post("/api/homework", headers=teacher,
                          json={"name": "Олег", "kind": "student", "note": ""}).json()
    assert client.post(f"/api/homework/{profile['id']}/students", headers=teacher,
                       json={"student_id": student["id"]}).status_code == 201
    assert client.post(f"/api/homework/{profile['id']}/lists", headers=teacher,
                       json={"list_id": task_list["id"]}).status_code == 201

    headers = mini_headers(student["id"])
    assert client.get("/api/telegram/me", headers={"X-Telegram-Init-Data": "invalid"}).status_code == 401
    me = client.get("/api/telegram/me", headers=headers)
    assert me.status_code == 200
    assignment = me.json()["assignments"][0]
    assert assignment["total"] == 1 and assignment["remaining"] == 1

    details = client.get(f"/api/telegram/assignments/{assignment['id']}", headers=headers)
    assert details.status_code == 200
    detail_item = details.json()["items"][0]
    assert detail_item["display"] == "мыш___"
    assert detail_item["source"] == "мыш___"
    assert "data" not in detail_item and "solution" not in detail_item

    session = client.post(f"/api/telegram/assignments/{assignment['id']}/sessions", headers=headers).json()
    item_key = session["items"][0]["key"]
    assert session["round_total"] == 1
    wrong = client.post(f"/api/telegram/sessions/{session['id']}/answers", headers=headers,
                        json={"item_key": item_key, "choices": [""]})
    assert wrong.status_code == 200 and not wrong.json()["correct"]
    after_wrong = client.get(f"/api/telegram/sessions/{session['id']}", headers=headers).json()
    assert (after_wrong["round_answered"], after_wrong["round_correct"], after_wrong["round_mistakes"]) == (1, 0, 1)
    assert client.post(f"/api/telegram/sessions/{session['id']}/advance", headers=headers,
                       json={"item_key": item_key}).json()["status"] == "finished"

    assignment = client.get("/api/telegram/me", headers=headers).json()["assignments"][0]
    assert (assignment["correct"], assignment["mistakes"], assignment["remaining"]) == (0, 1, 0)
    retry = client.post(f"/api/telegram/assignments/{assignment['id']}/sessions", headers=headers).json()
    retry_key = retry["items"][0]["key"]
    correct = client.post(f"/api/telegram/sessions/{retry['id']}/answers", headers=headers,
                          json={"item_key": retry_key, "choices": ["ь"]})
    assert correct.status_code == 200 and correct.json()["correct"]
    assert client.post(f"/api/telegram/sessions/{retry['id']}/advance", headers=headers,
                       json={"item_key": retry_key}).json()["status"] == "finished"
    assignment = client.get("/api/telegram/me", headers=headers).json()["assignments"][0]
    assert (assignment["correct"], assignment["mistakes"], assignment["remaining"]) == (1, 0, 0)

    assert client.delete(f"/api/telegram/students/{student['id']}", headers=teacher).status_code == 204
    assert client.get("/api/telegram/me", headers=headers).status_code == 403
    reset = client.post("/api/telegram/invite/reset", headers=teacher).json()
    reset_token = parse_qs(urlparse(reset["url"]).query)["start"][0]
    update["message"]["text"] = f"/start {reset_token}"
    response = client.post("/api/telegram/webhook", json=update,
                           headers={"X-Telegram-Bot-Api-Secret-Token": "webhook-test-secret"})
    assert response.status_code == 200
    assert client.get("/api/telegram/students", headers=teacher).json()[0]["id"] == student["id"]


def test_telegram_webhook_rejects_unknown_chat(client, monkeypatch):
    monkeypatch.setattr(tg, "BOT_TOKEN", BOT_TOKEN)
    monkeypatch.setattr(tg, "WEBHOOK_SECRET", "")
    sent = []
    monkeypatch.setattr(tg, "bot_api", lambda method, payload=None: sent.append((method, payload)))
    response = client.post("/api/telegram/webhook", json={
        "message": {"chat": {"id": 4040}, "from": {"id": 4040}, "text": "/start missing"},
    })
    assert response.status_code == 200
    assert sent[-1][1]["text"] == "Для использования бота, вы должны иметь приглашение"
