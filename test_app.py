import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import SUBJECTS, create_app


class QuizAppTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        database = str(Path(self.temp_dir.name) / "test.sqlite3")
        self.app = create_app({"TESTING": True, "DATABASE": database})
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_seo_metadata_and_crawl_routes(self):
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        html = home.get_data(as_text=True)
        self.assertIn(
            "<title>BrainSprint - Free Ghana WAEC BECE Past Questions Quiz</title>",
            html,
        )
        self.assertIn(
            '<meta name="google-site-verification" content="ZJOqpO6i2tgK9EQI4Z_-PBwO1reVfbmUZeDOlQnw4Gg" />',
            html,
        )
        self.assertIn(
            'name="description" content="Practice free WAEC BECE past questions for Maths, English, Science, Social, ICT, RME. Free quiz for Ghana students."',
            html,
        )
        self.assertIn('property="og:title"', html)
        self.assertIn('property="og:description"', html)
        self.assertIn('property="og:url"', html)

        sitemap = self.client.get("/sitemap.xml")
        self.assertEqual(sitemap.status_code, 200)
        self.assertEqual(sitemap.mimetype, "application/xml")
        sitemap_xml = sitemap.get_data(as_text=True)
        sitemap.close()
        self.assertIn(
            "https://brainsprint-quiz-app.onrender.com/",
            sitemap_xml,
        )
        self.assertIn(
            "https://brainsprint-quiz-app.onrender.com/api/subjects",
            sitemap_xml,
        )

        robots = self.client.get("/robots.txt")
        self.assertEqual(robots.status_code, 200)
        self.assertEqual(robots.mimetype, "text/plain")
        robots_text = robots.get_data(as_text=True).replace("\r\n", "\n")
        robots.close()
        self.assertIn("User-agent: *\nAllow: /", robots_text)
        self.assertIn(
            "Sitemap: https://brainsprint-quiz-app.onrender.com/sitemap.xml",
            robots_text,
        )

    def test_all_six_subjects_have_twenty_questions_and_serve_ten_per_quiz(self):
        subjects = self.client.get("/api/subjects").get_json()
        self.assertEqual(len(subjects), 6)
        self.assertEqual({subject["id"] for subject in subjects}, set(SUBJECTS))
        self.assertTrue(all(subject["questionCount"] == 20 for subject in subjects))

        connection = sqlite3.connect(self.app.config["DATABASE"])
        try:
            question_counts = dict(
                connection.execute(
                    "SELECT subject_id, COUNT(*) FROM questions GROUP BY subject_id"
                ).fetchall()
            )
        finally:
            connection.close()
        self.assertEqual(question_counts, {subject_id: 20 for subject_id in SUBJECTS})

        for subject_id in SUBJECTS:
            response = self.client.get("/api/quiz/{}".format(subject_id))
            self.assertEqual(response.status_code, 200)
            quiz = response.get_json()
            self.assertEqual(quiz["subject"], SUBJECTS[subject_id]["name"])
            questions = quiz["questions"]
            self.assertEqual(len(questions), 10)
            self.assertEqual(len({question["id"] for question in questions}), 10)
            self.assertTrue(all(len(question["options"]) == 4 for question in questions))

    def test_ict_and_rme_attempts_keep_their_subject_on_leaderboards(self):
        for subject_id in ("ict", "rme"):
            questions = self.client.get("/api/quiz/{}".format(subject_id)).get_json()["questions"]
            response = self.client.post(
                "/api/attempts",
                json={
                    "studentName": "Test Student",
                    "school": "Example School",
                    "className": "JHS 3",
                    "subjectId": subject_id,
                    "timeSeconds": 90,
                    "answers": [
                        {"questionId": question["id"], "optionId": question["answer"]}
                        for question in questions
                    ],
                },
            )
            self.assertEqual(response.status_code, 201)
            leaderboard = self.client.get(
                "/api/leaderboard?subject={}".format(subject_id)
            ).get_json()
            self.assertEqual(leaderboard[0]["subjectId"], subject_id)
            self.assertEqual(leaderboard[0]["subject"], SUBJECTS[subject_id]["name"])
            self.assertEqual(leaderboard[0]["score"], 10)

    def test_attempt_is_scored_and_appears_in_filtered_leaderboard(self):
        subject_id = "maths"
        questions = self.client.get("/api/quiz/{}".format(subject_id)).get_json()["questions"]
        answers = [
            {"questionId": question["id"], "optionId": question["answer"]}
            for question in questions
        ]
        response = self.client.post(
            "/api/attempts",
            json={
                "studentName": "<Ama>",
                "school": "Sunrise JHS",
                "className": "JHS 3A",
                "subjectId": subject_id,
                "timeSeconds": 75,
                "answers": answers,
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["score"], 10)
        self.assertEqual(response.get_json()["grade"], "A")
        leaderboard = self.client.get(
            "/api/leaderboard?subject=maths&school=Sunrise+JHS&class=JHS+3A"
        )
        entry = leaderboard.get_json()[0]
        self.assertEqual(entry["studentName"], "<Ama>")
        self.assertEqual(entry["score"], 10)

    def test_invalid_or_duplicate_answers_are_rejected(self):
        response = self.client.post(
            "/api/attempts",
            json={
                "studentName": "Student",
                "subjectId": "maths",
                "timeSeconds": 10,
                "answers": [{"questionId": "m01", "optionId": "A"}] * 10,
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("more than once", response.get_json()["error"])

    def test_oversized_name_is_rejected(self):
        response = self.client.post(
            "/api/attempts",
            json={
                "studentName": "x" * 41,
                "subjectId": "maths",
                "timeSeconds": 10,
                "answers": [{"questionId": "m{:02}".format(index), "optionId": None} for index in range(1, 11)],
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("40 characters", response.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
