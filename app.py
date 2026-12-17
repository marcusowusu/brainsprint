import json
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hmac import compare_digest
from pathlib import Path

from flask import (
    Flask,
    Response,
    jsonify,
    make_response,
    render_template,
    request,
    send_from_directory,
)


ROOT = Path(__file__).resolve().parent
QUESTION_FILE = ROOT / "static" / "questions.json"
ACCRA_TIMEZONE = timezone(timedelta(0), name="Africa/Accra")
SUBJECTS = {
    "maths": {"name": "Mathematics", "icon": "∑", "color": "violet"},
    "english": {"name": "English Language", "icon": "Aa", "color": "coral"},
    "science": {"name": "Integrated Science", "icon": "✳", "color": "green"},
    "social-studies": {"name": "Social Studies", "icon": "◎", "color": "blue"},
    "ict": {"name": "ICT", "icon": "</>", "color": "gold"},
    "rme": {"name": "RME · Religious & Moral Education", "icon": "R", "color": "coral"},
}


def clean_text(value, field, limit, required=False):
    if not isinstance(value, str):
        raise ValueError("{} must be text.".format(field))
    value = re.sub(r"[\x00-\x1f\x7f]", "", value).strip()
    if required and not value:
        raise ValueError("{} is required.".format(field))
    if len(value) > limit:
        raise ValueError("{} must be {} characters or fewer.".format(field, limit))
    return value


@contextmanager
def connect(database):
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database(database):
    Path(database).parent.mkdir(parents=True, exist_ok=True)
    with connect(database) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS questions (
                id TEXT PRIMARY KEY,
                subject_id TEXT NOT NULL,
                topic TEXT NOT NULL,
                prompt TEXT NOT NULL,
                options_json TEXT NOT NULL,
                answer_id TEXT NOT NULL,
                explanation TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS attempts (
                id TEXT PRIMARY KEY,
                student_name TEXT NOT NULL,
                school TEXT NOT NULL,
                class_name TEXT NOT NULL,
                subject_id TEXT NOT NULL,
                score INTEGER NOT NULL,
                time_seconds INTEGER NOT NULL,
                topics_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                subject TEXT NOT NULL DEFAULT '',
                device TEXT NOT NULL DEFAULT 'Unknown',
                score INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        migrate_visits(connection)
        with QUESTION_FILE.open(encoding="utf-8") as file:
            question_sets = json.load(file)
        if set(question_sets) != set(SUBJECTS):
            raise ValueError("The question bank must include every subject.")
        for subject_id, questions in question_sets.items():
            if len(questions) != 20:
                raise ValueError("Each subject must have exactly 20 questions.")
            for question in questions:
                connection.execute(
                    """
                    INSERT OR REPLACE INTO questions
                    (id, subject_id, topic, prompt, options_json, answer_id, explanation)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        question["id"],
                        subject_id,
                        question["topic"],
                        question["prompt"],
                        json.dumps(question["options"], ensure_ascii=False),
                        question["answer"],
                        question["explanation"],
                    ),
                )


def migrate_visits(connection):
    columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(visits)")
    }
    expected_columns = {"id", "name", "subject", "device", "score", "created_at"}
    if columns == expected_columns:
        return

    legacy_rows = connection.execute(
        "SELECT * FROM visits ORDER BY created_at, id"
    ).fetchall()
    connection.execute("DROP TABLE IF EXISTS visits_new")
    connection.execute(
        """
        CREATE TABLE visits_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            subject TEXT NOT NULL DEFAULT '',
            device TEXT NOT NULL DEFAULT 'Unknown',
            score INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )

    valid_rows = []
    for row in legacy_rows:
        if row["score"] is None or str(row["score"]).strip() in ("", "-"):
            continue
        try:
            score = int(row["score"])
            created_at = datetime.fromisoformat(row["created_at"])
        except (TypeError, ValueError):
            continue
        if not 0 <= score <= 10:
            continue
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        valid_rows.append((created_at.astimezone(timezone.utc), row, score))
    valid_rows.sort(key=lambda item: (item[0], item[1]["id"]))

    kept_rows = []
    latest_by_key = {}
    for created_at, row, score in valid_rows:
        key = (row["name"].casefold(), row["subject"])
        previous = latest_by_key.get(key)
        if previous is not None and created_at - previous[0] <= timedelta(minutes=5):
            kept_rows.remove(previous[1])
        copied_row = (
            row["id"],
            row["name"],
            row["subject"] or "",
            row["device"] or "Unknown",
            score,
            row["created_at"],
        )
        kept_rows.append(copied_row)
        latest_by_key[key] = (created_at, copied_row)

    connection.executemany(
        """
        INSERT INTO visits_new (id, name, subject, device, score, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        kept_rows,
    )
    connection.execute("DROP TABLE visits")
    connection.execute("ALTER TABLE visits_new RENAME TO visits")


def device_from_user_agent(user_agent):
    lowered_agent = user_agent.lower()
    if any(marker in lowered_agent for marker in ("ipad", "tablet", "kindle")):
        return "Tablet"
    if any(marker in lowered_agent for marker in ("mobile", "iphone", "android")):
        return "Mobile"
    return "Desktop" if user_agent else "Unknown"


def format_accra_datetime(value):
    visit_time = datetime.fromisoformat(value)
    if visit_time.tzinfo is None:
        visit_time = visit_time.replace(tzinfo=timezone.utc)
    local_time = visit_time.astimezone(ACCRA_TIMEZONE)
    hour = local_time.strftime("%I").lstrip("0") or "12"
    return "{} {}, {}:{} {}".format(
        local_time.day,
        local_time.strftime("%b %Y"),
        hour,
        local_time.strftime("%M"),
        local_time.strftime("%p"),
    )


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=str(ROOT / "instance" / "quiz.sqlite3"),
        ADMIN_PASSWORD=os.environ.get("ADMIN_PASSWORD", ""),
        JSON_SORT_KEYS=False,
    )
    if test_config:
        app.config.update(test_config)
    initialize_database(app.config["DATABASE"])

    @app.get("/")
    def home():
        return render_template("index.html")

    @app.get("/admin")
    def admin():
        password = app.config["ADMIN_PASSWORD"]
        if not password:
            return "Admin access is not configured. Set the ADMIN_PASSWORD environment variable.", 503

        credentials = request.authorization
        if (
            credentials is None
            or credentials.username != "admin"
            or not compare_digest(credentials.password or "", password)
        ):
            return Response(
                "Admin login required.",
                401,
                {"WWW-Authenticate": 'Basic realm="BrainSprint Admin"'},
            )

        search = request.args.get("name", "").strip()[:40]
        subject_filter = request.args.get("subject", "").strip()
        if subject_filter not in ("", *SUBJECTS.keys()):
            return jsonify(error="Choose a valid subject filter."), 400
        query = """
            SELECT name, subject, device, score, created_at
            FROM visits WHERE 1 = 1
        """
        values = []
        if search:
            escaped_search = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            query += " AND name LIKE ? ESCAPE '\\'"
            values.append("%{}%".format(escaped_search))
        if subject_filter:
            query += " AND subject = ?"
            values.append(subject_filter)
        query += " ORDER BY created_at DESC, id DESC LIMIT 500"
        with connect(app.config["DATABASE"]) as connection:
            visits = connection.execute(query, values).fetchall()
        response = make_response(
            render_template(
                "admin.html",
                visits=visits,
                subjects=SUBJECTS,
                selected_subject=subject_filter,
                search=search,
                format_when=format_accra_datetime,
            )
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/sitemap.xml")
    def sitemap():
        return send_from_directory(
            str(ROOT / "public"),
            "sitemap.xml",
            mimetype="application/xml",
        )

    @app.get("/robots.txt")
    def robots():
        return send_from_directory(
            str(ROOT / "public"),
            "robots.txt",
            mimetype="text/plain",
        )

    @app.get("/api/subjects")
    def subjects():
        return jsonify(
            [
                {"id": subject_id, **details, "questionCount": 20}
                for subject_id, details in SUBJECTS.items()
            ]
        )

    @app.get("/api/quiz/<subject_id>")
    def get_quiz(subject_id):
        if subject_id not in SUBJECTS:
            return jsonify(error="That subject is not available."), 404
        with connect(app.config["DATABASE"]) as connection:
            rows = connection.execute(
                """
                SELECT id, topic, prompt, options_json, answer_id, explanation
                FROM questions WHERE subject_id = ? ORDER BY RANDOM() LIMIT 10
                """,
                (subject_id,),
            ).fetchall()
        return jsonify(
            {
                "subject": SUBJECTS[subject_id]["name"],
                "questions": [
                    {
                        "id": row["id"],
                        "topic": row["topic"],
                        "prompt": row["prompt"],
                        "options": json.loads(row["options_json"]),
                        "answer": row["answer_id"],
                        "explanation": row["explanation"],
                    }
                    for row in rows
                ],
            }
        )

    @app.post("/api/attempts")
    def save_attempt():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error="Please send a valid quiz result."), 400
        try:
            student_name = clean_text(payload.get("studentName"), "Name", 40, True)
            school = clean_text(payload.get("school", ""), "School", 60)
            class_name = clean_text(payload.get("className", ""), "Class", 30)
            subject_id = clean_text(payload.get("subjectId"), "Subject", 32, True)
            time_seconds = payload.get("timeSeconds")
            answers = payload.get("answers")
            if subject_id not in SUBJECTS:
                raise ValueError("Choose a valid subject.")
            if isinstance(time_seconds, bool) or not isinstance(time_seconds, int):
                raise ValueError("Quiz time must be a whole number.")
            if not 0 <= time_seconds <= 86400:
                raise ValueError("Quiz time is outside the allowed range.")
            if not isinstance(answers, list) or len(answers) != 10:
                raise ValueError("A quiz must include all 10 questions.")
            answer_map = {}
            for answer in answers:
                if not isinstance(answer, dict):
                    raise ValueError("Quiz answers have an invalid format.")
                question_id = clean_text(answer.get("questionId"), "Question", 64, True)
                option_id = answer.get("optionId")
                if option_id is not None:
                    option_id = clean_text(option_id, "Answer", 8, True)
                if question_id in answer_map:
                    raise ValueError("A question was submitted more than once.")
                answer_map[question_id] = option_id
        except ValueError as error:
            return jsonify(error=str(error)), 400

        placeholders = ",".join("?" for _ in answer_map)
        with connect(app.config["DATABASE"]) as connection:
            rows = connection.execute(
                """
                SELECT id, topic, options_json, answer_id FROM questions
                WHERE subject_id = ? AND id IN ({})
                """.format(placeholders),
                [subject_id] + list(answer_map),
            ).fetchall()
            if len(rows) != 10:
                return jsonify(error="The quiz questions do not match this subject."), 400

            score = 0
            topic_misses = {}
            for row in rows:
                selected = answer_map[row["id"]]
                option_ids = {option["id"] for option in json.loads(row["options_json"])}
                if selected is not None and selected not in option_ids:
                    return jsonify(error="One of the selected answers is invalid."), 400
                if selected != row["answer_id"]:
                    topic_misses[row["topic"]] = topic_misses.get(row["topic"], 0) + 1
                else:
                    score += 1
            attempt_id = uuid.uuid4().hex
            connection.execute(
                """
                INSERT INTO attempts
                (id, student_name, school, class_name, subject_id, score, time_seconds, topics_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    attempt_id,
                    student_name,
                    school,
                    class_name,
                    subject_id,
                    score,
                    time_seconds,
                    json.dumps(topic_misses),
                ),
            )
            now = datetime.now(ACCRA_TIMEZONE)
            created_at = now.isoformat(timespec="seconds")
            device = device_from_user_agent(request.headers.get("User-Agent", "")[:512])
            existing_visit = connection.execute(
                """
                SELECT id FROM visits
                WHERE name = ? COLLATE NOCASE
                  AND subject = ?
                  AND julianday(created_at) BETWEEN julianday(?) AND julianday(?)
                ORDER BY julianday(created_at) DESC, id DESC
                LIMIT 1
                """,
                (
                    student_name,
                    subject_id,
                    (now - timedelta(minutes=5)).isoformat(timespec="seconds"),
                    created_at,
                ),
            ).fetchone()
            if existing_visit:
                connection.execute(
                    """
                    UPDATE visits SET device = ?, score = ?, created_at = ?
                    WHERE id = ?
                    """,
                    (device, score, created_at, existing_visit["id"]),
                )
            else:
                connection.execute(
                    """
                    INSERT INTO visits (name, subject, device, score, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (student_name, subject_id, device, score, created_at),
                )
        return jsonify(
            {
                "attemptId": attempt_id,
                "score": score,
                "total": 10,
                "grade": grade_for(score),
                "failedTopics": sorted(
                    [
                        {"topic": topic, "misses": misses}
                        for topic, misses in topic_misses.items()
                    ],
                    key=lambda item: (-item["misses"], item["topic"]),
                ),
            }
        ), 201

    @app.get("/api/leaderboard")
    def leaderboard():
        try:
            subject_id = clean_text(request.args.get("subject", ""), "Subject", 32)
            school = clean_text(request.args.get("school", ""), "School", 60)
            class_name = clean_text(request.args.get("class", ""), "Class", 30)
        except ValueError as error:
            return jsonify(error=str(error)), 400
        if subject_id not in SUBJECTS:
            return jsonify(error="Choose a valid subject."), 400
        query = """
            SELECT student_name, school, class_name, score, time_seconds
            FROM attempts WHERE subject_id = ?
        """
        values = [subject_id]
        if school:
            query += " AND school = ?"
            values.append(school)
        if class_name:
            query += " AND class_name = ?"
            values.append(class_name)
        query += " ORDER BY score DESC, time_seconds ASC, created_at ASC LIMIT 5"
        with connect(app.config["DATABASE"]) as connection:
            rows = connection.execute(query, values).fetchall()
        return jsonify(
            [
                {
                    "rank": index + 1,
                    "studentName": row["student_name"],
                    "school": row["school"],
                    "className": row["class_name"],
                    "score": row["score"],
                    "timeSeconds": row["time_seconds"],
                    "subjectId": subject_id,
                    "subject": SUBJECTS[subject_id]["name"],
                }
                for index, row in enumerate(rows)
            ]
        )

    return app


def grade_for(score):
    percent = score * 10
    if percent >= 90:
        return "A"
    if percent >= 80:
        return "B"
    if percent >= 70:
        return "C"
    if percent >= 60:
        return "D"
    if percent >= 50:
        return "E"
    return "F"


app = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
