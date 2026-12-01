import json
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.algorithm_agent.catalog import Case, Problem, read_bank, starter_code
from app.algorithm_agent.judge import Result, grade
from app.algorithm_agent.reassessment import CONCEPTS
from app.algorithm_agent.router import AssessmentInput, build_assessment, practice_stages, recommendations
from app.main import app
from postgres_support import use_postgres


PYTHON_DIAGNOSTIC = {
    "count-positive": "def solve(nums):\n    return sum(1 for value in nums if value > 0)\n",
    "binary-completion": """def solve(nums, target):
    left, right = 0, len(nums) - 1
    while left <= right:
        mid = (left + right) // 2
        if nums[mid] == target:
            return mid
        if nums[mid] < target:
            left = mid + 1
        else:
            right = mid - 1
    return -1
""",
    "fib-completion": "def solve(n):\n    a, b = 0, 1\n    for i in range(n):\n        a, b = b, a + b\n    return a\n",
}

CPP_DIAGNOSTIC = {
    "sum-negatives": """long long solve(int a[], int a_len) {
    long long total = 0;
    for (int i = 0; i < a_len; ++i) {
        if (a[i] >= 0) continue;
        total += a[i];
    }
    return total;
}""",
    "insertion-completion": """long long solve(const int a[], int a_len, int x) {
    int left = 0, right = a_len;
    while (left < right) {
        int mid = left + (right - left) / 2;
        if (a[mid] < x) left = mid + 1;
        else right = mid;
    }
    return left;
}""",
    "stairs-completion": """long long solve(int n) {
    long long ways[32] = {1, 1};
    for (int i = 2; i <= n; ++i) ways[i] = ways[i - 1] + ways[i - 2];
    return ways[n];
}""",
}

CPP_MAX = """long long solve(int a[], int n) {
    sort_ints(a, n);
    return a[n - 1];
}"""


class AlgorithmJudgeTests(TestCase):
    def test_python_results_count_cases_and_bound_execution(self):
        problem = Problem("偶数求和", "数组遍历", 1, "", starter_code(("a[]",), "python"),
                          (Case(([1, 2, 3, 4],), 6), Case(([],), 0), Case(([-6, 2],), -4)), ("a[]",), "python", "")
        self.assertEqual(grade(problem, "def solve(a):\n    return sum(v for v in a if v % 2 == 0)").passed, 3)
        self.assertEqual(grade(problem, "def solve(a):\n    return 0").passed, 1)
        limited = grade(problem, "def solve(a):\n    if a:\n        while True:\n            pass\n    return 0")
        self.assertEqual((limited.passed, limited.status), (1, "limit"))
        self.assertEqual(grade(problem, "def solve(a):\n    import os").status, "invalid_code")
        self.assertEqual(grade(problem, "def solve(a):\n    return a.__len__()").status, "invalid_code")

    def test_c_uses_integer_division_and_bounds_without_native_execution(self):
        problem = Problem("计算", "数学", 1, "", starter_code(("n",), "cpp"),
                          (Case((-3,), -2), Case((3,), 2)), ("n",), "cpp", "")
        self.assertEqual(grade(problem, "int solve(int n) { return n / 2 + n % 2; }").status, "accepted")
        self.assertEqual(grade(problem, "int solve(int n) { while (1) {} }").status, "limit")
        self.assertEqual(grade(problem, "int solve(int n) { return printf(\"%d\", n); }").status, "invalid_code")
        self.assertEqual(grade(problem, "int solve(int n) { int a[1] = {1}; return a[-1]; }").status, "runtime_error")


class AlgorithmWorkspaceTests(TestCase):
    base = "/api/profile-demo"
    algorithm = base + "/algorithm"

    def setUp(self):
        self.engine = use_postgres(self)

    def sign_in(self, client: TestClient, username: str):
        credentials = {"username": username, "password": "temporary-check"}
        self.assertEqual(client.post(self.base + "/register", json=credentials).status_code, 204)
        self.assertEqual(client.post(self.base + "/login", json=credentials).status_code, 204)

    def test_migration_loads_all_banks_with_gradeable_templates_and_sources(self):
        with self.engine.connect() as connection:
            counts = connection.exec_driver_sql("SELECT bank, kind, count(*) FROM algorithm_questions GROUP BY bank, kind")
            self.assertEqual({(bank, kind): count for bank, kind, count in counts}, {
                ("training", "code"): 100, ("cpp", "code"): 3, ("cpp", "choice"): 7,
                ("python", "code"): 3, ("python", "choice"): 7,
            })
        for language in ("python", "cpp"):
            _, bank = read_bank("training", language)
            for key, problem in bank.items():
                with self.subTest(key=key, language=language):
                    self.assertTrue(problem.source_url.startswith("https://"))
                    self.assertGreaterEqual(len(problem.cases), 3)
                    for case in problem.cases:
                        self.assertEqual(len(case.inputs), len(problem.parameters))
                        self.assertTrue(all(isinstance(value, list) == param.endswith("[]")
                                            for value, param in zip(case.inputs, problem.parameters, strict=True)))
                    self.assertEqual(grade(problem, problem.starter).status, "wrong_answer")

    def test_diagnostic_answers_and_score_change_the_plan(self):
        for language, solutions in (("python", PYTHON_DIAGNOSTIC), ("cpp", CPP_DIAGNOSTIC)):
            with self.subTest(language=language):
                choices, coding = read_bank(language, language)
                _, bank = read_bank("training", language)
                correct = {key: item.correct for key, item in choices.items()}
                low = AssessmentInput(choices={**correct, "binary": 0}, code={key: problem.starter for key, problem in coding.items()})
                high = AssessmentInput(choices=correct, code=solutions)
                low_result = build_assessment(low, choices, coding)
                high_result = build_assessment(high, choices, coding)
                self.assertEqual((low_result["level"], high_result["level"], high_result["score"]), ("入门", "进阶", 100))
                self.assertTrue(all(result["passed"] == 0 for result in low_result["coding"].values()))
                beginner_plan = recommendations(low_result, bank, set())
                advanced_plan = recommendations(high_result, bank, set())
                self.assertEqual(len(beginner_plan), 10)
                self.assertEqual(bank[beginner_plan[0]["id"]].topic, "二分查找")
                self.assertNotEqual(beginner_plan, advanced_plan)
                self.assertTrue(all(item["id"] in bank for item in advanced_plan))

                beginner_stages = practice_stages(low_result, {item["id"]: bank[item["id"]] for item in beginner_plan})
                advanced_stages = practice_stages(high_result, {item["id"]: bank[item["id"]] for item in advanced_plan})
                self.assertEqual([stage["id"] for stage in beginner_stages], ["review", "implement", "transfer"])
                self.assertEqual(beginner_stages[0]["topics"][0], "二分查找")
                self.assertEqual(beginner_stages[0]["title"], "补齐薄弱项")
                self.assertEqual(advanced_stages[0]["title"], "巩固核心方法")
                self.assertCountEqual([key for stage in beginner_stages for key in stage["problem_ids"]],
                                      [item["id"] for item in beginner_plan])

    def test_separate_language_assessments_and_cpp_practice_chat_context(self):
        client = self.enterContext(TestClient(app))
        self.assertEqual(client.get(self.algorithm).status_code, 401)
        self.sign_in(client, "algo-student")
        for language in ("python", "cpp"):
            query = f"?language={language}"
            initial = client.get(self.algorithm + query).json()
            self.assertIsNone(initial["assessment"])
            self.assertEqual(initial["learning_plan"], [])
            self.assertEqual(initial["language"], language)
            self.assertNotIn("correct", initial["diagnostic"]["choices"][0])
            self.assertNotIn("cases", initial["diagnostic"]["coding"][0])
            target = self.algorithm + "/problems/max-value"
            self.assertEqual(client.post(target + "/submissions" + query, json={"code": CPP_MAX}).status_code, 409)
            choices, coding = read_bank(language, language)
            payload = {"choices": {key: (item.correct + 1) % 4 for key, item in choices.items()}, "code": dict.fromkeys(coding, "")}
            response = client.post(self.algorithm + "/assessment" + query, json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["problems"][0]["id"], "max-value")
            self.assertTrue(response.json()["learning_plan"])
            self.assertTrue(all(topic["accuracy"] == 0 for topic in response.json()["assessment"]["topics"]))
            self.assertEqual(client.post(self.algorithm + "/assessment" + query, json=payload).json(), response.json())
        sub = self.algorithm + "/problems/max-value/submissions?language=cpp"
        chat = self.algorithm + "/problems/max-value/chat?language=cpp"
        passed = client.post(sub, json={"code": CPP_MAX})
        self.assertEqual(passed.status_code, 200, passed.text)
        self.assertTrue(passed.json()["completed"])
        self.assertEqual(passed.json()["latest"]["passed"], 3)
        self.assertIsNone(client.get(self.algorithm + "?language=python").json()["problems"][0]["latest"])

        edited = "int solve(int a[], int n) { return a[n]; }"
        with patch("app.algorithm_agent.router.generate_reply", return_value="a[n] 越界。") as model:
            response = client.post(chat, json={"code": edited, "question": "为什么？"})
            self.assertEqual(response.json(), {"reply": "a[n] 越界。"})
            context = json.loads(model.await_args.args[1])
            self.assertEqual(context["编程语言"], "C/C++")
            self.assertEqual(context["当前代码"], edited)
            self.assertFalse(context["最近提交对应当前代码"])
        self.assertTrue(client.post(sub, json={"code": edited}).json()["completed"])
        another = client.get(self.algorithm + "?language=cpp").json()["problems"][1]["id"]
        another_submission = f"{self.algorithm}/problems/{another}/submissions?language=cpp"
        self.assertEqual(client.post(another_submission, json={"code": CPP_MAX}).status_code, 200)
        stranger = self.enterContext(TestClient(app))
        self.sign_in(stranger, "algo-other")
        self.assertEqual(stranger.post(chat, json={"code": CPP_MAX, "question": "有思路吗？"}).status_code, 409)
        history = self.algorithm + "/history?language=cpp"
        self.assertEqual(stranger.delete(history).status_code, 204)
        self.assertIsNotNone(client.get(self.algorithm + "?language=cpp").json()["assessment"])
        self.assertEqual(client.delete(history).status_code, 204)
        self.assertIsNone(client.get(self.algorithm + "?language=cpp").json()["assessment"])
        self.assertIsNotNone(client.get(self.algorithm + "?language=python").json()["assessment"])
        restarted = client.post(self.algorithm + "/assessment?language=cpp", json=payload).raise_for_status().json()
        self.assertTrue(all(problem["latest"] is None for problem in restarted["problems"]))
        repeated = client.post(another_submission, json={"code": CPP_MAX, "assess": True}).raise_for_status().json()
        self.assertFalse(repeated["assessment_recorded"])

    def test_round_completion_reassessment_and_bank_statuses(self):
        client = self.enterContext(TestClient(app))
        self.assertEqual(client.get(self.algorithm + "/bank").status_code, 401)
        self.sign_in(client, "algo-rounds")
        choices, coding = read_bank("python", "python")
        answers = {key: item.correct for key, item in choices.items()}
        answers["binary"] = (answers["binary"] + 1) % 4
        response = client.post(self.algorithm + "/assessment", json={"choices": answers, "code": dict.fromkeys(coding, "")})
        self.assertEqual(response.status_code, 200, response.text)
        first = response.json()
        original = [problem["id"] for problem in first["problems"]]
        assessment_url = self.algorithm + "/reassessment"
        bank_url = self.algorithm + "/bank"
        self.assertFalse(first["can_reassess"])
        self.assertEqual(client.post(assessment_url).status_code, 409)
        self.assertEqual(client.post(assessment_url + "/2", json={"choices": {}, "code": {}}).status_code, 409)

        def submit(problem_id, code="def solve(a):\n    return 0"):
            return client.post(self.algorithm + f"/problems/{problem_id}/submissions", json={"code": code})

        with patch("app.algorithm_agent.router.grade", return_value=Result(passed=3, total=3, status="accepted", message="通过")):
            for problem in original:
                self.assertTrue(submit(problem).json()["completed"])
        self.assertTrue(client.get(self.algorithm).json()["can_reassess"])
        self.assertEqual(submit(original[1], "def solve(:").json()["latest"]["status"], "invalid_code")
        incorrect = first["problems"][2]["starter"].replace("pass", "return 1234567")
        self.assertEqual(submit(original[2], incorrect).json()["latest"]["status"], "wrong_answer")
        bank = client.get(bank_url).json()
        self.assertEqual(len(bank), 100)
        statuses = {item["id"]: item["status"] for item in bank}
        self.assertEqual([statuses[key] for key in original[:3]], ["accepted", "invalid_code", "wrong_answer"])
        self.assertTrue(all(statuses[key] is None for key in statuses.keys() - set(original)))
        self.assertTrue(all("cases" not in item for item in bank))
        self.assertTrue(all(item["status"] is None for item in client.get(bank_url + "?language=cpp").json()))

        started = client.post(assessment_url)
        self.assertEqual(started.status_code, 200, started.text)
        checkpoint = started.json()["reassessment"]
        self.assertEqual(checkpoint["round"], 2)
        self.assertEqual(client.post(assessment_url).json()["reassessment"], checkpoint)
        self.assertEqual(client.get(self.algorithm).json()["reassessment"], checkpoint)
        test_choices = checkpoint["diagnostic"]["choices"]
        test_code = checkpoint["diagnostic"]["coding"]
        self.assertEqual(len(test_choices), 3)
        self.assertEqual(len(test_code), 3)
        self.assertIn("二分查找", {item["topic"] for item in test_choices})
        self.assertTrue(all("correct" not in item for item in test_choices))
        self.assertTrue(set(original).isdisjoint(item["id"] for item in test_code))

        self.assertEqual(client.post(assessment_url + "/2", json={"choices": {}, "code": {}}).status_code, 422)
        solutions = {item["id"]: ("def solve(:" if index == 0 else item["starter"])
                     for index, item in enumerate(test_code)}
        payload = {"choices": {item["id"]: CONCEPTS[item["id"]].correct for item in test_choices}, "code": solutions}
        finished = client.post(assessment_url + "/2", json=payload)
        self.assertEqual(finished.status_code, 200, finished.text)
        second = finished.json()
        self.assertEqual(second["round"], 2)
        self.assertIsNone(second["reassessment"])
        self.assertEqual(second["assessment"]["score"], 40)
        newer = {problem["id"] for problem in second["problems"]}
        self.assertEqual(len(newer), 10)
        self.assertTrue(newer.isdisjoint(original + list(solutions)))
        self.assertEqual(client.post(assessment_url + "/2", json=payload).json(), second)
        self.assertEqual(client.get(self.algorithm).json(), second)
        statuses = {item["id"]: item["status"] for item in client.get(bank_url).json()}
        self.assertEqual([statuses[item["id"]] for item in test_code], ["invalid_code", None, None])
        self.assertEqual(client.get(self.algorithm + "?language=cpp").json()["round"], 1)

        with patch("app.algorithm_agent.router.grade", return_value=Result(passed=3, total=3, status="accepted", message="通过")):
            for problem in newer:
                self.assertTrue(submit(problem).json()["completed"])
        third = client.post(assessment_url).json()["reassessment"]
        self.assertEqual(third["round"], 3)
        self.assertTrue(set(solutions).isdisjoint(item["id"] for item in third["diagnostic"]["coding"]))
        self.assertTrue({item["id"] for item in test_choices}.isdisjoint(item["id"] for item in third["diagnostic"]["choices"]))
        stranger = self.enterContext(TestClient(app))
        self.sign_in(stranger, "algo-bank-other")
        self.assertTrue(all(item["status"] is None for item in stranger.get(bank_url).json()))
