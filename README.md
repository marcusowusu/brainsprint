# BrainSprint

A mobile-friendly BECE / WASSCE-style practice app for students in Ghana. The included questions are original practice material, not official WAEC past-paper questions.

## Run locally

1. Install Python 3.9 or newer.
2. From this folder, install the only dependency: `python -m pip install -r requirements.txt`
3. Start the app: `python app.py`
4. Open `http://127.0.0.1:5000` in a browser.

The app and its question bank work without YouTube or other third-party services. The first run creates `instance/quiz.sqlite3` and seeds it with 120 bundled questions: 20 each for Mathematics, English Language, Integrated Science, Social Studies, ICT and RME. Existing databases receive any new questions on startup without deleting saved attempts. Quiz attempts and leaderboard entries are stored locally in SQLite.

## Included

- Six subjects, with a bank of 20 questions each and 10 randomly selected questions per attempt.
- Instant explanations, a 2-minute timer and a progress indicator.
- End-of-quiz score, grade, topics to revisit and a leaderboard filterable by school and class.
- Input length/type validation, parameterised SQLite queries and escaped text rendering.

The leaderboard is local to the device/server running the app; it is not a shared online service.

## Render deployment

Use `gunicorn app:app` as the Render Start Command. The app binds to `0.0.0.0` and reads the port from Render's `PORT` environment variable.
