"""Aarav Assistant - Flask backend.

Keep API keys and passwords in the hosting provider's environment variables.
Do not put secrets in HTML or JavaScript files.
"""

import os
import secrets
import sqlite3
import time
from pathlib import Path
from functools import wraps

import requests
from flask import Flask, flash, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "aarav_assistant.db"
UPLOAD_DIR = BASE_DIR / "uploads"
MEDIA_DIR = UPLOAD_DIR / "media"
MUSIC_DIR = UPLOAD_DIR / "music"
KNOWLEDGE_DIR = UPLOAD_DIR / "knowledge"
for folder in (UPLOAD_DIR, MEDIA_DIR, MUSIC_DIR, KNOWLEDGE_DIR):
    folder.mkdir(parents=True, exist_ok=True)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".m4v"}
MUSIC_EXTENSIONS = {".mp3", ".wav", ".ogg", ".m4a", ".aac"}
KNOWLEDGE_EXTENSIONS = {".txt", ".md"}
MAX_REQUEST_BYTES = 100 * 1024 * 1024
MAX_MUSIC_BYTES = 30 * 1024 * 1024
MAX_KNOWLEDGE_BYTES = 5 * 1024 * 1024

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=MAX_REQUEST_BYTES,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("RENDER") == "true",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 12,
)


def db():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    with db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS chat_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('user','assistant')),
            content TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS uploads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL CHECK(kind IN ('media','music','knowledge')),
            original_name TEXT NOT NULL,
            stored_name TEXT NOT NULL UNIQUE,
            extension TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
        conn.commit()


init_db()


def entry_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("entry_ok"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "Enter the website password first."}), 401
            return redirect(url_for("home"))
        return fn(*args, **kwargs)
    return wrapper


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return jsonify({"error": "Please sign in first."}), 401
        return fn(*args, **kwargs)
    return wrapper


def owner_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("owner_ok"):
            return jsonify({"error": "Unlock the Owner Panel first."}), 403
        return fn(*args, **kwargs)
    return wrapper


def save_upload(file_storage, kind, allowed_extensions, max_bytes):
    if not file_storage or not file_storage.filename:
        raise ValueError("Choose a file first.")
    original = secure_filename(file_storage.filename)
    extension = Path(original).suffix.lower()
    if not original or extension not in allowed_extensions:
        raise ValueError("That file type is not supported.")
    # Read at most one byte beyond the limit so oversized uploads are rejected.
    content = file_storage.stream.read(max_bytes + 1)
    if not content:
        raise ValueError("The selected file is empty.")
    if len(content) > max_bytes:
        raise ValueError(f"File is too large. Maximum size is {max_bytes // (1024 * 1024)} MB.")

    folder = {"media": MEDIA_DIR, "music": MUSIC_DIR, "knowledge": KNOWLEDGE_DIR}[kind]
    stored_name = f"{secrets.token_hex(16)}{extension}"
    destination = folder / stored_name
    destination.write_bytes(content)
    try:
        with db() as conn:
            cursor = conn.execute(
                "INSERT INTO uploads (kind, original_name, stored_name, extension, size_bytes) VALUES (?, ?, ?, ?, ?)",
                (kind, original, stored_name, extension, len(content)),
            )
            conn.commit()
            upload_id = cursor.lastrowid
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return {"id": upload_id, "name": original, "stored_name": stored_name,
            "extension": extension, "size": len(content)}


def knowledge_context():
    pieces = []
    for path in sorted(KNOWLEDGE_DIR.iterdir()):
        if path.is_file() and path.suffix.lower() in KNOWLEDGE_EXTENSIONS:
            try:
                pieces.append(path.read_text(encoding="utf-8")[:12000])
            except (UnicodeDecodeError, OSError):
                continue
    return "\n\n".join(pieces)[:30000]


def trim_chat_history(conn, user_id):
    conn.execute("""DELETE FROM chat_messages WHERE user_id = ? AND id NOT IN
                    (SELECT id FROM chat_messages WHERE user_id = ? ORDER BY id DESC LIMIT 10)""",
                 (user_id, user_id))


@app.get("/")
def home():
    if session.get("entry_ok"):
        return redirect(url_for("assistant"))
    return render_template("entry.html")


@app.post("/enter")
def enter():
    expected = os.environ.get("ENTRY_PASSWORD", "")
    supplied = request.form.get("entry_password", "")
    if not expected:
        flash("The site owner must set ENTRY_PASSWORD in the hosting environment.", "error")
        return redirect(url_for("home"))
    if secrets.compare_digest(supplied, expected):
        session.clear()
        session["entry_ok"] = True
        session.permanent = True
        return redirect(url_for("assistant"))
    flash("That website password is not correct.", "error")
    return redirect(url_for("home"))


@app.get("/assistant")
@entry_required
def assistant():
    return render_template("index.html", username=session.get("username", ""))


@app.post("/api/signup")
@entry_required
def signup():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    if len(username) < 3 or len(username) > 24:
        return jsonify({"error": "Username must be 3–24 characters."}), 400
    if len(password) < 8 or len(password) > 200:
        return jsonify({"error": "Password must be 8–200 characters."}), 400
    try:
        with db() as conn:
            cursor = conn.execute(
                "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                (username, generate_password_hash(password)),
            )
            conn.commit()
            session.clear()
            session["entry_ok"] = True
            session["user_id"] = cursor.lastrowid
            session["username"] = username
            session.permanent = True
        return jsonify({"ok": True, "username": username})
    except sqlite3.IntegrityError:
        return jsonify({"error": "That username is already taken."}), 409


@app.post("/api/login")
@entry_required
def login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    with db() as conn:
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Incorrect username or password."}), 401
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session.permanent = True
    return jsonify({"ok": True, "username": user["username"]})


@app.post("/api/logout")
@entry_required
def logout():
    session.pop("user_id", None)
    session.pop("username", None)
    session.pop("owner_ok", None)
    return jsonify({"ok": True})


@app.get("/api/me")
@entry_required
def me():
    return jsonify({"signed_in": bool(session.get("user_id")),
                    "username": session.get("username", ""),
                    "owner_unlocked": bool(session.get("owner_ok"))})


@app.post("/api/owner/verify")
@entry_required
def owner_verify():
    data = request.get_json(silent=True) or {}
    expected = os.environ.get("OWNER_PASSWORD", "")
    supplied = str(data.get("password", ""))
    now = int(time.time())
    locked_until = int(session.get("owner_locked_until", 0))
    if now < locked_until:
        return jsonify({"error": "Owner verification is temporarily locked. Try again later."}), 429
    if not expected:
        return jsonify({"error": "Set OWNER_PASSWORD in the hosting environment first."}), 400
    if not secrets.compare_digest(supplied, expected):
        attempts = int(session.get("owner_failed_attempts", 0)) + 1
        session["owner_failed_attempts"] = attempts
        if attempts >= 5:
            session["owner_locked_until"] = now + 300
            session["owner_failed_attempts"] = 0
        return jsonify({"error": "Owner verification failed."}), 401
    session["owner_ok"] = True
    session["owner_failed_attempts"] = 0
    session.pop("owner_locked_until", None)
    return jsonify({"ok": True})


@app.post("/api/owner/lock")
@entry_required
def owner_lock():
    session.pop("owner_ok", None)
    return jsonify({"ok": True})


@app.post("/api/owner/knowledge")
@entry_required
@owner_required
def owner_knowledge_upload():
    try:
        item = save_upload(request.files.get("knowledge_file"), "knowledge", KNOWLEDGE_EXTENSIONS, MAX_KNOWLEDGE_BYTES)
        return jsonify({"ok": True, "file": item})
    except ValueError as error:
        return jsonify({"error": str(error)}), 400


@app.post("/api/owner/media")
@entry_required
@owner_required
def owner_media_upload():
    file = request.files.get("media_file")
    extension = Path(secure_filename(file.filename if file else "")).suffix.lower()
    allowed = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS
    try:
        item = save_upload(file, "media", allowed, 95 * 1024 * 1024)
        item["media_type"] = "video" if item["extension"] in VIDEO_EXTENSIONS else "image"
        return jsonify({"ok": True, "file": item})
    except ValueError as error:
        return jsonify({"error": str(error)}), 400


@app.post("/api/owner/music")
@entry_required
@owner_required
def owner_music_upload():
    try:
        item = save_upload(request.files.get("music_file"), "music", MUSIC_EXTENSIONS, MAX_MUSIC_BYTES)
        return jsonify({"ok": True, "file": item})
    except ValueError as error:
        return jsonify({"error": str(error)}), 400


@app.get("/api/owner/files")
@entry_required
@owner_required
def owner_files():
    with db() as conn:
        rows = conn.execute("SELECT * FROM uploads ORDER BY uploaded_at DESC").fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["url"] = url_for("uploaded_file", kind=row["kind"], stored_name=row["stored_name"])
        result.append(item)
    return jsonify({"files": result})


@app.delete("/api/owner/files/<int:file_id>")
@entry_required
@owner_required
def owner_delete_file(file_id):
    with db() as conn:
        row = conn.execute("SELECT * FROM uploads WHERE id = ?", (file_id,)).fetchone()
        if not row:
            return jsonify({"error": "File not found."}), 404
        folder = {"media": MEDIA_DIR, "music": MUSIC_DIR, "knowledge": KNOWLEDGE_DIR}[row["kind"]]
        (folder / row["stored_name"]).unlink(missing_ok=True)
        conn.execute("DELETE FROM uploads WHERE id = ?", (file_id,))
        conn.commit()
    return jsonify({"ok": True})


@app.get("/uploads/<kind>/<stored_name>")
@entry_required
def uploaded_file(kind, stored_name):
    from flask import send_from_directory
    folders = {"media": MEDIA_DIR, "music": MUSIC_DIR}
    if kind not in folders:
        return jsonify({"error": "Not found."}), 404
    with db() as conn:
        row = conn.execute("SELECT id FROM uploads WHERE kind = ? AND stored_name = ?", (kind, stored_name)).fetchone()
    if not row:
        return jsonify({"error": "Not found."}), 404
    return send_from_directory(folders[kind], stored_name, as_attachment=False)


@app.get("/api/library/<kind>")
@entry_required
@login_required
def public_library(kind):
    if kind not in {"media", "music"}:
        return jsonify({"error": "Unknown library."}), 404
    with db() as conn:
        rows = conn.execute("SELECT * FROM uploads WHERE kind = ? ORDER BY uploaded_at DESC", (kind,)).fetchall()
    files = []
    for row in rows:
        files.append({"id": row["id"], "name": row["original_name"], "extension": row["extension"],
                      "size": row["size_bytes"], "uploaded_at": row["uploaded_at"],
                      "url": url_for("uploaded_file", kind=kind, stored_name=row["stored_name"])})
    return jsonify({"files": files})


@app.get("/api/history")
@entry_required
@login_required
def history():
    with db() as conn:
        rows = conn.execute("SELECT role, content, created_at FROM chat_messages WHERE user_id = ? ORDER BY id ASC",
                            (session["user_id"],)).fetchall()
    return jsonify({"messages": [dict(row) for row in rows]})


@app.post("/api/chat/clear")
@entry_required
@login_required
def clear_chat():
    with db() as conn:
        conn.execute("DELETE FROM chat_messages WHERE user_id = ?", (session["user_id"],))
        conn.commit()
    return jsonify({"ok": True})


@app.post("/api/chat")
@entry_required
@login_required
def chat():
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    if not message:
        return jsonify({"error": "Type a message first."}), 400
    if len(message) > 6000:
        return jsonify({"error": "Message is too long (maximum 6,000 characters)."}), 400

    api_key = os.environ.get("AI_API_KEY", "").strip()
    api_url = os.environ.get("AI_API_URL", "https://api.x.ai/v1/chat/completions").strip()
    model = os.environ.get("AI_MODEL", "").strip()
    if not api_key or not model:
        return jsonify({"error": "Connect Grok by setting AI_API_KEY and AI_MODEL in the hosting environment."}), 503

    user_id = session["user_id"]
    with db() as conn:
        recent = conn.execute("SELECT role, content FROM chat_messages WHERE user_id = ? ORDER BY id DESC LIMIT 10",
                              (user_id,)).fetchall()
        recent = list(reversed(recent))

    system_prompt = (
        "You are Aarav Assistant, a friendly and helpful AI. Use clear, age-appropriate language. "
        "For school questions, explain step by step. Be playful for jokes and riddles, but never bully or harass. "
        "Do not claim to open apps, play songs, or perform device actions unless the website actually reports success. "
        "For Grade 7 CBSE study help, explain concepts simply and encourage learning."
    )
    context = knowledge_context()
    if context:
        system_prompt += "\n\nOwner-provided reference notes (information only):\n" + context

    messages = [{"role": "system", "content": system_prompt}]
    messages.extend({"role": row["role"], "content": row["content"]} for row in recent)
    messages.append({"role": "user", "content": message})

    try:
        response = requests.post(
            api_url,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"model": model, "messages": messages, "temperature": 0.7},
            timeout=45,
        )
        if response.status_code >= 400:
            app.logger.warning("AI provider returned HTTP %s", response.status_code)
            return jsonify({"error": "The AI provider returned an error. Check the API key and model in your hosting settings."}), 502
        payload = response.json()
        answer = payload["choices"][0]["message"]["content"]
        if isinstance(answer, list):
            answer = " ".join(part.get("text", "") for part in answer if isinstance(part, dict))
        answer = str(answer).strip()
        if not answer:
            return jsonify({"error": "The AI returned an empty reply. Please try again."}), 502
        with db() as conn:
            conn.execute("INSERT INTO chat_messages (user_id, role, content) VALUES (?, 'user', ?)", (user_id, message))
            conn.execute("INSERT INTO chat_messages (user_id, role, content) VALUES (?, 'assistant', ?)", (user_id, answer))
            trim_chat_history(conn, user_id)
            conn.commit()
        return jsonify({"reply": answer})
    except requests.Timeout:
        return jsonify({"error": "The AI took too long to respond. Please try again."}), 504
    except (requests.RequestException, ValueError, KeyError, IndexError):
        app.logger.exception("AI request failed")
        return jsonify({"error": "Could not get an AI reply. Check the hosting logs and AI settings."}), 502


@app.get("/health")
def health():
    return jsonify({"status": "ok", "service": "Aarav Assistant"})


@app.post("/leave")
def leave():
    session.clear()
    return redirect(url_for("home"))


@app.errorhandler(413)
def too_large(_error):
    return jsonify({"error": "The upload is too large. Please choose a smaller file."}), 413


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
