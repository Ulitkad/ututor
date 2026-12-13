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
    assert session["round_total"] == 1 and not session["items"][0]["retry"]
    wrong = client.post(f"/api/telegram/sessions/{session['id']}/answers", headers=headers,
                        json={"item_key": item_key, "choices": [""]})
    assert wrong.status_code == 200 and not wrong.json()["correct"]
    assert len(wrong.json()["session"]["items"]) == 2
    after_wrong = client.get(f"/api/telegram/sessions/{session['id']}", headers=headers).json()
    assert (after_wrong["round_total"], after_wrong["round_answered"], after_wrong["round_correct"], after_wrong["round_mistakes"]) == (1, 1, 0, 1)

    advanced = client.post(f"/api/telegram/sessions/{session['id']}/advance", headers=headers,
                           json={"item_key": item_key}).json()
    assert advanced["status"] == "active" and advanced["index"] == 1
    retry_key = advanced["items"][1]["key"]
    assert retry_key != item_key and advanced["items"][1]["retry"] is True

    # While mid-session before fixing the mistake, progress reflects the active mistake.
    assignment = client.get("/api/telegram/me", headers=headers).json()["assignments"][0]
    assert (assignment["correct"], assignment["mistakes"], assignment["remaining"]) == (0, 1, 0)
    list_progress = client.get(f"/api/homework/{profile['id']}/lists/{task_list['id']}/progress", headers=teacher).json()
    assert list_progress["students"][0]["items"][0]["status"] == "mistake"
    assert list_progress["students"][0]["items"][0]["wrong_attempts"] == 1
    assert list_progress["students"][0]["items"][0]["first_wrong_choices"] == [""]

    # Resuming returns the same active session; missing again keeps cycling until answered right.
    resumed = client.post(f"/api/telegram/assignments/{assignment['id']}/sessions", headers=headers).json()
    assert resumed["id"] == session["id"] and resumed["index"] == 1
    wrong_again = client.post(f"/api/telegram/sessions/{session['id']}/answers", headers=headers,
                              json={"item_key": retry_key, "choices": [""]})
    assert wrong_again.status_code == 200 and not wrong_again.json()["correct"]
    advanced_again = client.post(f"/api/telegram/sessions/{session['id']}/advance", headers=headers,
                                 json={"item_key": retry_key}).json()
    assert advanced_again["status"] == "active" and advanced_again["index"] == 2
    final_key = advanced_again["items"][2]["key"]

    correct = client.post(f"/api/telegram/sessions/{session['id']}/answers", headers=headers,
                          json={"item_key": final_key, "choices": ["ь"]})
    assert correct.status_code == 200 and correct.json()["correct"]
    assert (correct.json()["session"]["round_total"], correct.json()["session"]["round_correct"], correct.json()["session"]["round_mistakes"]) == (1, 1, 0)
    assert client.post(f"/api/telegram/sessions/{session['id']}/advance", headers=headers,
                       json={"item_key": final_key}).json()["status"] == "finished"
    assignment = client.get("/api/telegram/me", headers=headers).json()["assignments"][0]
    assert (assignment["correct"], assignment["mistakes"], assignment["remaining"]) == (1, 0, 0)

    # Teacher still sees that this mastered word had 2 wrong attempts ("fixed").
    list_progress = client.get(f"/api/homework/{profile['id']}/lists/{task_list['id']}/progress", headers=teacher).json()
    student_row = list_progress["students"][0]
    assert (student_row["correct"], student_row["clean"], student_row["fixed"], student_row["mistakes"]) == (1, 0, 1, 0)
    assert student_row["items"][0]["status"] == "fixed"
    assert (student_row["items"][0]["attempts"], student_row["items"][0]["wrong_attempts"]) == (3, 2)
    assert student_row["items"][0]["first_wrong_choices"] == [""]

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


def test_teacher_student_progress_across_lists_and_groups(client, admin, teacher, monkeypatch):
    monkeypatch.setattr(tg, "BOT_TOKEN", BOT_TOKEN)
    monkeypatch.setattr(tg, "BOT_USERNAME", "ututor_test_bot")
    monkeypatch.setattr(tg, "WEBHOOK_SECRET", "")
    monkeypatch.setattr(tg, "avatar_url_for", lambda _telegram_user_id: None)
    monkeypatch.setattr(tg, "bot_api", lambda *_args, **_kwargs: None)

    invite_token = parse_qs(urlparse(client.get("/api/telegram/invite", headers=teacher).json()["url"]).query)["start"][0]
    client.post("/api/telegram/webhook", json={
        "message": {"chat": {"id": 9100}, "from": TELEGRAM_USER, "text": f"/start {invite_token}"},
    })
    student = client.get("/api/telegram/students", headers=teacher).json()[0]
    assert student["homework"]["lists_total"] == 0

    spell_folder = post(client, "/folders", teacher, name="Орфография", category="spelling")
    stress_folder = post(client, "/folders", teacher, name="Орфоэпия", category="stress")
    spell_list = post(client, f"/folders/{spell_folder['id']}/lists", teacher,
                      name="Непроизносимые", raw="опас(,т)ный\nчес(т,)ный\nмес(т,)ный")
    stress_list = post(client, f"/folders/{stress_folder['id']}/lists", teacher,
                       name="Ударения", raw="каталОг")

    group_a = client.post("/api/homework", headers=teacher, json={"name": "11А", "kind": "group", "note": ""}).json()
    group_b = client.post("/api/homework", headers=teacher, json={"name": "Индивидуально", "kind": "student", "note": ""}).json()
    for gid in (group_a["id"], group_b["id"]):
        assert client.post(f"/api/homework/{gid}/students", headers=teacher, json={"student_id": student["id"]}).status_code == 201
        assert client.post(f"/api/homework/{gid}/lists", headers=teacher, json={"list_id": spell_list["id"]}).status_code == 201
    assert client.post(f"/api/homework/{group_a['id']}/lists", headers=teacher, json={"list_id": stress_list["id"]}).status_code == 201

    headers = mini_headers(student["id"])
    assignments = {a["list_id"]: a for a in client.get("/api/telegram/me", headers=headers).json()["assignments"]}

    # Complete stress_list cleanly on first try -> completed list.
    stress_session = client.post(f"/api/telegram/assignments/{assignments[stress_list['id']]['id']}/sessions", headers=headers).json()
    stress_key = stress_session["items"][0]["key"]
    assert client.post(f"/api/telegram/sessions/{stress_session['id']}/answers", headers=headers,
                       json={"item_key": stress_key, "choices": [5]}).json()["correct"]
    assert client.post(f"/api/telegram/sessions/{stress_session['id']}/advance", headers=headers,
                       json={"item_key": stress_key}).json()["status"] == "finished"

    # In spell_list (3 words): answer 1st word cleanly, 2nd word wrong (leaves active mistake + 1 unseen).
    spell_session = client.post(f"/api/telegram/assignments/{assignments[spell_list['id']]['id']}/sessions", headers=headers).json()
    first_item, second_item = spell_session["items"][0], spell_session["items"][1]
    first_correct = "" if "опас" in first_item["parts"][0]["text"] else "т"
    second_wrong = "т" if "опас" in second_item["parts"][0]["text"] else ""
    assert client.post(f"/api/telegram/sessions/{spell_session['id']}/answers", headers=headers,
                       json={"item_key": first_item["key"], "choices": [first_correct]}).json()["correct"]
    client.post(f"/api/telegram/sessions/{spell_session['id']}/advance", headers=headers, json={"item_key": first_item["key"]})
    assert not client.post(f"/api/telegram/sessions/{spell_session['id']}/answers", headers=headers,
                           json={"item_key": second_item["key"], "choices": [second_wrong]}).json()["correct"]

    # Overview on /api/telegram/students deduplicates spell_list across group_a and group_b.
    overview = client.get("/api/telegram/students", headers=teacher).json()[0]
    assert overview["homework"] == {
        "lists_total": 2,
        "lists_completed": 1,
        "total": 4,
        "correct": 2,
        "clean": 2,
        "fixed": 0,
        "mistakes": 1,
        "with_mistakes": 1,
        "remaining": 1,
    }

    report = client.get(f"/api/telegram/students/{student['id']}/progress", headers=teacher)
    assert report.status_code == 200
    body = report.json()
    assert body["summary"] == overview["homework"]
    assert len(body["lists"]) == 2
    by_list_id = {lst["list_id"]: lst for lst in body["lists"]}
    assert len(by_list_id[spell_list["id"]]["groups"]) == 2
    statuses = sorted(item["status"] for item in by_list_id[spell_list["id"]]["items"])
    assert statuses == ["correct", "mistake", "new"]
    assert by_list_id[stress_list["id"]]["completed"] is True
    assert by_list_id[stress_list["id"]]["items"][0]["status"] == "correct"

    # Another user cannot inspect this teacher's student.
    assert client.get(f"/api/telegram/students/{student['id']}/progress", headers=admin).status_code == 404
