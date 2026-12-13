"""Idempotent upgrades for databases created before format v2."""
import json
import re

from sqlalchemy import inspect, select, text

from . import models as m


def migrate(engine, db):
    columns = {c["name"] for c in inspect(engine).get_columns("training_sessions")}
    with engine.begin() as conn:
        # Legacy sessions could not be resumed: they must not block new rounds.
        for name, declaration in {
            "status": "VARCHAR NOT NULL DEFAULT 'finished'",
            "context": "JSON NOT NULL DEFAULT '{}'",
            "cursor": "INTEGER NOT NULL DEFAULT 0",
        }.items():
            if name not in columns:
                conn.execute(text(f"ALTER TABLE training_sessions ADD COLUMN {name} {declaration}"))
        conn.execute(text("DROP INDEX IF EXISTS one_active_training_per_profile"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS schema_versions (name VARCHAR PRIMARY KEY)"))
        folder_columns = {c["name"] for c in inspect(conn).get_columns("folders")}
        if "parent_id" not in folder_columns:
            conn.execute(text("ALTER TABLE folders ADD COLUMN parent_id INTEGER REFERENCES folders(id) ON DELETE CASCADE"))
        student_columns = {c["name"] for c in inspect(conn).get_columns("telegram_students")}
        if "blocked" not in student_columns:
            conn.execute(text("ALTER TABLE telegram_students ADD COLUMN blocked BOOLEAN NOT NULL DEFAULT 0"))
        if "blocked_invite_token" not in student_columns:
            conn.execute(text("ALTER TABLE telegram_students ADD COLUMN blocked_invite_token VARCHAR(96)"))
        if "telegram_progress" in inspect(conn).get_table_names():
            tp_columns = {c["name"] for c in inspect(conn).get_columns("telegram_progress")}
            if "wrong_attempts" not in tp_columns:
                conn.execute(text("ALTER TABLE telegram_progress ADD COLUMN wrong_attempts INTEGER NOT NULL DEFAULT 0"))
                conn.execute(text(
                    "UPDATE telegram_progress SET wrong_attempts = "
                    "CASE WHEN correct THEN CASE WHEN attempts > 1 THEN attempts - 1 ELSE 0 END ELSE attempts END"
                ))
            if "first_wrong_choices" not in tp_columns:
                conn.execute(text("ALTER TABLE telegram_progress ADD COLUMN first_wrong_choices JSON"))
                if "telegram_training_sessions" in inspect(conn).get_table_names():
                    seen = {}
                    rows = conn.execute(text(
                        "SELECT student_id, items, answers FROM telegram_training_sessions ORDER BY created_at ASC, id ASC"
                    )).all()
                    for student_id, raw_items, raw_answers in rows:
                        items_list = json.loads(raw_items) if isinstance(raw_items, str) else (raw_items or [])
                        answers_dict = json.loads(raw_answers) if isinstance(raw_answers, str) else (raw_answers or {})
                        for snap in items_list:
                            key = snap.get("key")
                            item_id = snap.get("id")
                            if not key or item_id is None or (student_id, item_id) in seen:
                                continue
                            ans = answers_dict.get(key)
                            partial = answers_dict.get(f"partial:{key}")
                            if isinstance(ans, dict) and ans.get("correct") is False and isinstance(partial, list) and partial:
                                seen[(student_id, item_id)] = partial
                    for (student_id, item_id), choices in seen.items():
                        conn.execute(
                            text(
                                "UPDATE telegram_progress SET first_wrong_choices = :choices "
                                "WHERE student_id = :sid AND item_id = :iid AND first_wrong_choices IS NULL"
                            ),
                            {"choices": json.dumps(choices, ensure_ascii=False), "sid": student_id, "iid": item_id},
                        )
        if not conn.scalar(text("SELECT name FROM schema_versions WHERE name = 'per_list_training_locks'")):
            # Existing active sessions keep their answers and now lock their own
            # source lists instead of the entire profile. Old schema fixtures may
            # have no context until the column upgrade above.
            for session_id, profile_id, context in conn.execute(text("SELECT id, profile_id, context FROM training_sessions WHERE status = 'active'")):
                for list_id in json.loads(context).get("list_ids", []):
                    conn.execute(text("INSERT INTO training_list_locks (profile_id, list_id, session_id) VALUES (:profile, :list, :session)"),
                                 {"profile": profile_id, "list": list_id, "session": session_id})
            conn.execute(text("INSERT INTO schema_versions (name) VALUES ('per_list_training_locks')"))
        if conn.scalar(text("SELECT name FROM schema_versions WHERE name = 'literal_spaces_v2'")):
            return
    # Rewrite old source only. Keep structured answers, IDs and Progress intact.
    for item in db.scalars(select(m.Item).join(m.TaskList).join(m.Folder).where(m.Folder.category == "spelling")):
        item.source = re.sub(r"\(([^()]*)\)", lambda match: "(" + ",".join(v.strip() for v in match[1].split(",")) + ")", item.source)
    db.execute(text("INSERT INTO schema_versions (name) VALUES ('literal_spaces_v2')"))
    db.commit()
