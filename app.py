
import hashlib
import os
import sqlite3
import secrets
import hmac
import re
from datetime import datetime, date, timedelta, timezone
from functools import wraps

from flask import (
    Flask, g, jsonify, render_template, request,
    session, redirect, url_for
)
from werkzeug.security import generate_password_hash, check_password_hash
from twilio.rest import Client
from twilio.twiml.voice_response import VoiceResponse


BASE_DIR = os.path.abspath(os.path.dirname(__file__))

DATABASE = os.environ.get(
    "DATABASE_PATH",
    os.path.join(BASE_DIR, "data", "roz_saathi.db")
)


def load_secret_key():
    """Use a persistent local secret key for Flask sessions."""
    env_key = os.environ.get("SECRET_KEY")

    if env_key:
        return env_key

    data_dir = os.path.join(BASE_DIR, "data")
    os.makedirs(data_dir, exist_ok=True)

    secret_path = os.path.join(data_dir, "session_secret.key")

    if os.path.exists(secret_path):
        with open(secret_path, "r", encoding="utf-8") as file:
            return file.read().strip()

    key = secrets.token_hex(32)

    try:
        with open(secret_path, "x", encoding="utf-8") as file:
            file.write(key)
        os.chmod(secret_path, 0o600)
    except FileExistsError:
        with open(secret_path, "r", encoding="utf-8") as file:
            key = file.read().strip()

    return key


app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False
app.secret_key = load_secret_key()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Enable secure cookies when deployed over HTTPS.
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("COOKIE_SECURE", "0") == "1"
)
app.config["PERMANENT_SESSION_LIFETIME"] = 60 * 60 * 24 * 7


def get_db():
    if "db" not in g:
        os.makedirs(os.path.dirname(DATABASE), exist_ok=True)
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")

    return g.db


@app.teardown_appcontext
def close_db(_error):
    db = g.pop("db", None)

    if db is not None:
        db.close()


def init_db():
    db = get_db()

    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS people (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            relationship TEXT NOT NULL DEFAULT 'Parent',
            phone TEXT NOT NULL DEFAULT 'Not provided',
            language TEXT NOT NULL DEFAULT 'hi-IN',
            morning_time TEXT NOT NULL DEFAULT '08:00',
            evening_time TEXT NOT NULL DEFAULT '20:00',
            created_at TEXT NOT NULL,
            deleted_at TEXT,
            user_id INTEGER REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS checkins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id INTEGER NOT NULL,
            meal TEXT NOT NULL DEFAULT 'not_asked',
            medicine TEXT NOT NULL DEFAULT 'not_asked',
            wellbeing TEXT NOT NULL DEFAULT 'not_asked',
            status TEXT NOT NULL DEFAULT 'completed',
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY(person_id) REFERENCES people(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id INTEGER NOT NULL,
            label TEXT NOT NULL,
            time TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY(person_id) REFERENCES people(id) ON DELETE CASCADE
        );

            CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            expires_at TEXT NOT NULL,
            used_at TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS alert_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    checkin_id INTEGER NOT NULL,
    alert_type TEXT NOT NULL,
    reviewed_at TEXT NOT NULL,
    UNIQUE(user_id, checkin_id, alert_type),
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY(checkin_id) REFERENCES checkins(id) ON DELETE CASCADE
);
    """)

    # Migrate older databases without deleting existing records.
    columns = {
        row["name"]
        for row in db.execute(
            "PRAGMA table_info(people)"
        ).fetchall()
    }

    if "deleted_at" not in columns:
        db.execute(
            "ALTER TABLE people ADD COLUMN deleted_at TEXT"
        )

    if "user_id" not in columns:
        db.execute(
            "ALTER TABLE people ADD COLUMN user_id INTEGER REFERENCES users(id)"
        )

    # Add sample data only when the database has no family members.
    count = db.execute(
        "SELECT COUNT(*) FROM people"
    ).fetchone()[0]

    if count == 0:
        now = datetime.now().isoformat(timespec="seconds")

        cursor = db.execute(
            """INSERT INTO people
               (name, relationship, phone, language,
                morning_time, evening_time, created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (
                "Savitri Sharma",
                "Mother",
                "+91 98XXX 12XXX",
                "hi-IN",
                "08:00",
                "20:00",
                now
            )
        )

        person_id = cursor.lastrowid

        db.executemany(
            """INSERT INTO reminders
               (person_id, label, time)
               VALUES(?,?,?)""",
            [
                (person_id, "Breakfast check-in", "08:00"),
                (person_id, "Evening wellbeing", "20:00")
            ]
        )

        db.execute(
            """INSERT INTO checkins
               (person_id, meal, medicine, wellbeing,
                status, note, created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (
                person_id,
                "yes",
                "yes",
                "good",
                "completed",
                "Seed example — replace with a real check-in.",
                now
            )
        )

    db.commit()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)

    return session["csrf_token"]


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


def valid_csrf_token():
    submitted = (
        request.form.get("csrf_token", "")
        or request.headers.get("X-CSRF-Token", "")
    )
    saved = session.get("csrf_token", "")

    return bool(
        submitted
        and saved
        and hmac.compare_digest(submitted, saved)
    )


def get_current_user():
    if "current_user" not in g:
        user_id = session.get("user_id")

        if user_id is None:
            g.current_user = None
        else:
            g.current_user = get_db().execute(
                "SELECT id, name, email FROM users WHERE id=?",
                (user_id,)
            ).fetchone()

    return g.current_user


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if get_current_user() is None:
            session.clear()

            if request.path.startswith("/api/"):
                return jsonify({
                    "error": "Please log in to continue."
                }), 401

            return redirect(url_for("login"))

        return view(*args, **kwargs)

    return wrapped_view


def serialize_person(row):
    return {
        key: row[key]
        for key in row.keys()
    }


# -------------------------
# REGISTRATION
# -------------------------

@app.route("/register", methods=["GET", "POST"])
def register():
    init_db()

    if get_current_user() is not None:
        return redirect(url_for("index"))

    if request.method == "GET":
        return render_template("register.html")

    if not valid_csrf_token():
        return render_template(
            "register.html",
            error="Your form session expired. Please try again."
        ), 400

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not name or len(name) > 80:
        return render_template(
            "register.html",
            error="Please enter a name of up to 80 characters."
        ), 400

    if len(email) > 254 or not re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+", email
    ):
        return render_template(
            "register.html",
            error="Please enter a valid email address."
        ), 400

    if len(password) < 12:
        return render_template(
            "register.html",
            error="Your password must contain at least 12 characters."
        ), 400

    if len(password) > 256:
        return render_template(
            "register.html",
            error="Your password is too long."
        ), 400

    if password != confirm_password:
        return render_template(
            "register.html",
            error="The passwords do not match."
        ), 400

    db = get_db()

    try:
        # Lock the database while deciding which account is first.
        db.execute("BEGIN IMMEDIATE")

        user_count = db.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0]

        cursor = db.execute(
            """INSERT INTO users
               (name, email, password_hash, created_at)
               VALUES(?,?,?,?)""",
            (
                name,
                email,
                generate_password_hash(password, method="pbkdf2:sha256"),
                datetime.now().isoformat(timespec="seconds")
            )
        )

        new_user_id = cursor.lastrowid

        # Only the very first account can claim old unowned records.
        if user_count == 0:
            db.execute(
                """UPDATE people
                   SET user_id=?
                   WHERE user_id IS NULL""",
                (new_user_id,)
            )

        db.commit()

    except sqlite3.IntegrityError:
        db.rollback()

        return render_template(
            "register.html",
            error="An account with this email already exists."
        ), 409

    except Exception:
        db.rollback()
        raise

    session.clear()
    session["user_id"] = new_user_id
    session.permanent = True

    return redirect(url_for("index"))


# -------------------------
# LOGIN
# -------------------------

@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        if not valid_csrf_token():
            return "Invalid security token. Please refresh and try again.", 400

        email = request.form.get("email", "").strip().lower()

        user = get_db().execute(
            "SELECT id, email FROM users WHERE email=?",
            (email,)
        ).fetchone()

        # Always show the same response, whether the email exists or not.
        message = (
            "If an account exists with that email, "
            "password reset instructions will be provided."
        )

        if user:
            token = secrets.token_urlsafe(32)
            token_hash = hashlib.sha256(token.encode()).hexdigest()

            now = datetime.now(timezone.utc)
            expires = now + timedelta(minutes=30)

            db = get_db()

            db.execute(
                """UPDATE password_reset_tokens
                   SET used_at=?
                   WHERE user_id=? AND used_at IS NULL""",
                (now.isoformat(), user["id"])
            )

            db.execute(
                """INSERT INTO password_reset_tokens
                   (user_id, token_hash, expires_at, created_at)
                   VALUES (?, ?, ?, ?)""",
                (
                    user["id"],
                    token_hash,
                    expires.isoformat(),
                    now.isoformat()
                )
            )

            db.commit()

            reset_url = url_for(
                "reset_password",
                token=token,
                _external=True
            )

            if app.debug:
                print("\nPASSWORD RESET LINK (LOCAL TESTING ONLY):")
                print(reset_url)
                print()

        return render_template(
            "forgot_password.html",
            message=message
        )

    return render_template("forgot_password.html")

@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    token_hash = hashlib.sha256(token.encode()).hexdigest()

    reset_record = get_db().execute(
        """SELECT * FROM password_reset_tokens
           WHERE token_hash=? AND used_at IS NULL""",
        (token_hash,)
    ).fetchone()

    if not reset_record:
        return "This password reset link is invalid or has already been used.", 400

    expires_at = datetime.fromisoformat(reset_record["expires_at"])

    if datetime.now(timezone.utc) >= expires_at:
        return "This password reset link has expired. Please request a new one.", 400

    if request.method == "POST":
        if not valid_csrf_token():
            return "Invalid security token. Please refresh and try again.", 400

        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if len(password) < 12 or len(password) > 256:
            return render_template(
                "reset_password.html",
                error="Password must be between 12 and 256 characters.",
                token=token
            ), 400

        if password != confirm_password:
            return render_template(
                "reset_password.html",
                error="The passwords do not match.",
                token=token
            ), 400

        db = get_db()
        now = datetime.now(timezone.utc).isoformat()

        db.execute(
            "UPDATE users SET password_hash=? WHERE id=?",
            (
                generate_password_hash(password, method="pbkdf2:sha256"),
                reset_record["user_id"]
            )
        )

        db.execute(
            """UPDATE password_reset_tokens
               SET used_at=?
               WHERE id=? AND used_at IS NULL""",
            (now, reset_record["id"])
        )

        db.commit()

        return redirect(url_for("login"))

    return render_template("reset_password.html", token=token)

@app.route("/login", methods=["GET", "POST"])
def login():
    init_db()

    if get_current_user() is not None:
        return redirect(url_for("index"))

    if request.method == "GET":
        return render_template("login.html")

    if not valid_csrf_token():
        return render_template(
            "login.html",
            error="Your form session expired. Please try again."
        ), 400

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    user = get_db().execute(
        "SELECT * FROM users WHERE email=?",
        (email,)
    ).fetchone()

    if user is None or not check_password_hash(
        user["password_hash"], password
    ):
        return render_template(
            "login.html",
            error="Incorrect email or password."
        ), 401

    session.clear()
    session["user_id"] = user["id"]
    session.permanent = True

    return redirect(url_for("index"))

# -------------------------
# -------------------------
# CHANGE PASSWORD
# -------------------------

@app.post("/account/change-password")
@login_required
def change_password():
    if not valid_csrf_token():
        return "Invalid security token. Please refresh and try again.", 400

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    user_id = get_current_user()["id"]

    user = get_db().execute(
        "SELECT password_hash FROM users WHERE id=?",
        (user_id,)
    ).fetchone()

    if not check_password_hash(user["password_hash"], current_password):
        return render_template(
            "account.html",
            error="Your current password is incorrect."
        ), 400

    if len(new_password) < 12 or len(new_password) > 256:
        return render_template(
            "account.html",
            error="Your new password must be between 12 and 256 characters."
        ), 400

    if new_password != confirm_password:
        return render_template(
            "account.html",
            error="Your new passwords do not match."
        ), 400

    password_hash = generate_password_hash(
        new_password,
        method="pbkdf2:sha256"
    )

    db = get_db()
    db.execute(
        "UPDATE users SET password_hash=? WHERE id=?",
        (password_hash, user_id)
    )
    db.commit()

    session.clear()

    return redirect(url_for("login"))
# -------------------------
# LOGOUT
# -------------------------

@app.post("/logout")
@login_required
def logout():
    if not valid_csrf_token():
        return "Invalid form session. Please try again.", 400

    session.clear()
    return redirect(url_for("login"))


# -------------------------
# DASHBOARD
# -------------------------

@app.route("/")
@login_required
def index():
    init_db()
    return render_template("index.html")


@app.route("/account")
@login_required
def account():
    return render_template("account.html")

@app.route("/account/profile", methods=["POST"])
@login_required
def update_profile():
    if not valid_csrf_token():
        return "Invalid security token. Please refresh and try again.", 400

    name = request.form.get("name", "").strip()

    if not name or len(name) > 80:
        return render_template(
            "account.html",
            error="Please enter a valid name (maximum 80 characters)."
        ), 400

    db = get_db()
    user_id = get_current_user()["id"]

    db.execute(
        "UPDATE users SET name = ? WHERE id = ?",
        (name, user_id)
    )
    db.commit()

    return redirect("/account?updated=1")

# -------------------------
# ALERTS PAGE
# -------------------------

@app.route("/alerts")
@login_required
def alerts():
    db = get_db()
    user_id = get_current_user()["id"]

    rows = db.execute(
        """
        SELECT
            c.id AS checkin_id,
            c.meal,
            c.medicine,
            c.wellbeing,
            c.status,
            c.note,
            c.created_at,
            p.name AS person_name
        FROM checkins c
        JOIN people p ON p.id = c.person_id
        WHERE p.user_id = ?
        ORDER BY c.created_at DESC
        LIMIT 200
        """,
        (user_id,)
    ).fetchall()

    alerts_list = []

    for row in rows:
        checks = [
            ("missed", row["status"] == "missed",
             "Missed check-in",
             "The scheduled check-in was marked as missed."),

            ("meal", row["meal"] == "no",
             "Meal not taken",
             "The person reported that they did not eat."),

            ("medicine", row["medicine"] == "no",
             "Medicine not taken",
             "The person reported that they did not take their medicine."),

            ("wellbeing", row["wellbeing"] == "not_good",
             "Wellbeing concern",
             "The person reported that they were not feeling well.")
        ]

        for alert_type, triggered, title, description in checks:
            if not triggered:
                continue

            review = db.execute(
                """
                SELECT reviewed_at
                FROM alert_reviews
                WHERE user_id = ?
                  AND checkin_id = ?
                  AND alert_type = ?
                """,
                (user_id, row["checkin_id"], alert_type)
            ).fetchone()

            alerts_list.append({
                "checkin_id": row["checkin_id"],
                "type": alert_type,
                "title": title,
                "description": description,
                "person_name": row["person_name"],
                "created_at": row["created_at"],
                "note": row["note"],
                "reviewed": review is not None
            })

    return render_template(
        "alerts.html",
        alerts=alerts_list
    )

@app.post("/alerts/<int:checkin_id>/<alert_type>/review")
@login_required
def review_alert(checkin_id, alert_type):
    allowed_types = {
        "missed",
        "meal",
        "medicine",
        "wellbeing"
    }

    if alert_type not in allowed_types:
        return "Invalid alert type.", 400

    if not valid_csrf_token():
        return "Invalid security token. Please refresh and try again.", 400

    db = get_db()
    user_id = get_current_user()["id"]

    checkin = db.execute(
        """
        SELECT c.id, c.meal, c.medicine, c.wellbeing, c.status
        FROM checkins c
        JOIN people p ON p.id = c.person_id
        WHERE c.id = ? AND p.user_id = ?
        """,
        (checkin_id, user_id)
    ).fetchone()

    if not checkin:
        return "Alert not found.", 404

    conditions = {
        "missed": checkin["status"] == "missed",
        "meal": checkin["meal"] == "no",
        "medicine": checkin["medicine"] == "no",
        "wellbeing": checkin["wellbeing"] == "not_good"
    }

    if not conditions[alert_type]:
        return "This alert is no longer active.", 400

    db.execute(
        """
        INSERT OR IGNORE INTO alert_reviews
        (user_id, checkin_id, alert_type, reviewed_at)
        VALUES (?, ?, ?, ?)
        """,
        (
            user_id,
            checkin_id,
            alert_type,
            datetime.now().isoformat(timespec="seconds")
        )
    )

    db.commit()

    return redirect(url_for("alerts"))

# -------------------------
# DASHBOARD SUMMARY API
# -------------------------

@app.get("/api/summary")
@login_required
def summary():
    db = get_db()
    user_id = get_current_user()["id"]

    people = db.execute(
        """SELECT * FROM people
           WHERE user_id=? AND deleted_at IS NULL
           ORDER BY name""",
        (user_id,)
    ).fetchall()

    results = []

    for person in people:
        latest = db.execute(
            """SELECT * FROM checkins
               WHERE person_id=?
               ORDER BY created_at DESC
               LIMIT 1""",
            (person["id"],)
        ).fetchone()

        total = db.execute(
            """SELECT COUNT(*) FROM checkins
               WHERE person_id=?
               AND date(created_at)=date('now','localtime')""",
            (person["id"],)
        ).fetchone()[0]

        item = serialize_person(person)
        item["latest_checkin"] = dict(latest) if latest else None
        item["today_count"] = total
        results.append(item)

    recent = db.execute(
        """SELECT c.*, p.name AS person_name
           FROM checkins c
           JOIN people p ON p.id=c.person_id
           WHERE p.user_id=?
           ORDER BY c.created_at DESC
           LIMIT 8""",
        (user_id,)
    ).fetchall()

    counts = {
        "people": len(people),

        "completed_today": db.execute(
            """SELECT COUNT(*) FROM checkins c
               JOIN people p ON p.id=c.person_id
               WHERE p.user_id=?
               AND date(c.created_at)=date('now','localtime')
               AND c.status='completed'""",
            (user_id,)
        ).fetchone()[0],

        "missed_today": db.execute(
            """SELECT COUNT(*) FROM checkins c
               JOIN people p ON p.id=c.person_id
               WHERE p.user_id=?
               AND date(c.created_at)=date('now','localtime')
               AND c.status='missed'""",
            (user_id,)
        ).fetchone()[0],

                "alerts": db.execute(
            """
            SELECT COUNT(*)
            FROM (
                SELECT c.id, 'missed' AS alert_type
                FROM checkins c
                JOIN people p ON p.id = c.person_id
                WHERE p.user_id = ? AND c.status = 'missed'

                UNION ALL

                SELECT c.id, 'meal' AS alert_type
                FROM checkins c
                JOIN people p ON p.id = c.person_id
                WHERE p.user_id = ? AND c.meal = 'no'

                UNION ALL

                SELECT c.id, 'medicine' AS alert_type
                FROM checkins c
                JOIN people p ON p.id = c.person_id
                WHERE p.user_id = ? AND c.medicine = 'no'

                UNION ALL

                SELECT c.id, 'wellbeing' AS alert_type
                FROM checkins c
                JOIN people p ON p.id = c.person_id
                WHERE p.user_id = ? AND c.wellbeing = 'not_good'
            ) AS active_alerts
            LEFT JOIN alert_reviews r
                ON r.user_id = ?
                AND r.checkin_id = active_alerts.id
                AND r.alert_type = active_alerts.alert_type
            WHERE r.id IS NULL
            """,
            (user_id, user_id, user_id, user_id, user_id)
        ).fetchone()[0]
    }

    return jsonify({
        "people": results,
        "recent": [dict(row) for row in recent],
        "counts": counts
    })


# -------------------------
# CREATE CHECK-IN
# -------------------------

@app.post("/api/checkins")
@login_required
def create_checkin():
    data = request.get_json(silent=True) or {}

    if not valid_csrf_token():
        return jsonify({"error": "Invalid security token. Please refresh the page."}), 403
    person_id = data.get("person_id")

    if not person_id:
        return jsonify({
            "error": "Choose a parent before saving."
        }), 400

    db = get_db()
    user_id = get_current_user()["id"]

    person = db.execute(
        """SELECT id FROM people
           WHERE id=? AND user_id=? AND deleted_at IS NULL""",
        (person_id, user_id)
    ).fetchone()

    if not person:
        return jsonify({
            "error": "That family member could not be found."
        }), 404

    allowed = {
        "meal": {"yes", "no", "not_asked"},
        "medicine": {"yes", "no", "not_asked"},
        "wellbeing": {"good", "not_good", "not_asked"}
    }

    values = {}

    for field, options in allowed.items():
        value = data.get(field, "not_asked")

        if value not in options:
            return jsonify({
                "error": f"Invalid {field} response."
            }), 400

        values[field] = value

    status = data.get("status", "completed")

    if status not in {"completed", "missed", "call_failed"}:
        return jsonify({
            "error": "Invalid check-in status."
        }), 400

    note = str(data.get("note", ""))[:500]
    created_at = datetime.now().isoformat(timespec="seconds")

    db.execute(
        """INSERT INTO checkins
           (person_id, meal, medicine, wellbeing,
            status, note, created_at)
           VALUES(?,?,?,?,?,?,?)""",
        (
            person_id,
            values["meal"],
            values["medicine"],
            values["wellbeing"],
            status,
            note,
            created_at
        )
    )

    db.commit()

    return jsonify({
        "ok": True,
        "message": "Check-in saved.",
        "created_at": created_at
    }), 201


# -------------------------
# ADD FAMILY MEMBER
# -------------------------

@app.post("/api/people")
@login_required
def add_person():
    if not valid_csrf_token():
        return jsonify({"error": "Invalid security token. Please refresh the page."}), 403

    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()

    if not name:
        return jsonify({
            "error": "Please enter a name."
        }), 400

    language = data.get("language", "hi-IN")

    if language not in {"hi-IN", "en-IN"}:
        language = "hi-IN"

    check_in_time = str(
        data.get("check_in_time", "09:00")
    )

    try:
        datetime.strptime(check_in_time, "%H:%M")
    except ValueError:
        return jsonify({
            "error": "Please select a valid check-in time."
        }), 400

    db = get_db()
    user_id = get_current_user()["id"]

    cursor = db.execute(
        """INSERT INTO people
           (name, relationship, phone, language,
            morning_time, evening_time, created_at, user_id)
           VALUES(?,?,?,?,?,?,?,?)""",
        (
            name[:80],
            str(data.get("relationship", "Parent"))[:40],
            str(data.get("phone", "Not provided"))[:40],
            language,
            check_in_time,
            check_in_time,
            datetime.now().isoformat(timespec="seconds"),
            user_id
        )
    )

    person_id = cursor.lastrowid

    db.execute(
        """INSERT INTO reminders
           (person_id, label, time)
           VALUES(?,?,?)""",
        (person_id, "Personal check-in", check_in_time)
    )

    db.commit()

    return jsonify({
        "ok": True,
        "id": person_id
    }), 201


# -------------------------
# SOFT DELETE FAMILY MEMBER
# -------------------------

@app.delete("/api/people/<int:person_id>")
@login_required
def delete_person(person_id):
    if not valid_csrf_token():
        return jsonify({"error": "Invalid security token. Please refresh the page."}), 403

    db = get_db()
    user_id = get_current_user()["id"]

    person = db.execute(
        """SELECT id FROM people
           WHERE id=? AND user_id=? AND deleted_at IS NULL""",
        (person_id, user_id)
    ).fetchone()

    if not person:
        return jsonify({
            "error": "Family member not found."
        }), 404

    deleted_at = datetime.now().isoformat(timespec="seconds")

    db.execute(
        """UPDATE people
           SET deleted_at=?
           WHERE id=? AND user_id=?""",
        (deleted_at, person_id, user_id)
    )

    db.execute(
        """UPDATE reminders
           SET active=0
           WHERE person_id=?""",
        (person_id,)
    )

    db.commit()

    return jsonify({
        "ok": True,
        "message": (
            "Family member deleted. "
            "Past check-in history preserved."
        )
    })


# -------------------------
# FAMILY MEMBER CHECK-IN HISTORY
# -------------------------

@app.get("/api/history/<int:person_id>")
@login_required
def history(person_id):
    user_id = get_current_user()["id"]

    rows = get_db().execute(
        """SELECT c.*
           FROM checkins c
           JOIN people p ON p.id=c.person_id
           WHERE p.id=? AND p.user_id=?
           ORDER BY c.created_at DESC
           LIMIT 30""",
        (person_id, user_id)
    ).fetchall()

    return jsonify([
        dict(row)
        for row in rows
    ])


# -------------------------
# HEALTH CHECK
# -------------------------

# -------------------------
# TWILIO TEST CALL
# -------------------------

@app.post("/api/twilio/test-call")
@login_required
def twilio_test_call():
    account_sid = os.environ.get("TWILIO_ACCOUNT_SID")
    auth_token = os.environ.get("TWILIO_AUTH_TOKEN")
    from_number = os.environ.get("TWILIO_PHONE_NUMBER")
    to_number = request.json.get("phone", "").strip() if request.is_json else ""

    if not all([account_sid, auth_token, from_number, to_number]):
        return jsonify({
            "error": "Missing Twilio settings or phone number."
        }), 400

    try:
        client = Client(account_sid, auth_token)

        call = client.calls.create(
    to=to_number,
    from_=from_number,
    url="https://roz-saathi.onrender.com/twilio/voice"
)
        return jsonify({
            "status": "call_started",
            "call_sid": call.sid
        })

    except Exception:
        app.logger.exception("Twilio test call failed")
        return jsonify({
            "error": "Twilio could not start the call. Check the server logs."
        }), 500




# -------------------------
# TWILIO VOICE WEBHOOK
# -------------------------

@app.route("/twilio/voice", methods=["GET", "POST"])
def twilio_voice():
    response = VoiceResponse()

    gather = response.gather(
        input="speech",
        action="https://roz-saathi.onrender.com/twilio/response?step=meal",
        method="POST",
        language="hi-IN",
        speech_timeout="auto"
    )

    gather.say(
        "Namaste! Kya aapne aaj khana khaya hai? Kripya haan ya nahi boliye.",
        language="hi-IN"
    )

    # This message plays only if no speech is detected.
    response.say(
        "Humein aapka jawab nahi mila. Dhanyavaad.",
        language="hi-IN"
    )

    return str(response), 200, {"Content-Type": "text/xml"}


@app.route("/twilio/response", methods=["POST"])
def twilio_response():
    spoken_answer = request.form.get("SpeechResult", "").strip()
    step = request.args.get("step", "meal")

    app.logger.info(
        "Roz Saathi response - %s: %s",
        step,
        spoken_answer
    )

    response = VoiceResponse()

    if step == "meal":

        gather = response.gather(
            input="speech",
            action="https://roz-saathi.onrender.com/twilio/response?step=medicine",
            method="POST",
            language="hi-IN",
            speech_timeout="auto"
        )

        gather.say(
            "Kya aapne aaj apni dawa li hai? Haan ya nahi boliye.",
            language="hi-IN"
        )

        # Plays only if no medicine response is detected.
        response.say(
            "Humein aapka jawab nahi mila. Dhanyavaad.",
            language="hi-IN"
        )

    elif step == "medicine":

        gather = response.gather(
            input="speech",
            action="https://roz-saathi.onrender.com/twilio/response?step=wellbeing",
            method="POST",
            language="hi-IN",
            speech_timeout="auto"
        )

        gather.say(
            "Aapki tabiyat kaisi hai? Kya aap theek mehsoos kar rahe hain?",
            language="hi-IN"
        )

        # Plays only if no wellbeing response is detected.
        response.say(
            "Humein aapka jawab nahi mila. Dhanyavaad.",
            language="hi-IN"
        )

    elif step == "wellbeing":

        response.say(
            "Dhanyavaad! Aapka haal chaal jaan kar achha laga. "
            "Apna khayal rakhiye. Namaste!",
            language="hi-IN"
        )

    else:

        response.say(
            "Dhanyavaad. Namaste.",
            language="hi-IN"
        )

    return str(response), 200, {"Content-Type": "text/xml"}




@app.get("/health")
def health():
    return jsonify({
        "status": "ok",
        "service": "Roz Saathi"
    })



@app.cli.command("init-db")
def init_db_command():
    init_db()
    print("Database initialized.")


if __name__ == "__main__":
    with app.app_context():
        init_db()

    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5001)),
        debug=os.environ.get("FLASK_DEBUG", "0") == "1"
    )
