import base64
import os
import random
import re
import secrets
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response, UploadFile
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from . import auth, models as m, schemas as s
from .database import Base, SessionLocal, engine, get_db
from .parser import CATEGORIES, ParseError, parse_lines, solution, task_layout
from .migrations import migrate
from . import telegram as tg


@asynccontextmanager
async def lifespan(app):
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        migrate(engine, db)
        if not db.scalar(select(m.User.id).limit(1)):
            password = base64.b64encode(secrets.token_bytes(24)).decode("ascii")
            credentials = Path(os.getenv("ADMIN_CREDENTIALS_PATH", ".admin_credentials"))
            credentials.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(credentials, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as file:
                file.write(f"Логин: admin\nПароль: {password}\n")
            credentials.chmod(0o600)
            db.add(m.User(username="admin", name="Администратор", password_hash=auth.passwords.hash(password), role="admin"))
            db.commit()
    yield


app = FastAPI(title="uTutor API", version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def headers(request: Request, call_next):
    # Cookie-based refresh/logout are same-origin only; access uses Bearer.
    if request.method == "POST" and request.url.path in ("/api/auth/refresh", "/api/auth/logout"):
        if request.headers.get("sec-fetch-site") == "cross-site":
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "Недопустимый источник запроса."}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/auth/login")
def login(data: s.LoginInput, request: Request, response: Response, db: Session = Depends(get_db)):
    auth.rate_limit(request)
    user = db.scalar(select(m.User).where(m.User.username == data.username))
    # Verify a dummy hash as well so nonexistent usernames do not return instantly.
    valid = auth.passwords.verify(data.password, user.password_hash if user else DUMMY_HASH)
    if not user or not valid:
        raise HTTPException(401, "Неверный логин или пароль.")
    return auth.issue_tokens(user, db, response)


DUMMY_HASH = auth.passwords.hash(secrets.token_urlsafe(24))


@app.post("/api/auth/refresh")
def refresh(response: Response, refresh_token: str | None = Cookie(default=None), db: Session = Depends(get_db)):
    user = auth.refresh_user(refresh_token, db)
    return auth.issue_tokens(user, db, response)


@app.post("/api/auth/logout", status_code=204)
def logout(response: Response, refresh_token: str | None = Cookie(default=None), db: Session = Depends(get_db)):
    if refresh_token:
        try:
            auth.refresh_user(refresh_token, db)
            db.commit()
        except HTTPException:
            db.rollback()
    response.delete_cookie("refresh_token", path="/api/auth", secure=auth.SECURE_COOKIES, httponly=True, samesite="strict")


@app.get("/api/auth/me")
def me(user=Depends(auth.current_user)):
    return auth.public_user(user)


@app.get("/api/teachers")
def teachers(db: Session = Depends(get_db), user=Depends(auth.admin)):
    return [auth.public_user(u) for u in db.scalars(select(m.User).order_by(m.User.id))]


@app.post("/api/teachers", status_code=201)
def create_teacher(data: s.UserInput, db: Session = Depends(get_db), user=Depends(auth.admin)):
    if db.scalar(select(m.User.id).where(m.User.username == data.username)):
        raise HTTPException(409, "Этот логин уже занят.")
    password = data.password or secrets.token_urlsafe(18)
    teacher = m.User(username=data.username, name=data.name.strip(), password_hash=auth.passwords.hash(password))
    db.add(teacher)
    db.commit()
    return {**auth.public_user(teacher), "password": password}


def teacher_target(teacher_id, db):
    teacher = db.get(m.User, teacher_id)
    if not teacher:
        raise HTTPException(404, "Преподаватель не найден.")
    if teacher.role == "admin":
        raise HTTPException(403, "Нельзя удалить или сбросить пароль системного администратора.")
    return teacher


@app.post("/api/teachers/{teacher_id}/reset-password")
def reset_password(teacher_id: int, db: Session = Depends(get_db), user=Depends(auth.admin)):
    teacher = teacher_target(teacher_id, db)
    password = secrets.token_urlsafe(18)
    teacher.password_hash = auth.passwords.hash(password)
    teacher.token_version += 1
    db.execute(delete(m.RefreshSession).where(m.RefreshSession.user_id == teacher_id))
    db.commit()
    return {"password": password, "username": teacher.username}


@app.delete("/api/teachers/{teacher_id}", status_code=204)
def delete_teacher(teacher_id: int, db: Session = Depends(get_db), user=Depends(auth.admin)):
    db.delete(teacher_target(teacher_id, db))
    db.commit()


def owned(model, object_id, user, db):
    obj = db.get(model, object_id)
    if not obj or obj.owner_id != user.id:
        raise HTTPException(404, "Объект не найден.")
    return obj


def owned_list(list_id, user, db):
    task_list = db.get(m.TaskList, list_id)
    if not task_list:
        raise HTTPException(404, "Список не найден.")
    folder = owned(m.Folder, task_list.folder_id, user, db)
    return task_list, folder


def parse(raw, category):
    try:
        return parse_lines(raw, category)
    except ParseError as exc:
        raise HTTPException(422, str(exc))


def item_json(item):
    return {"id": item.id, "source": item.source, "data": item.data, "needs_review": item.needs_review,
            "solution": solution(item.data), "layout": task_layout(item.source, item.data)}


@app.get("/api/library")
def library(db: Session = Depends(get_db), user=Depends(auth.current_user)):
    folders = list(db.scalars(select(m.Folder).where(m.Folder.owner_id == user.id).order_by(m.Folder.name)))
    lists = list(db.scalars(select(m.TaskList).join(m.Folder).where(m.Folder.owner_id == user.id).order_by(m.TaskList.updated_at.desc())))
    counts = defaultdict(lambda: {"count": 0, "review": 0})
    for item in db.scalars(select(m.Item).join(m.TaskList).join(m.Folder).where(m.Folder.owner_id == user.id)):
        counts[item.list_id]["count"] += 1
        counts[item.list_id]["review"] += int(item.needs_review)
    return {"folders": [{"id": f.id, "name": f.name, "category": f.category, "parent_id": f.parent_id} for f in folders],
            "lists": [{"id": t.id, "folder_id": t.folder_id, "name": t.name, "updated_at": t.updated_at, **counts[t.id]} for t in lists]}


@app.post("/api/folders", status_code=201)
def create_folder(data: s.FolderInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    if data.parent_id is not None:
        parent = owned(m.Folder, data.parent_id, user, db)
        if parent.category != data.category:
            raise HTTPException(422, "Нельзя создать папку внутри папки другой категории.")
    folder = m.Folder(owner_id=user.id, **data.model_dump())
    db.add(folder)
    db.commit()
    return {"id": folder.id}


@app.put("/api/folders/{folder_id}")
def rename_folder(folder_id: int, data: s.NameInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    folder = owned(m.Folder, folder_id, user, db)
    folder.name = data.name
    db.commit()
    return {"id": folder.id}


@app.patch("/api/folders/{folder_id}/move")
def move_folder(folder_id: int, data: s.FolderMoveInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    folder = owned(m.Folder, folder_id, user, db)
    if data.parent_id is not None:
        target = owned(m.Folder, data.parent_id, user, db)
        if target.category != folder.category:
            raise HTTPException(422, "Нельзя переместить папку в другую категорию.")
        curr = target
        while curr is not None:
            if curr.id == folder.id:
                raise HTTPException(422, "Нельзя переместить папку внутрь самой себя или её подпапки.")
            curr = db.get(m.Folder, curr.parent_id) if curr.parent_id is not None else None
    folder.parent_id = data.parent_id
    db.commit()
    return {"id": folder.id, "parent_id": folder.parent_id}


@app.delete("/api/folders/{folder_id}", status_code=204)
def delete_folder(folder_id: int, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    db.delete(owned(m.Folder, folder_id, user, db))
    db.commit()


@app.post("/api/parse")
def preview(data: s.ParseInput, user=Depends(auth.current_user)):
    return parse(data.raw, data.category)


@app.post("/api/import")
async def import_file(category: str, file: UploadFile, user=Depends(auth.current_user)):
    if not file.filename or not file.filename.lower().endswith(".txt"):
        raise HTTPException(422, "Выберите текстовый файл .txt.")
    content = await file.read(1024 * 1024 + 1)
    if len(content) > 1024 * 1024:
        raise HTTPException(413, "Максимальный размер файла — 1 МБ.")
    try:
        raw = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "Файл должен быть в кодировке UTF-8.")
    return {"raw": raw, "items": parse(raw, category)}


def replace_items(task_list, entries, db):
    # Preserve stable item IDs and progress for unchanged entries; edits to an
    # answer create a new item and intentionally reset that item's progress.
    existing = defaultdict(list)
    for item in db.scalars(select(m.Item).where(m.Item.list_id == task_list.id).order_by(m.Item.position)):
        existing[item.source].append(item)
    for pos, entry in enumerate(entries):
        candidates = existing[entry["source"]]
        item = candidates.pop(0) if candidates else m.Item(list_id=task_list.id)
        item.position = pos
        item.source = entry["source"]
        item.data = entry["data"]
        item.needs_review = entry["needs_review"]
        db.add(item)
    for candidates in existing.values():
        for item in candidates:
            db.delete(item)


@app.post("/api/folders/{folder_id}/lists", status_code=201)
def create_list(folder_id: int, data: s.ListInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    folder = owned(m.Folder, folder_id, user, db)
    entries = parse(data.raw, folder.category)
    task_list = m.TaskList(folder_id=folder_id, name=data.name)
    db.add(task_list)
    db.flush()
    replace_items(task_list, entries, db)
    db.commit()
    return {"id": task_list.id}


@app.get("/api/lists/{list_id}")
def get_list(list_id: int, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    task_list, folder = owned_list(list_id, user, db)
    items = [item for item in db.scalars(select(m.Item).where(m.Item.list_id == list_id).order_by(m.Item.position))
             if not item.needs_review]
    return {"id": task_list.id, "name": task_list.name, "category": folder.category, "folder_id": folder.id,
            "raw": "\n".join(i.source for i in items), "items": [item_json(i) for i in items]}


@app.put("/api/lists/{list_id}")
def update_list(list_id: int, data: s.ListInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    task_list, folder = owned_list(list_id, user, db)
    entries = parse(data.raw, folder.category)
    task_list.name = data.name
    task_list.updated_at = m.now()
    replace_items(task_list, entries, db)
    db.commit()
    return {"id": task_list.id}


@app.patch("/api/lists/{list_id}/move")
def move_list(list_id: int, data: s.ListMoveInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    task_list, src_folder = owned_list(list_id, user, db)
    target_folder = owned(m.Folder, data.folder_id, user, db)
    if target_folder.category != src_folder.category:
        raise HTTPException(422, "Нельзя переместить список в папку другой категории.")
    task_list.folder_id = target_folder.id
    db.commit()
    return {"id": task_list.id, "folder_id": task_list.folder_id}


@app.delete("/api/lists/{list_id}", status_code=204)
def delete_list(list_id: int, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    task_list, _ = owned_list(list_id, user, db)
    db.delete(task_list)
    db.commit()


def profile_lists(profile, db):
    result = []
    progress = {p.item_id: p.correct for p in db.scalars(select(m.Progress).where(m.Progress.profile_id == profile.id))}
    for task_list, folder in db.execute(select(m.TaskList, m.Folder).join(m.Folder).join(m.Attachment, m.Attachment.list_id == m.TaskList.id).where(m.Attachment.profile_id == profile.id)):
        items = list(db.scalars(select(m.Item).where(m.Item.list_id == task_list.id)))
        result.append({"id": task_list.id, "name": task_list.name, "category": folder.category, "folder": folder.name,
                       "total": len(items), "correct": sum(progress.get(i.id) is True for i in items),
                       "mistakes": sum(progress.get(i.id) is False for i in items), "review": sum(i.needs_review for i in items)})
    return result


def profile_json(profile, db):
    active = list(db.scalars(select(m.TrainingSession).where(m.TrainingSession.profile_id == profile.id, m.TrainingSession.status == "active").order_by(m.TrainingSession.created_at)))
    return {"id": profile.id, "name": profile.name, "kind": profile.kind, "note": profile.note,
            "created_at": profile.created_at, "lists": profile_lists(profile, db),
            "active_sessions": [{"id": session.id, "name": session.context.get("name", "Тренировка"),
                                 "category": session.context.get("category"), "total": len(session.items),
                                 "list_ids": session.context.get("list_ids", [session.list_id]),
                                 "answered": sum(not k.startswith("partial:") for k in session.answers)} for session in active]}


@app.get("/api/profiles")
def profiles(db: Session = Depends(get_db), user=Depends(auth.current_user)):
    return [profile_json(p, db) for p in db.scalars(select(m.Profile).where(m.Profile.owner_id == user.id).order_by(m.Profile.created_at.desc()))]


@app.post("/api/profiles", status_code=201)
def create_profile(data: s.ProfileInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    profile = m.Profile(owner_id=user.id, **data.model_dump())
    db.add(profile)
    db.commit()
    return {"id": profile.id}


@app.get("/api/profiles/{profile_id}")
def get_profile(profile_id: int, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    return profile_json(owned(m.Profile, profile_id, user, db), db)


@app.put("/api/profiles/{profile_id}")
def update_profile(profile_id: int, data: s.ProfileInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    profile = owned(m.Profile, profile_id, user, db)
    for key, value in data.model_dump().items():
        setattr(profile, key, value)
    db.commit()
    return {"id": profile.id}


@app.delete("/api/profiles/{profile_id}", status_code=204)
def delete_profile(profile_id: int, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    db.delete(owned(m.Profile, profile_id, user, db))
    db.commit()


@app.post("/api/profiles/{profile_id}/lists", status_code=201)
def attach(profile_id: int, data: s.AttachInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    owned(m.Profile, profile_id, user, db)
    owned_list(data.list_id, user, db)
    if db.scalar(select(m.Attachment.id).where(m.Attachment.profile_id == profile_id, m.Attachment.list_id == data.list_id)):
        raise HTTPException(409, "Список уже прикреплён.")
    db.add(m.Attachment(profile_id=profile_id, list_id=data.list_id))
    db.commit()
    return {"ok": True}


def attached(profile_id, list_id, user, db):
    owned(m.Profile, profile_id, user, db)
    task_list, folder = owned_list(list_id, user, db)
    if not db.scalar(select(m.Attachment.id).where(m.Attachment.profile_id == profile_id, m.Attachment.list_id == list_id)):
        raise HTTPException(404, "Список не прикреплён к профилю.")
    return task_list, folder


@app.delete("/api/profiles/{profile_id}/lists/{list_id}", status_code=204)
def detach(profile_id: int, list_id: int, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    attached(profile_id, list_id, user, db)
    db.execute(delete(m.Attachment).where(m.Attachment.profile_id == profile_id, m.Attachment.list_id == list_id))
    db.commit()


@app.delete("/api/profiles/{profile_id}/lists/{list_id}/progress", status_code=204)
def reset_progress(profile_id: int, list_id: int, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    attached(profile_id, list_id, user, db)
    db.execute(delete(m.Progress).where(m.Progress.profile_id == profile_id, m.Progress.item_id.in_(select(m.Item.id).where(m.Item.list_id == list_id))))
    db.commit()


@app.get("/api/profiles/{profile_id}/lists/{list_id}/items")
def selection_items(profile_id: int, list_id: int, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    attached(profile_id, list_id, user, db)
    progress = {p.item_id: p.correct for p in db.scalars(select(m.Progress).where(m.Progress.profile_id == profile_id))}
    items = [{**item_json(i), "status": "new" if i.id not in progress else "correct" if progress[i.id] else "mistake"}
             for i in db.scalars(select(m.Item).where(m.Item.list_id == list_id).order_by(m.Item.position))]
    return sorted(items, key=lambda i: {"correct": 0, "mistake": 1, "new": 2}[i["status"]])


def public_training_item(item, category):
    data = item.data
    if category == "stress":
        return {"id": item.id, "word": data["word"], "explanation": data.get("explanation", ""),
                "layout": task_layout(item.source, data)}
    if category == "lexical":
        return {"id": item.id, "tokens": data["tokens"], "explanation": data.get("explanation", ""),
                "layout": task_layout(item.source, data)}
    parts = []
    for part in data["parts"]:
        if "text" in part:
            parts.append(part)
        else:
            options = part["options"][:]
            random.SystemRandom().shuffle(options)
            parts.append({"hint": part["hint"], "options": options})
    return {"id": item.id, "parts": parts, "explanation": data.get("explanation", ""),
            "layout": task_layout(item.source, data)}


@app.post("/api/profiles/{profile_id}/sessions", status_code=201)
def start_session(profile_id: int, data: s.SessionInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    owned(m.Profile, profile_id, user, db)
    list_ids = list(dict.fromkeys(data.list_ids or ([data.list_id] if data.list_id else [])))
    if not list_ids:
        raise HTTPException(422, "Выберите хотя бы один список.")
    sources = [attached(profile_id, list_id, user, db) for list_id in list_ids]
    if db.scalar(select(m.TrainingListLock.session_id).where(m.TrainingListLock.profile_id == profile_id, m.TrainingListLock.list_id.in_(list_ids))):
        raise HTTPException(409, "Для выбранного списка уже есть незавершённая тренировка. Продолжите её или завершите полностью. Другие списки доступны.")
    task_list, folder = sources[0]
    if any(f.category != folder.category for _, f in sources):
        raise HTTPException(422, "Объединять можно только списки одного типа заданий.")
    ids = set(data.item_ids)
    items = list(db.scalars(select(m.Item).where(m.Item.list_id.in_(list_ids), m.Item.id.in_(ids))))
    if len(items) != len(ids):
        raise HTTPException(422, "Некоторые задания не принадлежат выбранным спискам.")
    if any(i.needs_review for i in items):
        raise HTTPException(422, "Сначала проверьте ударения в редакторе списка.")
    random.SystemRandom().shuffle(items)
    session = m.TrainingSession(id=secrets.token_urlsafe(24), profile_id=profile_id, list_id=task_list.id,
                                items=[{"id": i.id, "list_id": i.list_id, "data": i.data, "source": i.source} for i in items], answers={},
                                context={"category": folder.category, "name": " + ".join(t.name for t, _ in sources),
                                         "list_ids": list_ids, "public_items": [public_training_item(i, folder.category) for i in items]})
    db.add(session)
    try:
        db.flush()
        db.add_all(m.TrainingListLock(profile_id=profile_id, list_id=list_id, session_id=session.id) for list_id in list_ids)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Для одного из выбранных списков уже есть незавершённая тренировка.")
    return session_json(session)


def session_json(session):
    current = session.items[session.cursor] if session.cursor < len(session.items) else None
    choices = session.answers.get(f"partial:{current['id']}", []) if current else []
    feedback = session.answers.get(str(current["id"])) if current else None
    if choices and not feedback:
        if "tokens" in current["data"]:
            correct = [current["data"]["target"]]
        else:
            correct = [p["correct"] for p in current["data"]["parts"] if "options" in p]
        checks = [a == b for a, b in zip(choices, correct)]
        feedback = {"complete": False, "correct": all(checks), "results": checks, "correct_answers": correct[:len(choices)]}
    snapshots = {item["id"]: item for item in session.items}
    public_items = [{**item, "layout": task_layout(snapshots[item["id"]]["source"], snapshots[item["id"]]["data"])}
                    for item in session.context.get("public_items", [])]
    return {"id": session.id, "profile_id": session.profile_id, "status": session.status,
            "category": session.context.get("category"), "name": session.context.get("name"),
            "list_ids": session.context.get("list_ids", [session.list_id]),
            "items": public_items, "index": session.cursor,
            "choices": choices, "feedback": feedback,
            "answered": sum(not k.startswith("partial:") for k in session.answers)}


def owned_session(session_id, user, db):
    session = db.get(m.TrainingSession, session_id)
    if not session:
        raise HTTPException(404, "Тренировка не найдена.")
    owned(m.Profile, session.profile_id, user, db)
    return session


@app.get("/api/sessions/{session_id}")
def resume_session(session_id: str, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    return session_json(owned_session(session_id, user, db))


@app.post("/api/sessions/{session_id}/advance")
def advance_session(session_id: str, data: s.AdvanceInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    session = owned_session(session_id, user, db)
    if session.status != "active":
        raise HTTPException(409, "Тренировка уже завершена.")
    if session.items[session.cursor]["id"] == data.item_id:
        if str(data.item_id) not in session.answers:
            raise HTTPException(409, "Сначала ответьте на текущее задание.")
        if session.cursor + 1 < len(session.items):
            session.cursor += 1
        try:
            db.commit()
        except StaleDataError:
            db.rollback()
            raise HTTPException(409, "Тренировка изменена в другом окне. Обновите страницу.")
    return session_json(session)


@app.post("/api/sessions/{session_id}/answers")
def answer(session_id: str, data: s.AnswerInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    session = owned_session(session_id, user, db)
    if session.status != "active":
        raise HTTPException(409, "Тренировка уже завершена.")
    if str(data.item_id) in session.answers:
        return session.answers[str(data.item_id)]
    snapshot = next((i for i in session.items if i["id"] == data.item_id), None)
    if not snapshot:
        raise HTTPException(422, "Задание не входит в тренировку.")
    payload = snapshot["data"]
    if "word" in payload:
        correct_answers = [payload["stress"]]
    elif "tokens" in payload:
        correct_answers = [payload["target"]]
    else:
        correct_answers = [p["correct"] for p in payload["parts"] if "options" in p]
    if len(data.choices) > len(correct_answers):
        raise HTTPException(422, "Слишком много ответов.")
    if "word" in payload:
        choice = data.choices[0]
        if not isinstance(choice, int) or isinstance(choice, bool) or choice < 0 or choice >= len(payload["word"]) or payload["word"][choice] not in "аеёиоуыэюя":
            raise HTTPException(422, "Выберите гласную.")
    elif "tokens" in payload:
        choice = data.choices[0]
        word_count = sum(1 for t in payload["tokens"] if "word" in t)
        if not isinstance(choice, int) or isinstance(choice, bool) or choice < 0 or choice >= word_count:
            raise HTTPException(422, "Выберите слово.")
    else:
        gaps = [p for p in payload["parts"] if "options" in p]
        if any(c not in gaps[i]["options"] for i, c in enumerate(data.choices)):
            raise HTTPException(422, "Неизвестный вариант ответа.")
    # Partial answers reveal only already answered gaps. Persist only complete
    # items, and keep their first accepted result immutable in this round.
    key = f"partial:{data.item_id}"
    previous = session.answers.get(key, [])
    if data.choices[:len(previous)] != previous:
        raise HTTPException(409, "Нельзя изменить уже данный ответ.")
    results = [choice == correct for choice, correct in zip(data.choices, correct_answers)]
    complete = len(data.choices) == len(correct_answers)
    result = {"correct": all(results), "results": results, "correct_answers": correct_answers[:len(data.choices)], "complete": complete}
    answers = dict(session.answers)
    answers[key] = data.choices
    if complete:
        result["solution"] = solution(payload)
        answers[str(data.item_id)] = result
        item = db.get(m.Item, data.item_id)
        if item and item.data == payload:
            progress = db.scalar(select(m.Progress).where(m.Progress.profile_id == session.profile_id, m.Progress.item_id == data.item_id))
            if progress:
                progress.correct = all(results)
                progress.attempts += 1
                progress.updated_at = m.now()
            else:
                db.add(m.Progress(profile_id=session.profile_id, item_id=data.item_id, correct=all(results)))
    session.answers = answers
    try:
        db.commit()
    except (StaleDataError, IntegrityError):
        db.rollback()
        raise HTTPException(409, "Ответ обрабатывается другим запросом. Повторите отправку.")
    return result


@app.get("/api/sessions/{session_id}/results")
def results(session_id: str, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    session = owned_session(session_id, user, db)
    if all(str(i["id"]) in session.answers for i in session.items) and session.status == "active":
        session.status = "finished"
        db.execute(delete(m.TrainingListLock).where(m.TrainingListLock.session_id == session.id))
        db.commit()
    return session_results(session)


@app.post("/api/sessions/{session_id}/finish")
def finish_session(session_id: str, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    session = owned_session(session_id, user, db)
    session.status = "finished"
    try:
        db.execute(delete(m.TrainingListLock).where(m.TrainingListLock.session_id == session.id))
        db.commit()
    except StaleDataError:
        db.rollback()
        raise HTTPException(409, "Тренировка изменена в другом окне. Повторите завершение.")
    return session_results(session)


def session_results(session):
    answers = {k: v for k, v in session.answers.items() if not k.startswith("partial:")}
    mistakes = [{"id": i["id"], "source": i["source"], "solution": solution(i["data"]),
                 "data": i["data"], "layout": task_layout(i["source"], i["data"]),
                 "explanation": i["data"].get("explanation", "")} for i in session.items
                if str(i["id"]) in answers and not answers[str(i["id"])]["correct"]]
    return {"total": len(answers), "correct": sum(a["correct"] for a in answers.values()), "mistakes": mistakes,
            "complete": len(answers) == len(session.items), "profile_id": session.profile_id, "list_id": session.list_id,
            "list_ids": session.context.get("list_ids", [session.list_id]), "category": session.context.get("category")}


# ---------------------------------------------------------------------------
# Telegram students, invitations and homework

def telegram_invite(db, user, create=True):
    invite = db.scalar(select(m.TelegramInvite).where(m.TelegramInvite.owner_id == user.id))
    if not invite and create:
        invite = m.TelegramInvite(owner_id=user.id, token=secrets.token_urlsafe(32))
        db.add(invite)
        db.commit()
    return invite


def student_json(student):
    name = " ".join(p for p in (student.first_name, student.last_name) if p).strip()
    return {"id": student.id, "telegram_user_id": student.telegram_user_id, "name": name or "Ученик Telegram",
            "first_name": student.first_name, "last_name": student.last_name, "username": student.username,
            "avatar_url": student.avatar_url, "created_at": student.created_at, "last_seen_at": student.last_seen_at}


def homework_owned(profile_id, user, db):
    profile = db.get(m.HomeworkProfile, profile_id)
    if not profile or profile.owner_id != user.id:
        raise HTTPException(404, "Домашняя группа не найдена.")
    return profile


def telegram_student_owned(student_id, user, db):
    student = db.get(m.TelegramStudent, student_id)
    if not student or student.owner_id != user.id:
        raise HTTPException(404, "Ученик не найден.")
    return student


def homework_assignment_owned(profile_id, list_id, user, db):
    homework_owned(profile_id, user, db)
    assignment = db.scalar(select(m.HomeworkAssignment).where(
        m.HomeworkAssignment.profile_id == profile_id,
        m.HomeworkAssignment.list_id == list_id,
    ))
    if not assignment:
        raise HTTPException(404, "Список не назначен.")
    owned_list(list_id, user, db)
    return assignment


def student_list_stats(items, progress, include_items=False):
    correct = sum(bool(progress.get(item.id)) and progress[item.id].correct is True for item in items)
    fixed = sum(
        bool(progress.get(item.id)) and progress[item.id].correct is True and (progress[item.id].wrong_attempts or 0) > 0
        for item in items
    )
    mistakes = sum(bool(progress.get(item.id)) and progress[item.id].correct is False for item in items)
    summary = {
        "total": len(items),
        "correct": correct,
        "clean": correct - fixed,
        "fixed": fixed,
        "mistakes": mistakes,
        "with_mistakes": fixed + mistakes,
        "remaining": len(items) - correct - mistakes,
    }
    if not include_items:
        return summary
    rows = []
    for item in items:
        entry = progress.get(item.id)
        wrong_attempts = ((entry.wrong_attempts or 0) if entry.correct else max(1, entry.wrong_attempts or 0)) if entry else 0
        status = ("fixed" if wrong_attempts > 0 else "correct") if entry and entry.correct else "mistake" if entry else "new"
        rows.append({
            **item_json(item),
            "status": status,
            "attempts": entry.attempts if entry else 0,
            "wrong_attempts": wrong_attempts,
            "first_wrong_choices": entry.first_wrong_choices if entry else None,
            "updated_at": entry.updated_at if entry else None,
        })
    return {**summary, "items": rows}


def serialize_pass_items(items_rows):
    serialized = []
    for row in items_rows:
        entry = dict(row)
        if entry.get("updated_at") is not None and hasattr(entry["updated_at"], "isoformat"):
            entry["updated_at"] = entry["updated_at"].isoformat()
        serialized.append(entry)
    return serialized


def progress_summary(student_id, list_id, db, include_items=False, include_passes=False):
    items = [item for item in db.scalars(select(m.Item).where(m.Item.list_id == list_id).order_by(m.Item.position)) if not item.needs_review]
    progress = {p.item_id: p for p in db.scalars(select(m.TelegramProgress).where(
        m.TelegramProgress.student_id == student_id,
        m.TelegramProgress.item_id.in_([item.id for item in items] or [-1]),
    ))}
    stats = student_list_stats(items, progress, include_items=include_items or include_passes)
    archived = list(db.scalars(select(m.TelegramListPass).where(
        m.TelegramListPass.student_id == student_id,
        m.TelegramListPass.list_id == list_id,
    ).order_by(m.TelegramListPass.pass_number.asc(), m.TelegramListPass.id.asc())))
    current_completed = stats["total"] > 0 and stats["correct"] == stats["total"]
    completions = len(archived) + (1 if current_completed else 0)
    result = {
        **stats,
        "completions": completions,
        "completed": completions > 0,
        "current_completed": current_completed,
    }
    if not include_items and "items" in result:
        result.pop("items")
    if include_passes:
        passes = []
        for p in archived:
            passes.append({
                "id": f"pass-{p.id}",
                "pass_number": p.pass_number,
                "status": "completed",
                "completed_at": p.completed_at,
                "total": p.total,
                "correct": p.correct,
                "clean": p.clean,
                "fixed": p.fixed,
                "mistakes": p.mistakes,
                "with_mistakes": p.fixed + p.mistakes,
                "remaining": max(0, p.total - p.correct - p.mistakes),
                "items": p.items_snapshot or [],
            })
        current_updated_at = max((p.updated_at for p in progress.values() if p.updated_at), default=None)
        current_status = "completed" if current_completed else ("in_progress" if stats["correct"] > 0 or stats["mistakes"] > 0 else "new")
        passes.append({
            "id": "current",
            "pass_number": len(archived) + 1,
            "status": current_status,
            "completed_at": current_updated_at if current_completed else None,
            "total": stats["total"],
            "correct": stats["correct"],
            "clean": stats["clean"],
            "fixed": stats["fixed"],
            "mistakes": stats["mistakes"],
            "with_mistakes": stats["with_mistakes"],
            "remaining": stats["remaining"],
            "items": stats.get("items", []),
        })
        result["passes"] = passes
    return result


def students_overview_json(students, user, db):
    if not students:
        return []
    student_ids = [s.id for s in students]
    memberships = db.execute(
        select(m.HomeworkMembership.student_id, m.HomeworkProfile)
        .join(m.HomeworkProfile, m.HomeworkProfile.id == m.HomeworkMembership.profile_id)
        .where(m.HomeworkProfile.owner_id == user.id, m.HomeworkMembership.student_id.in_(student_ids))
        .order_by(m.HomeworkProfile.created_at.desc())
    ).all()
    groups_by_student = defaultdict(list)
    profile_ids = set()
    for sid, profile in memberships:
        groups_by_student[sid].append({"id": profile.id, "name": profile.name, "kind": profile.kind})
        profile_ids.add(profile.id)
    assignments = list(db.scalars(select(m.HomeworkAssignment).where(
        m.HomeworkAssignment.profile_id.in_(profile_ids or {-1})
    )))
    lists_by_profile = defaultdict(list)
    list_ids = set()
    for a in assignments:
        lists_by_profile[a.profile_id].append(a.list_id)
        list_ids.add(a.list_id)
    items_by_list = defaultdict(list)
    all_item_ids = []
    for item in db.scalars(select(m.Item).where(m.Item.list_id.in_(list_ids or {-1})).order_by(m.Item.position)):
        if not item.needs_review:
            items_by_list[item.list_id].append(item)
            all_item_ids.append(item.id)
    progress_by_student = defaultdict(dict)
    for p in db.scalars(select(m.TelegramProgress).where(
        m.TelegramProgress.student_id.in_(student_ids),
        m.TelegramProgress.item_id.in_(all_item_ids or [-1]),
    )):
        progress_by_student[p.student_id][p.item_id] = p
    archived_counts = defaultdict(int)
    for sid, lid in db.execute(select(m.TelegramListPass.student_id, m.TelegramListPass.list_id).where(
        m.TelegramListPass.student_id.in_(student_ids),
        m.TelegramListPass.list_id.in_(list_ids or {-1}),
    )).all():
        archived_counts[(sid, lid)] += 1
    output = []
    for student in students:
        assigned_list_ids = list(dict.fromkeys(
            lid for g in groups_by_student[student.id] for lid in lists_by_profile[g["id"]]
        ))
        totals = {"lists_total": len(assigned_list_ids), "lists_completed": 0, "total": 0,
                  "correct": 0, "clean": 0, "fixed": 0, "mistakes": 0, "with_mistakes": 0, "remaining": 0}
        for lid in assigned_list_ids:
            stats = student_list_stats(items_by_list[lid], progress_by_student[student.id])
            current_completed = stats["total"] > 0 and stats["correct"] == stats["total"]
            completions = archived_counts[(student.id, lid)] + (1 if current_completed else 0)
            if completions > 0:
                totals["lists_completed"] += 1
            for key in ("total", "correct", "clean", "fixed", "mistakes", "with_mistakes", "remaining"):
                totals[key] += stats[key]
        output.append({**student_json(student), "groups": groups_by_student[student.id], "homework": totals})
    return output


def assignment_json(assignment, db, include_students=True):
    task_list, folder = db.execute(select(m.TaskList, m.Folder).join(m.Folder).where(m.TaskList.id == assignment.list_id)).one()
    total = sum(1 for item in db.scalars(select(m.Item).where(m.Item.list_id == task_list.id)) if not item.needs_review)
    result = {"id": assignment.id, "list_id": task_list.id, "name": task_list.name, "category": folder.category,
              "folder": folder.name, "total": total, "created_at": assignment.created_at}
    if include_students:
        result["students"] = []
        students = list(db.scalars(select(m.TelegramStudent).join(m.HomeworkMembership, m.HomeworkMembership.student_id == m.TelegramStudent.id)
                                   .where(m.HomeworkMembership.profile_id == assignment.profile_id).order_by(m.TelegramStudent.created_at)))
        for student in students:
            result["students"].append({"student": student_json(student), **progress_summary(student.id, task_list.id, db)})
    return result


def homework_profile_json(profile, db):
    students = list(db.scalars(select(m.TelegramStudent).join(m.HomeworkMembership, m.HomeworkMembership.student_id == m.TelegramStudent.id)
                               .where(m.HomeworkMembership.profile_id == profile.id).order_by(m.TelegramStudent.created_at)))
    assignments = list(db.scalars(select(m.HomeworkAssignment).where(m.HomeworkAssignment.profile_id == profile.id)
                                  .order_by(m.HomeworkAssignment.created_at.desc())))
    return {"id": profile.id, "name": profile.name, "kind": profile.kind, "note": profile.note,
            "created_at": profile.created_at, "students": [student_json(s) for s in students],
            "lists": [assignment_json(a, db) for a in assignments]}


@app.get("/api/telegram/invite")
def get_telegram_invite(db: Session = Depends(get_db), user=Depends(auth.current_user)):
    invite = telegram_invite(db, user)
    return {"configured": bool(tg.BOT_TOKEN and tg.BOT_USERNAME), "url": tg.invite_url(invite.token),
            "created_at": invite.created_at}


@app.post("/api/telegram/invite/reset")
def reset_telegram_invite(db: Session = Depends(get_db), user=Depends(auth.current_user)):
    invite = telegram_invite(db, user, create=False)
    if invite:
        invite.token = secrets.token_urlsafe(32)
        invite.created_at = m.now()
    else:
        invite = telegram_invite(db, user)
    db.commit()
    return {"configured": bool(tg.BOT_TOKEN and tg.BOT_USERNAME), "url": tg.invite_url(invite.token),
            "created_at": invite.created_at}


@app.get("/api/telegram/students")
def telegram_students(db: Session = Depends(get_db), user=Depends(auth.current_user)):
    students = list(db.scalars(select(m.TelegramStudent).where(
        m.TelegramStudent.owner_id == user.id, m.TelegramStudent.blocked.is_(False)
    ).order_by(m.TelegramStudent.created_at.desc())))
    return students_overview_json(students, user, db)


@app.get("/api/telegram/students/{student_id}/progress")
def telegram_student_progress(student_id: int, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    student = telegram_student_owned(student_id, user, db)
    if student.blocked:
        raise HTTPException(404, "Ученик не найден.")
    profiles = list(db.scalars(
        select(m.HomeworkProfile)
        .join(m.HomeworkMembership, m.HomeworkMembership.profile_id == m.HomeworkProfile.id)
        .where(m.HomeworkMembership.student_id == student.id, m.HomeworkProfile.owner_id == user.id)
        .order_by(m.HomeworkProfile.created_at.desc())
    ))
    profile_by_id = {p.id: p for p in profiles}
    assignments = list(db.scalars(
        select(m.HomeworkAssignment)
        .where(m.HomeworkAssignment.profile_id.in_(list(profile_by_id) or [-1]))
        .order_by(m.HomeworkAssignment.created_at.desc())
    ))
    by_list = {}
    for assignment in assignments:
        profile = profile_by_id[assignment.profile_id]
        group_info = {"id": profile.id, "name": profile.name, "kind": profile.kind}
        if assignment.list_id not in by_list:
            by_list[assignment.list_id] = {"assignment": assignment, "groups": [group_info]}
        elif all(g["id"] != profile.id for g in by_list[assignment.list_id]["groups"]):
            by_list[assignment.list_id]["groups"].append(group_info)
    lists = []
    summary = {"lists_total": len(by_list), "lists_completed": 0, "total": 0,
               "correct": 0, "clean": 0, "fixed": 0, "mistakes": 0, "with_mistakes": 0, "remaining": 0}
    for list_id, info in by_list.items():
        task_list, folder = db.execute(select(m.TaskList, m.Folder).join(m.Folder).where(m.TaskList.id == list_id)).one()
        stats = progress_summary(student.id, list_id, db, include_items=True, include_passes=True)
        completed = stats["completed"]
        if completed:
            summary["lists_completed"] += 1
        for key in ("total", "correct", "clean", "fixed", "mistakes", "with_mistakes", "remaining"):
            summary[key] += stats[key]
        lists.append({
            "id": info["assignment"].id,
            "list_id": task_list.id,
            "name": task_list.name,
            "category": folder.category,
            "folder": folder.name,
            "groups": info["groups"],
            "created_at": info["assignment"].created_at,
            **stats,
        })
    return {
        "student": student_json(student),
        "groups": [{"id": p.id, "name": p.name, "kind": p.kind} for p in profiles],
        "summary": summary,
        "lists": lists,
    }


@app.get("/api/telegram/students/avatar/{telegram_user_id}")
def telegram_student_avatar(telegram_user_id: str, sig: str = ""):
    """Proxy Telegram's image without exposing the bot token to a browser."""
    return tg.avatar_response(telegram_user_id, sig)


@app.delete("/api/telegram/students/{student_id}", status_code=204)
def remove_telegram_student(student_id: int, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    student = telegram_student_owned(student_id, user, db)
    student.blocked = True
    invite = telegram_invite(db, user)
    student.blocked_invite_token = invite.token
    db.execute(delete(m.HomeworkMembership).where(m.HomeworkMembership.student_id == student.id))
    db.commit()


@app.post("/api/telegram/webhook")
async def telegram_webhook(request: Request, db: Session = Depends(get_db)):
    if tg.WEBHOOK_SECRET and request.headers.get("X-Telegram-Bot-Api-Secret-Token") != tg.WEBHOOK_SECRET:
        raise HTTPException(403, "Недействительный секрет webhook.")
    try:
        update = await request.json()
    except ValueError:
        raise HTTPException(400, "Некорректное обновление Telegram.")
    tg.handle_update(update, db)
    return {"ok": True}


@app.get("/api/homework")
def homework_profiles(db: Session = Depends(get_db), user=Depends(auth.current_user)):
    return [homework_profile_json(profile, db) for profile in db.scalars(select(m.HomeworkProfile).where(
        m.HomeworkProfile.owner_id == user.id).order_by(m.HomeworkProfile.created_at.desc()))]


@app.post("/api/homework", status_code=201)
def create_homework_profile(data: s.HomeworkProfileInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    profile = m.HomeworkProfile(owner_id=user.id, **data.model_dump())
    db.add(profile)
    db.commit()
    return {"id": profile.id}


@app.put("/api/homework/{profile_id}")
def update_homework_profile(profile_id: int, data: s.HomeworkProfileInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    profile = homework_owned(profile_id, user, db)
    for key, value in data.model_dump().items():
        setattr(profile, key, value)
    db.commit()
    return {"id": profile.id}


@app.delete("/api/homework/{profile_id}", status_code=204)
def delete_homework_profile(profile_id: int, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    db.delete(homework_owned(profile_id, user, db))
    db.commit()


@app.post("/api/homework/{profile_id}/students", status_code=201)
def bind_homework_student(profile_id: int, data: s.StudentBindingInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    homework_owned(profile_id, user, db)
    telegram_student_owned(data.student_id, user, db)
    if db.scalar(select(m.HomeworkMembership.id).where(m.HomeworkMembership.profile_id == profile_id,
                                                       m.HomeworkMembership.student_id == data.student_id)):
        raise HTTPException(409, "Ученик уже добавлен.")
    db.add(m.HomeworkMembership(profile_id=profile_id, student_id=data.student_id))
    db.commit()
    return {"ok": True}


@app.delete("/api/homework/{profile_id}/students/{student_id}", status_code=204)
def unbind_homework_student(profile_id: int, student_id: int, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    homework_owned(profile_id, user, db)
    telegram_student_owned(student_id, user, db)
    db.execute(delete(m.HomeworkMembership).where(m.HomeworkMembership.profile_id == profile_id,
                                                   m.HomeworkMembership.student_id == student_id))
    db.commit()


@app.post("/api/homework/{profile_id}/lists", status_code=201)
def assign_homework_list(profile_id: int, data: s.HomeworkListInput, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    homework_owned(profile_id, user, db)
    owned_list(data.list_id, user, db)
    if db.scalar(select(m.HomeworkAssignment.id).where(m.HomeworkAssignment.profile_id == profile_id,
                                                       m.HomeworkAssignment.list_id == data.list_id)):
        raise HTTPException(409, "Список уже назначен.")
    db.add(m.HomeworkAssignment(profile_id=profile_id, list_id=data.list_id))
    db.commit()
    return {"ok": True}


@app.delete("/api/homework/{profile_id}/lists/{list_id}", status_code=204)
def remove_homework_list(profile_id: int, list_id: int, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    assignment = homework_assignment_owned(profile_id, list_id, user, db)
    db.delete(assignment)
    db.commit()


@app.get("/api/homework/{profile_id}/lists/{list_id}/progress")
def homework_list_progress(profile_id: int, list_id: int, db: Session = Depends(get_db), user=Depends(auth.current_user)):
    assignment = homework_assignment_owned(profile_id, list_id, user, db)
    members = list(db.scalars(select(m.TelegramStudent).join(m.HomeworkMembership, m.HomeworkMembership.student_id == m.TelegramStudent.id)
                             .where(m.HomeworkMembership.profile_id == profile_id, m.TelegramStudent.blocked.is_(False))
                             .order_by(m.TelegramStudent.created_at)))
    result = {"assignment": assignment_json(assignment, db, include_students=False), "students": []}
    for student in members:
        result["students"].append({
            "student": student_json(student),
            **progress_summary(student.id, list_id, db, include_items=True, include_passes=True),
        })
    return result


def normalize_yo(value):
    if isinstance(value, str):
        return value.translate(str.maketrans("ёЁ", "еЕ"))
    if isinstance(value, list):
        return [normalize_yo(v) for v in value]
    if isinstance(value, dict):
        return {key: normalize_yo(value) for key, value in value.items()}
    return value


def telegram_public_item(snapshot):
    category = snapshot["category"]
    retry = bool(snapshot.get("retry"))
    if category == "lexical":
        data = snapshot.get("public_data") or snapshot["data"]
        return {"key": snapshot["key"], "id": snapshot["id"], "tokens": data["tokens"], "retry": retry,
                "explanation": data.get("explanation", ""), "layout": task_layout(snapshot["source"], data)}
    data = snapshot.get("public_data") or normalize_yo(snapshot["data"])
    if category == "stress":
        return {"key": snapshot["key"], "id": snapshot["id"], "word": data["word"], "retry": retry,
                "explanation": data.get("explanation", ""), "layout": task_layout(normalize_yo(snapshot["source"]), data)}
    return {"key": snapshot["key"], "id": snapshot["id"], "parts": data["parts"], "retry": retry,
            "explanation": data.get("explanation", ""), "layout": task_layout(normalize_yo(snapshot["source"]), data)}


def telegram_public_data(data, category):
    if category == "lexical":
        return {"tokens": data["tokens"], "explanation": data.get("explanation", "")}
    data = normalize_yo(data)
    if category == "stress":
        return data
    parts = []
    for part in data["parts"]:
        if "text" in part:
            parts.append(part)
        else:
            options = part["options"][:]
            random.SystemRandom().shuffle(options)
            parts.append({"hint": part["hint"], "options": options})
    return {"parts": parts, "explanation": data.get("explanation", "")}


def telegram_display_source(source, category):
    """Return a student-safe label for the word details screen.

    The imported source contains every answer option, including the correct
    one.  Details only need to identify the task, so annotations and answer
    lists are replaced with a neutral placeholder before they leave the API.
    """
    if category == "lexical":
        return re.sub(r"\[([^\[\]]*)\]", r"\1", source).strip()
    display = re.sub(r"\[[^\[\]]*\]", "", source)
    if category != "stress":
        display = re.sub(r"\([^()]*\)", "___", display)
    return normalize_yo(display).strip()


def telegram_student_assignment(student_id, assignment_id, db):
    assignment = db.get(m.HomeworkAssignment, assignment_id)
    if not assignment or not db.scalar(select(m.HomeworkMembership.id).where(
            m.HomeworkMembership.profile_id == assignment.profile_id, m.HomeworkMembership.student_id == student_id)):
        raise HTTPException(404, "Задание не найдено.")
    return assignment


def telegram_assignment_json(student_id, assignment, db, include_items=False):
    task_list, folder = db.execute(select(m.TaskList, m.Folder).join(m.Folder).where(m.TaskList.id == assignment.list_id)).one()
    result = {**assignment_json(assignment, db, include_students=False), **progress_summary(student_id, task_list.id, db)}
    if include_items:
        items = [item for item in db.scalars(select(m.Item).where(m.Item.list_id == task_list.id).order_by(m.Item.position)) if not item.needs_review]
        progress = {p.item_id: p for p in db.scalars(select(m.TelegramProgress).where(
            m.TelegramProgress.student_id == student_id,
            m.TelegramProgress.item_id.in_([item.id for item in items] or [-1]),
        ))}
        # Details are intentionally safe for a student: show the source word
        # and its state, but do not send structured answers/solutions.
        result["items"] = [{"id": item.id, "source": telegram_display_source(item.source, folder.category),
                            "display": telegram_display_source(item.source, folder.category),
                            "status": "correct" if progress.get(item.id) and progress[item.id].correct else
                            "mistake" if progress.get(item.id) else "new"} for item in items]
    return result


def telegram_queue(student_id, assignment, db):
    items = [item for item in db.scalars(select(m.Item).where(m.Item.list_id == assignment.list_id).order_by(m.Item.position)) if not item.needs_review]
    progress = {p.item_id: p for p in db.scalars(select(m.TelegramProgress).where(
        m.TelegramProgress.student_id == student_id,
        m.TelegramProgress.item_id.in_([item.id for item in items] or [-1]),
    ))}
    unseen = [item for item in items if item.id not in progress]
    mistakes = [item for item in items if item.id in progress and not progress[item.id].correct]
    random.SystemRandom().shuffle(unseen)
    random.SystemRandom().shuffle(mistakes)
    # Distribute previously missed words through the new words instead of
    # placing all of them in a discouraging block at the end.
    queue = []
    total_mistakes = len(mistakes)
    for index, item in enumerate(unseen):
        queue.append(item)
        target = round((index + 1) * total_mistakes / max(1, len(unseen)))
        while len(mistakes) > total_mistakes - target:
            queue.append(mistakes.pop(0))
    queue.extend(mistakes)
    return queue


def telegram_session_json(session, db):
    current = session.items[session.cursor] if session.cursor < len(session.items) else None
    choices = session.answers.get(f"partial:{current['key']}", []) if current else []
    feedback = session.answers.get(current["key"]) if current else None
    if choices and not feedback:
        if "tokens" in current["data"]:
            correct = [current["data"]["target"]]
        else:
            payload = normalize_yo(current["data"])
            correct = [payload["stress"]] if "word" in payload else [normalize_yo(p["correct"]) for p in payload["parts"] if "options" in p]
        checks = [normalize_yo(a) == b for a, b in zip(choices, correct)]
        feedback = {"complete": False, "correct": all(checks), "results": checks,
                    "correct_answers": correct[:len(choices)]}
    items = [telegram_public_item(item) for item in session.items]
    assignment = db.get(m.HomeworkAssignment, session.assignment_id)
    unique_ids = list(dict.fromkeys(item["id"] for item in session.items))
    latest_by_item = {}
    for item in session.items:
        if item["key"] in session.answers:
            latest_by_item[item["id"]] = bool(session.answers[item["key"]].get("correct"))
    round_correct = sum(value is True for value in latest_by_item.values())
    round_mistakes = sum(value is False for value in latest_by_item.values())
    return {"id": session.id, "status": session.status, "category": session.items[0]["category"] if session.items else None,
            "name": db.get(m.TaskList, assignment.list_id).name if assignment else "Домашнее задание",
            "assignment_id": session.assignment_id, "items": items, "index": session.cursor,
            "choices": choices, "feedback": feedback,
            "answered": sum(not key.startswith("partial:") for key in session.answers),
            "round_correct": round_correct,
            "round_mistakes": round_mistakes,
            "round_answered": len(latest_by_item),
            "round_total": len(unique_ids),
            "progress": telegram_assignment_json(session.student_id, assignment, db) if assignment else {}}


def mini_student_from_request(request, db):
    return tg.mini_student(request, db)


@app.get("/api/telegram/me")
def telegram_me(request: Request, db: Session = Depends(get_db)):
    student = mini_student_from_request(request, db)
    assignments = list(db.scalars(select(m.HomeworkAssignment).join(m.HomeworkMembership, m.HomeworkMembership.profile_id == m.HomeworkAssignment.profile_id)
                                 .where(m.HomeworkMembership.student_id == student.id)
                                 .order_by(m.HomeworkAssignment.created_at.desc())))
    return {"student": student_json(student), "assignments": [telegram_assignment_json(student.id, a, db) for a in assignments]}


@app.get("/api/telegram/assignments/{assignment_id}")
def telegram_assignment(assignment_id: int, request: Request, db: Session = Depends(get_db)):
    student = mini_student_from_request(request, db)
    assignment = telegram_student_assignment(student.id, assignment_id, db)
    return telegram_assignment_json(student.id, assignment, db, include_items=True)


@app.post("/api/telegram/assignments/{assignment_id}/sessions", status_code=201)
def create_telegram_session(assignment_id: int, request: Request, db: Session = Depends(get_db)):
    student = mini_student_from_request(request, db)
    assignment = telegram_student_assignment(student.id, assignment_id, db)
    active = db.scalar(select(m.TelegramTrainingSession).where(
        m.TelegramTrainingSession.student_id == student.id,
        m.TelegramTrainingSession.assignment_id == assignment_id,
        m.TelegramTrainingSession.status == "active",
    ).order_by(m.TelegramTrainingSession.created_at.desc()))
    if active:
        return telegram_session_json(active, db)
    queue = telegram_queue(student.id, assignment, db)
    if not queue:
        raise HTTPException(409, "Список уже завершён.")
    task_list, folder = db.execute(select(m.TaskList, m.Folder).join(m.Folder).where(m.TaskList.id == assignment.list_id)).one()
    snapshots = [{"key": secrets.token_urlsafe(9), "id": item.id, "list_id": item.list_id,
                  "data": item.data, "public_data": telegram_public_data(item.data, folder.category),
                  "source": item.source, "category": folder.category} for item in queue]
    session = m.TelegramTrainingSession(id=secrets.token_urlsafe(24), student_id=student.id,
                                        assignment_id=assignment_id, items=snapshots, answers={})
    db.add(session)
    db.commit()
    return telegram_session_json(session, db)


@app.post("/api/telegram/assignments/{assignment_id}/restart", status_code=201)
def restart_telegram_assignment(assignment_id: int, request: Request, db: Session = Depends(get_db)):
    student = mini_student_from_request(request, db)
    assignment = telegram_student_assignment(student.id, assignment_id, db)
    items = [item for item in db.scalars(select(m.Item).where(m.Item.list_id == assignment.list_id).order_by(m.Item.position))
             if not item.needs_review]
    if not items:
        raise HTTPException(409, "В списке нет заданий.")
    item_ids = [item.id for item in items]
    progress = {p.item_id: p for p in db.scalars(select(m.TelegramProgress).where(
        m.TelegramProgress.student_id == student.id,
        m.TelegramProgress.item_id.in_(item_ids),
    ))}
    stats = student_list_stats(items, progress, include_items=True)
    if stats["total"] == 0 or stats["correct"] != stats["total"]:
        raise HTTPException(409, "Список ещё не завершён.")
    existing_count = db.scalar(select(func.count(m.TelegramListPass.id)).where(
        m.TelegramListPass.student_id == student.id,
        m.TelegramListPass.list_id == assignment.list_id,
    )) or 0
    completed_at = max((p.updated_at for p in progress.values() if p.updated_at), default=m.now())
    db.add(m.TelegramListPass(
        student_id=student.id,
        list_id=assignment.list_id,
        pass_number=existing_count + 1,
        total=stats["total"],
        correct=stats["correct"],
        clean=stats["clean"],
        fixed=stats["fixed"],
        mistakes=stats["mistakes"],
        items_snapshot=serialize_pass_items(stats["items"]),
        completed_at=completed_at,
    ))
    db.execute(delete(m.TelegramProgress).where(
        m.TelegramProgress.student_id == student.id,
        m.TelegramProgress.item_id.in_(item_ids),
    ))
    assignment_ids_for_list = list(db.scalars(select(m.HomeworkAssignment.id).where(
        m.HomeworkAssignment.list_id == assignment.list_id
    )))
    for active in db.scalars(select(m.TelegramTrainingSession).where(
        m.TelegramTrainingSession.student_id == student.id,
        m.TelegramTrainingSession.assignment_id.in_(assignment_ids_for_list or [assignment_id]),
        m.TelegramTrainingSession.status == "active",
    )):
        active.status = "finished"
    db.flush()
    queue = telegram_queue(student.id, assignment, db)
    task_list, folder = db.execute(select(m.TaskList, m.Folder).join(m.Folder).where(m.TaskList.id == assignment.list_id)).one()
    snapshots = [{"key": secrets.token_urlsafe(9), "id": item.id, "list_id": item.list_id,
                  "data": item.data, "public_data": telegram_public_data(item.data, folder.category),
                  "source": item.source, "category": folder.category} for item in queue]
    session = m.TelegramTrainingSession(id=secrets.token_urlsafe(24), student_id=student.id,
                                        assignment_id=assignment_id, items=snapshots, answers={})
    db.add(session)
    db.commit()
    return telegram_session_json(session, db)


def telegram_owned_session(session_id, request, db):
    student = mini_student_from_request(request, db)
    session = db.get(m.TelegramTrainingSession, session_id)
    if not session or session.student_id != student.id:
        raise HTTPException(404, "Тренировка не найдена.")
    return session


@app.get("/api/telegram/sessions/{session_id}")
def get_telegram_session(session_id: str, request: Request, db: Session = Depends(get_db)):
    return telegram_session_json(telegram_owned_session(session_id, request, db), db)


@app.post("/api/telegram/sessions/{session_id}/answers")
def answer_telegram_session(session_id: str, data: s.TelegramAnswerInput, request: Request, db: Session = Depends(get_db)):
    session = telegram_owned_session(session_id, request, db)
    if session.status != "active":
        raise HTTPException(409, "Тренировка уже завершена.")
    if data.item_key in session.answers:
        return {**session.answers[data.item_key], "session": telegram_session_json(session, db)}
    snapshot_index = next((idx for idx, item in enumerate(session.items) if item["key"] == data.item_key), None)
    if snapshot_index is None:
        raise HTTPException(422, "Задание не входит в тренировку.")
    snapshot = session.items[snapshot_index]
    payload = snapshot["data"]
    if "word" in payload:
        choice = data.choices[0]
        if not isinstance(choice, int) or isinstance(choice, bool) or choice < 0 or choice >= len(payload["word"]) or payload["word"][choice].lower() not in "аеёиоуыэюя":
            raise HTTPException(422, "Выберите гласную.")
        correct_answers = [payload["stress"]]
    elif "tokens" in payload:
        if len(data.choices) > 1:
            raise HTTPException(422, "Слишком много ответов.")
        choice = data.choices[0]
        word_count = sum(1 for t in payload["tokens"] if "word" in t)
        if not isinstance(choice, int) or isinstance(choice, bool) or choice < 0 or choice >= word_count:
            raise HTTPException(422, "Выберите слово.")
        correct_answers = [payload["target"]]
    else:
        gaps = [part for part in payload["parts"] if "options" in part]
        if len(data.choices) > len(gaps):
            raise HTTPException(422, "Слишком много ответов.")
        if any(normalize_yo(choice) not in [normalize_yo(option) for option in gaps[i]["options"]]
               for i, choice in enumerate(data.choices)):
            raise HTTPException(422, "Неизвестный вариант ответа.")
        correct_answers = [part["correct"] for part in gaps]
    key = f"partial:{data.item_key}"
    previous = session.answers.get(key, [])
    if data.choices[:len(previous)] != previous:
        raise HTTPException(409, "Нельзя изменить уже данный ответ.")
    results = [normalize_yo(choice) == normalize_yo(correct) for choice, correct in zip(data.choices, correct_answers)]
    complete = len(data.choices) == len(correct_answers)
    is_correct = all(results)
    result = {"correct": is_correct, "results": results,
              "correct_answers": normalize_yo(correct_answers[:len(data.choices)]), "complete": complete}
    answers = dict(session.answers)
    answers[key] = data.choices
    if complete:
        result["solution"] = solution(payload) if "tokens" in payload else normalize_yo(solution(payload))
        answers[data.item_key] = result
        progress = db.scalar(select(m.TelegramProgress).where(m.TelegramProgress.student_id == session.student_id,
                                                             m.TelegramProgress.item_id == snapshot["id"]))
        if progress:
            progress.correct = is_correct
            progress.attempts += 1
            if not is_correct:
                progress.wrong_attempts = (progress.wrong_attempts or 0) + 1
                if progress.first_wrong_choices is None:
                    progress.first_wrong_choices = list(data.choices)
            progress.updated_at = m.now()
        else:
            db.add(m.TelegramProgress(
                student_id=session.student_id,
                item_id=snapshot["id"],
                correct=is_correct,
                attempts=1,
                wrong_attempts=0 if is_correct else 1,
                first_wrong_choices=None if is_correct else list(data.choices),
            ))
        if not is_correct:
            has_pending_retry = any(
                item["id"] == snapshot["id"] and item["key"] not in answers
                for item in session.items[snapshot_index + 1:]
            )
            if not has_pending_retry:
                retry_snapshot = {
                    "key": secrets.token_urlsafe(9),
                    "id": snapshot["id"],
                    "list_id": snapshot["list_id"],
                    "data": snapshot["data"],
                    "public_data": telegram_public_data(snapshot["data"], snapshot["category"]),
                    "source": snapshot["source"],
                    "category": snapshot["category"],
                    "retry": True,
                }
                updated_items = list(session.items)
                insert_at = min(len(updated_items), max(session.cursor, snapshot_index) + 4)
                updated_items.insert(insert_at, retry_snapshot)
                session.items = updated_items
    session.answers = answers
    db.commit()
    return {**result, "session": telegram_session_json(session, db)}


@app.post("/api/telegram/sessions/{session_id}/advance")
def advance_telegram_session(session_id: str, data: s.TelegramAdvanceInput, request: Request, db: Session = Depends(get_db)):
    session = telegram_owned_session(session_id, request, db)
    if session.cursor >= len(session.items) or session.items[session.cursor]["key"] != data.item_key or data.item_key not in session.answers:
        raise HTTPException(409, "Сначала ответьте на текущее задание.")
    if session.cursor + 1 >= len(session.items):
        latest_by_id = {}
        latest_snap = {}
        for item in session.items:
            if item["key"] in session.answers:
                latest_by_id[item["id"]] = bool(session.answers[item["key"]].get("correct"))
                latest_snap[item["id"]] = item
        missed_ids = [iid for iid, ok in latest_by_id.items() if not ok]
        if missed_ids:
            updated_items = list(session.items)
            for iid in missed_ids:
                snap = latest_snap[iid]
                updated_items.append({
                    "key": secrets.token_urlsafe(9),
                    "id": snap["id"],
                    "list_id": snap["list_id"],
                    "data": snap["data"],
                    "public_data": telegram_public_data(snap["data"], snap["category"]),
                    "source": snap["source"],
                    "category": snap["category"],
                    "retry": True,
                })
            session.items = updated_items
    if session.cursor + 1 < len(session.items):
        session.cursor += 1
    else:
        session.status = "finished"
    db.commit()
    return telegram_session_json(session, db)


@app.post("/api/telegram/sessions/{session_id}/finish")
def finish_telegram_session(session_id: str, request: Request, db: Session = Depends(get_db)):
    session = telegram_owned_session(session_id, request, db)
    session.status = "finished"
    db.commit()
    return telegram_session_json(session, db)
