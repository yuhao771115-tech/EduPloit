from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from fastapi import HTTPException

from app.course_practice import generated_plan
from app.course_practice_generation import DraftQuestion, DraftSheet, SheetReview, generate_questions


class GenerationRecoveryTests(IsolatedAsyncioTestCase):
    async def test_timeout_retries_only_failed_batch_and_keeps_reviewed_questions(self) -> None:
        plan = generated_plan("数学", "奇偶性", ["奇数与偶数"], [], "", "")
        drafts = []
        reviews = []
        options = {
            "single": (["2", "3", "5"], "0", []),
            "short": ([], "能被 2 整除。", ["说明除数", "得出没有余数"]),
            "boolean": ([], "0", []),
        }

        async def model(_prompt, data, schema, _tokens, **kwargs):
            self.assertTrue(kwargs["stream"])
            if schema is SheetReview:
                reviews.append([item["slot"] for item in data["questions"]])
                return SheetReview(approved=reviews[-1])
            slots = data["slots"]
            drafts.append([slot["slot"] for slot in slots])
            if slots[0]["slot"] == 3:
                raise HTTPException(504, "模拟读取超时")
            rows = []
            for slot in slots:
                choices, answer, rubric = options[slot["kind"]]
                rows.append(DraftQuestion(slot=slot["slot"], skill="奇偶性", kind=slot["kind"], difficulty="基础",
                                          prompt=f"奇偶练习 {slot['slot']}", options=choices, answer=answer,
                                          explanation="根据整除判断。", hint="检查余数。", rubric=rubric))
            return DraftSheet(questions=rows)

        with patch("app.course_practice_generation.request_json", side_effect=model):
            questions = await generate_questions(plan, practice_context={})
        self.assertCountEqual(drafts, [[0, 1, 2], [3, 4, 5], [3, 4, 5]])
        self.assertEqual(reviews, [[0, 1, 2]])
        self.assertEqual(len(questions), 3)
        self.assertEqual({question.kind for question in questions}, {"single", "short", "boolean"})
