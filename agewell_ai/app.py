import os
import uuid
from datetime import datetime
from functools import wraps
from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
    jsonify,
    send_from_directory,
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from config import Config, allowed_file
from database import get_db_connection, init_db
import gemini_service

app = Flask(__name__)
app.config.from_object(Config)

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
init_db()


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue / தயவுசெய்து உள்நுழையவும்.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated_function


def save_uploaded_image(file_storage) -> str:
    if not file_storage or not file_storage.filename:
        return ""
    if not allowed_file(file_storage.filename):
        return ""
    safe_name = secure_filename(file_storage.filename)
    unique_name = f"{uuid.uuid4().hex}_{safe_name}"
    save_path = os.path.join(app.config["UPLOAD_FOLDER"], unique_name)
    file_storage.save(save_path)
    return unique_name


@app.route("/uploads/<filename>")
@login_required
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


@app.route("/")
def index():
    if "user_id" not in session:
        return redirect(url_for("login"))
    conn = get_db_connection()
    user = conn.execute(
        "SELECT id, full_name, preferred_language FROM users WHERE id = ?",
        (session["user_id"],),
    ).fetchone()
    upcoming_reminders = conn.execute(
        "SELECT * FROM reminders WHERE user_id = ? AND is_completed = 0 ORDER BY reminder_date ASC, reminder_time ASC LIMIT 5",
        (session["user_id"],),
    ).fetchall()
    upcoming_count = conn.execute(
        "SELECT COUNT(*) AS cnt FROM reminders WHERE user_id = ? AND is_completed = 0",
        (session["user_id"],),
    ).fetchone()["cnt"]
    conn.close()
    return render_template(
        "index.html",
        user=user,
        upcoming_count=upcoming_count,
        upcoming_reminders=upcoming_reminders,
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        age = request.form.get("age", type=int)
        preferred_language = request.form.get("preferred_language", "ta")
        interests = request.form.get("interests", "").strip()
        trusted_contact_name = request.form.get("trusted_contact_name", "").strip()
        trusted_contact_phone = request.form.get("trusted_contact_phone", "").strip()

        if not full_name or not email or not password:
            flash("All required fields must be filled.", "danger")
            return render_template("register.html")

        password_hash = generate_password_hash(password)
        conn = get_db_connection()
        try:
            cursor = conn.execute(
                "INSERT INTO users (full_name, email, password_hash, age, preferred_language, interests, trusted_contact_name, trusted_contact_phone) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (full_name, email, password_hash, age, preferred_language, interests, trusted_contact_name, trusted_contact_phone),
            )
            conn.commit()
            session["user_id"] = cursor.lastrowid
            session["user_name"] = full_name
            session["chat_session_id"] = uuid.uuid4().hex
            flash("Welcome to AgeWell AI! / நல்வரவு!", "success")
            return redirect(url_for("index"))
        except Exception:
            flash("An account with this email already exists.", "danger")
        finally:
            conn.close()

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        conn = get_db_connection()
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["user_name"] = user["full_name"]
            session["chat_session_id"] = uuid.uuid4().hex
            return redirect(url_for("index"))
        else:
            flash("Invalid email or password.", "danger")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out safely.", "info")
    return redirect(url_for("login"))


@app.route("/companion")
@login_required
def companion():
    if "chat_session_id" not in session:
        session["chat_session_id"] = uuid.uuid4().hex
    conn = get_db_connection()
    messages = conn.execute(
        "SELECT role, message, created_at FROM chat_history WHERE user_id = ? AND session_id = ? ORDER BY id ASC",
        (session["user_id"], session["chat_session_id"]),
    ).fetchall()
    conn.close()
    return render_template("companion.html", messages=messages)


@app.route("/api/companion/chat", methods=["POST"])
@login_required
def api_companion_chat():
    data = request.get_json(silent=True) or {}
    user_message = (data.get("message") or "").strip()
    if not user_message:
        return jsonify({"error": "Message cannot be empty."}), 400

    chat_sid = session.setdefault("chat_session_id", uuid.uuid4().hex)
    conn = get_db_connection()
    history_rows = conn.execute(
        "SELECT role, message FROM chat_history WHERE user_id = ? AND session_id = ? ORDER BY id ASC",
        (session["user_id"], chat_sid),
    ).fetchall()

    reply = gemini_service.companion_chat(user_message, history_rows)

    conn.execute(
        "INSERT INTO chat_history (user_id, session_id, role, message) VALUES (?, ?, 'user', ?)",
        (session["user_id"], chat_sid, user_message),
    )
    conn.execute(
        "INSERT INTO chat_history (user_id, session_id, role, message) VALUES (?, ?, 'model', ?)",
        (session["user_id"], chat_sid, reply),
    )
    conn.commit()
    conn.close()
    return jsonify({"reply": reply})


@app.route("/reminders", methods=["GET", "POST"])
@login_required
def reminders():
    conn = get_db_connection()
    if request.method == "POST":
        action = request.form.get("action", "manual")
        if action == "natural":
            natural_text = request.form.get("natural_text", "").strip()
            if natural_text:
                parsed = gemini_service.parse_reminder_text(natural_text)
                conn.execute(
                    "INSERT INTO reminders (user_id, title, category, reminder_date, reminder_time, notes) VALUES (?, ?, ?, ?, ?, ?)",
                    (session["user_id"], parsed["title"], parsed["category"], parsed["reminder_date"], parsed["reminder_time"], parsed["notes"]),
                )
                conn.commit()
                flash(f"Reminder added: {parsed['title']} at {parsed['reminder_time']}", "success")
        else:
            title = request.form.get("title", "").strip()
            category = request.form.get("category", "general")
            reminder_date = request.form.get("reminder_date") or datetime.now().strftime("%Y-%m-%d")
            reminder_time = request.form.get("reminder_time") or "09:00"
            notes = request.form.get("notes", "").strip()
            if title:
                conn.execute(
                    "INSERT INTO reminders (user_id, title, category, reminder_date, reminder_time, notes) VALUES (?, ?, ?, ?, ?, ?)",
                    (session["user_id"], title, category, reminder_date, reminder_time, notes),
                )
                conn.commit()
                flash("Reminder saved successfully!", "success")

    items = conn.execute(
        "SELECT * FROM reminders WHERE user_id = ? ORDER BY is_completed ASC, reminder_date ASC, reminder_time ASC",
        (session["user_id"],),
    ).fetchall()
    conn.close()
    return render_template("reminders.html", reminders=items, today=datetime.now().strftime("%Y-%m-%d"))


@app.route("/reminders/<int:reminder_id>/toggle", methods=["POST"])
@login_required
def toggle_reminder(reminder_id):
    conn = get_db_connection()
    conn.execute(
        "UPDATE reminders SET is_completed = CASE WHEN is_completed = 1 THEN 0 ELSE 1 END WHERE id = ? AND user_id = ?",
        (reminder_id, session["user_id"]),
    )
    conn.commit()
    conn.close()
    return redirect(url_for("reminders"))


@app.route("/reminders/<int:reminder_id>/delete", methods=["POST"])
@login_required
def delete_reminder(reminder_id):
    conn = get_db_connection()
    conn.execute("DELETE FROM reminders WHERE id = ? AND user_id = ?", (reminder_id, session["user_id"]))
    conn.commit()
    conn.close()
    flash("Reminder deleted.", "info")
    return redirect(url_for("reminders"))


@app.route("/api/reminders/due")
@login_required
def api_reminders_due():
    now = datetime.now()
    db = get_db_connection()
    rows = db.execute(
        "SELECT * FROM reminders WHERE user_id=? AND is_completed=0 AND reminder_date=? AND reminder_time<=? AND reminder_time>=?",
        (session["user_id"], now.strftime("%Y-%m-%d"), now.strftime("%H:%M"),
         (now.replace(minute=max(0, now.minute-1))).strftime("%H:%M"))).fetchall()
    db.close()
    return jsonify({"due": [{"id": r["id"], "title": r["title"]} for r in rows]})


@app.route("/api/reminders/voice-delete", methods=["POST"])
@login_required
def api_reminders_voice_delete():
    db = get_db_connection()
    row = db.execute(
        "SELECT * FROM reminders WHERE user_id=? AND is_completed=0 ORDER BY reminder_date, reminder_time LIMIT 1",
        (session["user_id"],)).fetchone()
    if not row:
        db.close(); return jsonify({"message": "Delete panna reminder illa maa/paa."})
    db.execute("DELETE FROM reminders WHERE id=? AND user_id=?", (row["id"], session["user_id"]))
    db.commit(); db.close()
    return jsonify({"message": f"Sari maa/paa, '{row['title']}' reminder mudinchu, delete panniten."})


@app.route("/guidance", methods=["GET", "POST"])
@login_required
def guidance():
    conn = get_db_connection()
    if request.method == "POST":
        action = request.form.get("action", "start")
        filename = save_uploaded_image(request.files.get("photo"))
        if not filename:
            flash("Please upload a valid image (PNG, JPG, JPEG, WEBP).", "danger")
        else:
            full_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
            if action == "next":
                session_id = request.form.get("session_id", type=int)
                active = conn.execute(
                    "SELECT * FROM guidance_sessions WHERE id = ? AND user_id = ?",
                    (session_id, session["user_id"]),
                ).fetchone()
                if active:
                    next_step = active["current_step"] + 1
                    instruction = gemini_service.analyze_guidance_step(
                        full_path, active["goal"], next_step, active["last_ai_instruction"]
                    )
                    conn.execute(
                        "UPDATE guidance_sessions SET current_step = ?, last_image_path = ?, last_ai_instruction = ? WHERE id = ? AND user_id = ?",
                        (next_step, filename, instruction, session_id, session["user_id"]),
                    )
                    conn.commit()
            else:
                goal = request.form.get("goal", "").strip() or "Help me understand this photo"
                instruction = gemini_service.analyze_guidance_step(full_path, goal, 1)
                conn.execute(
                    "INSERT INTO guidance_sessions (user_id, goal, current_step, last_image_path, last_ai_instruction) VALUES (?, ?, 1, ?, ?)",
                    (session["user_id"], goal, filename, instruction),
                )
                conn.commit()

    sessions = conn.execute(
        "SELECT * FROM guidance_sessions WHERE user_id = ? ORDER BY id DESC LIMIT 5",
        (session["user_id"],),
    ).fetchall()
    conn.close()
    return render_template("guidance.html", sessions=sessions)


@app.route("/api/guide", methods=["POST"])
@login_required
def api_guide():
    goal = request.form.get("goal", "").strip()
    photo = request.files.get("photo")
    if not photo or not goal:
        return jsonify({"instruction": "மன்னிக்கவும் மா/பா, photo eduthu, ena seiyanum nu sollunga."})
    filename = save_uploaded_image(photo)
    instruction = gemini_service.guide_all_steps(os.path.join(app.config["UPLOAD_FOLDER"], filename), goal)
    return jsonify({"instruction": instruction})


@app.route("/api/transcribe", methods=["POST"])
@login_required
def api_transcribe():
    audio = request.files.get("audio")
    if not audio:
        return jsonify({"text": ""})
    ext = audio.filename.rsplit(".", 1)[-1].lower() if "." in audio.filename else "webm"
    filename = f"voice_{uuid.uuid4().hex}.{ext}"
    audio.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
    text = gemini_service.transcribe_audio(os.path.join(app.config["UPLOAD_FOLDER"], filename))
    return jsonify({"text": text})


@app.route("/scam-check", methods=["GET", "POST"])
@login_required
def scam_check():
    result = None
    conn = get_db_connection()
    if request.method == "POST":
        input_type = request.form.get("input_type", "sms")
        text_content = request.form.get("content", "").strip()
        filename = save_uploaded_image(request.files.get("screenshot"))
        image_path = os.path.join(app.config["UPLOAD_FOLDER"], filename) if filename else ""

        if not text_content and not image_path:
            flash("Please paste a message or upload a screenshot.", "warning")
        else:
            result = gemini_service.analyze_scam(text_content, image_path)
            explanation_combined = f"{result['reasons_ta']} | பாதுகாப்பு: {result['actions_ta']}"
            conn.execute(
                "INSERT INTO scam_logs (user_id, input_type, content_snippet, risk_level, explanation_ta) VALUES (?, ?, ?, ?, ?)",
                (
                    session["user_id"],
                    input_type,
                    (text_content[:120] if text_content else f"Screenshot: {filename}"),
                    result["risk_level"],
                    explanation_combined,
                ),
            )
            conn.commit()

    history = conn.execute(
        "SELECT * FROM scam_logs WHERE user_id = ? ORDER BY id DESC LIMIT 6",
        (session["user_id"],),
    ).fetchall()
    conn.close()
    return render_template("scam_check.html", result=result, history=history)


@app.route("/wellbeing", methods=["GET", "POST"])
@login_required
def wellbeing():
    conn = get_db_connection()
    user = conn.execute(
        "SELECT trusted_contact_name, trusted_contact_phone FROM users WHERE id = ?",
        (session["user_id"],),
    ).fetchone()
    latest_reply = None

    if request.method == "POST":
        mood = request.form.get("mood", "Happy")
        note = request.form.get("note", "").strip()
        contact_str = ""
        if user and user["trusted_contact_name"]:
            contact_str = f"{user['trusted_contact_name']} ({user['trusted_contact_phone']})"
        latest_reply = gemini_service.wellbeing_support(mood, note, contact_str)
        conn.execute(
            "INSERT INTO mood_logs (user_id, mood, note, ai_support_reply) VALUES (?, ?, ?, ?)",
            (session["user_id"], mood, note, latest_reply),
        )
        conn.commit()

    logs = conn.execute(
        "SELECT * FROM mood_logs WHERE user_id = ? ORDER BY id DESC LIMIT 8",
        (session["user_id"],),
    ).fetchall()
    conn.close()
    return render_template("wellbeing.html", logs=logs, latest_reply=latest_reply, user=user)


@app.route("/friends", methods=["GET", "POST"])
@login_required
def friends():
    conn = get_db_connection()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "update_profile":
            age = request.form.get("age", type=int)
            interests = request.form.get("interests", "").strip()
            bio = request.form.get("bio", "").strip()
            preferred_language = request.form.get("preferred_language", "ta")
            conn.execute(
                "UPDATE users SET age = ?, interests = ?, bio = ?, preferred_language = ? WHERE id = ?",
                (age, interests, bio, preferred_language, session["user_id"]),
            )
            conn.commit()
            flash("Profile updated!", "success")
        elif action == "connect":
            receiver_id = request.form.get("receiver_id", type=int)
            if receiver_id and receiver_id != session["user_id"]:
                try:
                    conn.execute(
                        "INSERT INTO friend_connections (requester_id, receiver_id, status) VALUES (?, ?, 'pending')",
                        (session["user_id"], receiver_id),
                    )
                    conn.commit()
                    flash("Friend request sent!", "success")
                except Exception:
                    flash("Connection request already exists.", "info")
        elif action == "accept":
            conn_id = request.form.get("connection_id", type=int)
            conn.execute(
                "UPDATE friend_connections SET status = 'accepted' WHERE id = ? AND receiver_id = ?",
                (conn_id, session["user_id"]),
            )
            conn.commit()
            flash("Friend request accepted!", "success")

    me = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    others = conn.execute(
        "SELECT id, full_name, age, preferred_language, interests, bio FROM users WHERE id != ?",
        (session["user_id"],),
    ).fetchall()
    incoming = conn.execute(
        "SELECT fc.id, u.full_name, u.age, u.interests FROM friend_connections fc JOIN users u ON u.id = fc.requester_id WHERE fc.receiver_id = ? AND fc.status = 'pending'",
        (session["user_id"],),
    ).fetchall()
    accepted = conn.execute(
        "SELECT u.full_name, u.age, u.interests FROM friend_connections fc JOIN users u ON u.id = CASE WHEN fc.requester_id = ? THEN fc.receiver_id ELSE fc.requester_id END WHERE (fc.requester_id = ? OR fc.receiver_id = ?) AND fc.status = 'accepted'",
        (session["user_id"], session["user_id"], session["user_id"]),
    ).fetchall()
    conn.close()
    return render_template("friends.html", me=me, others=others, incoming=incoming, accepted=accepted)


@app.route("/health")
def health():
    return jsonify({"status": "ok", "app": "AgeWell AI"})


if __name__ == "__main__":
    app.run(debug=True, port=5000)
