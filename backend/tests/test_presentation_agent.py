import asyncio
from io import BytesIO
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pptx import Presentation

from app.main import app
from app.presentation_agent import store
from app.presentation_agent.agent import plan_outline, write_deck
from app.presentation_agent.design import apply_design, build_designed_slides
from app.presentation_agent.models import (
    DeckCopy, GenerationRequest, Outline, OutlineReply, OutlineRequest, PageCopy,
    PresentationDocument, Section, TextChange, apply_text_changes,
)
from app.presentation_agent.render import build_slides, export_pptx, wrap_lines
from app.presentation_agent.revision import RevisionEdits, RevisionPlan
from postgres_support import use_postgres
from sqlalchemy import text


outline = Outline(title="广度优先搜索", subtitle="数据结构课堂", sections=[
    Section(title="基础概念", topics=["先进先出的队列", "逐层访问顶点"]),
])


class PresentationAgentTests(TestCase):
    def test_line_break_does_not_leave_punctuation_on_its_own_line(self) -> None:
        self.assertEqual(wrap_lines("测试分行。", 20, 100), ["测试分行。"])
        self.assertEqual(wrap_lines("测试分行。）", 20, 100), ["测试分", "行。）"])

    def test_confirmation_uses_edited_outline_and_download_matches_preview(self) -> None:
        use_postgres(self)
        client = self.enterContext(TestClient(app))
        visitor = self.enterContext(TestClient(app))
        root = "/api/profile-demo"
        endpoint = root + "/presentation"
        self.assertEqual(visitor.post(endpoint + "/outline", json={"message": "请设计大纲"}).status_code, 401)
        credentials = {"username": "slides-demo", "password": "temporary-check"}
        self.assertEqual(client.post(root + "/register", json=credentials).status_code, 204)
        self.assertEqual(client.post(root + "/login", json=credentials).status_code, 204)

        with (
            patch("app.presentation_agent.router.plan_outline", return_value=OutlineReply(message="这是大纲草稿。", outline=outline)),
            patch("app.presentation_agent.router.write_deck", return_value=[
                ["队列先进先出。", "新发现的顶点入队。"],
                ["同一层顶点先于下一层访问。", "发现顶点时标记已访问。"],
            ]) as generate,
        ):
            draft = client.post(endpoint + "/outline", json={"message": "做一份广度优先搜索的 PPT"})
            self.assertEqual(draft.status_code, 200, draft.text)
            generate.assert_not_called()
            self.assertEqual(client.post(endpoint + "/decks", json={"outline": draft.json()["outline"]}).status_code, 422)
            confirmed = draft.json()["outline"]
            confirmed["sections"][0]["title"] = "搜索过程"
            confirmed["sections"][0]["topics"][1] = "逐层遍历示例"
            response = client.post(endpoint + "/decks", json={"confirmed_outline": confirmed})
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(generate.await_args.args[0].confirmed_outline.model_dump(), confirmed)

        deck = response.json()
        self.assertEqual([page["title"] for page in deck["slides"]], ["广度优先搜索", "目录", "先进先出的队列", "逐层遍历示例"])
        download = f"{endpoint}/decks/{deck['id']}/download"
        other_credentials = {**credentials, "username": "slides-stranger"}
        self.assertEqual(visitor.post(root + "/register", json=other_credentials).status_code, 204)
        self.assertEqual(visitor.post(root + "/login", json=other_credentials).status_code, 204)
        self.assertEqual(visitor.get(download).status_code, 404)

        downloaded = client.get(download)
        self.assertEqual(downloaded.status_code, 200)
        self.assertIn(".pptx", downloaded.headers["Content-Disposition"])
        pptx = Presentation(BytesIO(downloaded.content))
        self.assertEqual(len(pptx.slides), len(deck["slides"]))
        self.assertEqual(pptx.slide_width / pptx.slide_height, 16 / 9)
        for slide, preview in zip(pptx.slides, deck["slides"], strict=True):
            for shape, item in zip(slide.shapes, preview["elements"], strict=True):
                self.assertEqual((shape.left, shape.top), (item["x"] * 9525, item["y"] * 9525))
                if item["lines"] is not None:
                    self.assertEqual(shape.text, "\n".join(item["lines"]))

    def test_workspace_saves_conversation_and_separate_editable_versions(self) -> None:
        use_postgres(self)
        client = self.enterContext(TestClient(app))
        stranger = self.enterContext(TestClient(app))
        root = "/api/profile-demo"
        endpoint = root + "/presentation"
        credentials = {"username": "ppt-history", "password": "temporary-check"}
        visitor = {**credentials, "username": "ppt-visitor"}
        for browser, login in ((client, credentials), (stranger, visitor)):
            self.assertEqual(browser.post(root + "/register", json=login).status_code, 204)
            self.assertEqual(browser.post(root + "/login", json=login).status_code, 204)

        created = client.post(endpoint + "/threads")
        self.assertEqual(created.status_code, 201, created.text)
        thread = created.json()
        path = endpoint + "/threads/" + thread["id"]
        self.assertEqual(stranger.get(path).status_code, 404)
        with patch("app.presentation_agent.router.plan_outline", return_value=OutlineReply(message="大纲已拟好。", outline=outline)):
            planned = client.post(path + "/messages", json={"revision": 0, "mode": "outline", "message": "生成 BFS 课件"})
        self.assertEqual(planned.status_code, 200, planned.text)
        self.assertEqual(planned.json()["workspace"]["messages"][0]["content"], "生成 BFS 课件")

        document = apply_design(PresentationDocument(
            outline=outline, points=[["原始要点", "原始第二条"], ["下一页要点", "保持原样"]],
        ))
        with patch("app.presentation_agent.router.generate_document", return_value=document):
            result = client.post(path + "/decks", json={
                "revision": 1, "confirmed_outline": outline.model_dump(), "template_id": "minimal",
            })
        self.assertEqual(result.status_code, 201, result.text)
        original = result.json()["deck"]
        self.assertEqual(original["version"], 1)
        first_point = next(element["editable"] for element in original["slides"][2]["elements"]
                           if element["editable"] and element["editable"]["key"] == "point.0.0")
        self.assertEqual(first_point["value"], "原始要点")
        text_path = path + "/text"
        manual = client.put(text_path, json={"revision": 2, "field": "point.0.0", "value": "学生手改的要点"})
        self.assertEqual(manual.status_code, 200, manual.text)
        self.assertEqual(manual.json()["latest_version"], 2)
        self.assertEqual(client.put(text_path, json={"revision": 2, "field": "title", "value": "过期修改"}).status_code, 409)

        with patch("app.presentation_agent.revision.request_json", side_effect=[
            RevisionPlan(message="调整第 3 页第二条。", pages=[3], outline=None),
            RevisionEdits(changes=[{"field": "point.0.1", "value": "AI 改写后的要点"}]),
        ]) as model:
            revised = client.post(path + "/messages", json={
                "revision": 3, "mode": "revise", "message": "精简当前页的第二条", "page": 3,
            })
        self.assertEqual(revised.status_code, 200, revised.text)
        target_fields = model.await_args.args[1]["fields"]
        self.assertTrue(any(field["value"] == "学生手改的要点" for field in target_fields))
        self.assertTrue(all(field["page"] == 3 for field in target_fields))
        latest = revised.json()["workspace"]
        self.assertEqual([item["origin"] for item in latest["versions"]], ["ai", "manual", "generated"])
        self.assertEqual(latest["messages"][-1]["version"], 3)
        self.assertEqual(latest["deck"]["slides"][3], original["slides"][3])

        reopened = self.enterContext(TestClient(app))
        self.assertEqual(reopened.post(root + "/login", json=credentials).status_code, 204)
        self.assertEqual(reopened.get(path).json(), latest)
        self.assertEqual(reopened.get(endpoint + "/threads").json()[0]["id"], thread["id"])
        prior_path = endpoint + "/decks/" + original["id"]
        self.assertEqual(reopened.get(prior_path).json(), original)
        self.assertEqual(stranger.get(prior_path + "/download").status_code, 404)
        downloaded = reopened.get(endpoint + "/decks/" + latest["deck"]["id"] + "/download")
        self.assertEqual(downloaded.status_code, 200)
        exported = Presentation(BytesIO(downloaded.content))
        third_page = [shape.text for shape in exported.slides[2].shapes if shape.has_text_frame]
        self.assertIn("学生手改的要点", third_page)
        self.assertIn("AI 改写后的要点", third_page)
        self.assertEqual(stranger.delete(path).status_code, 404)
        self.assertEqual(reopened.delete(path).status_code, 204)
        self.assertEqual(client.get(endpoint + "/threads").json(), [])
        self.assertEqual(client.get(path).status_code, 404)
        self.assertEqual(client.get(prior_path + "/download").status_code, 404)

    def test_update_design_retains_original_text_and_old_version(self) -> None:
        engine = use_postgres(self)
        client = self.enterContext(TestClient(app))
        root = "/api/profile-demo"
        api = root + "/presentation"
        credentials = {"username": "old-design-test", "password": "temporary-check"}
        self.assertEqual(client.post(root + "/register", json=credentials).status_code, 204)
        self.assertEqual(client.post(root + "/login", json=credentials).status_code, 204)
        with engine.connect() as connection:
            owner = connection.scalar(text("SELECT id FROM users WHERE username_key = 'old-design-test'"))

        doc = PresentationDocument(outline=outline, points=[["原始要点一", "原始要点二"], ["另一页一", "另一页二"]])
        thread = store.create_workspace(owner)
        saved = store.save_workspace(owner, thread, outline=outline, title=outline.title, document=doc)
        old_path = f"{api}/decks/{saved.latest.id}"
        original = client.get(old_path).json()
        path = f"{api}/threads/{thread.id}/design"
        result = client.post(path, json={"revision": saved.revision})
        self.assertEqual(result.status_code, 200, result.text)
        updated = result.json()
        self.assertEqual(updated["latest_version"], 2)
        self.assertEqual(updated["deck"]["design_version"], 2)
        self.assertEqual(client.get(old_path).json(), original)
        persisted = store.get_workspace(owner, thread.id)
        self.assertEqual(persisted.latest.document.points, doc.points)
        self.assertEqual(persisted.latest.document.outline, doc.outline)
        self.assertEqual(client.post(path, json={"revision": persisted.revision}).json()["latest_version"], 2)

    def test_maximum_length_chinese_text_fits_the_preview_layout(self) -> None:
        long_outline = Outline(title="课" * 60, subtitle="说明" * 45, sections=[Section(title="标题" * 18, topics=["主题" * 18])])
        points = PageCopy(page=1, points=["讲解" * 110] * 4).points
        slides = build_slides(long_outline, [points])
        for slide in slides:
            for item in slide.elements:
                if item.lines is not None:
                    self.assertLessEqual(len(item.lines) * item.line_height, item.height)
        self.assertEqual(len(Presentation(BytesIO(export_pptx(slides, long_outline.title))).slides), 3)

    def test_designed_slides_use_native_shapes_and_keep_layout_on_text_edits(self) -> None:
        designed_outline = Outline(title="广度优先搜索", subtitle="数据结构课堂", sections=[
            Section(title="基础概念", topics=["图与队列", "BFS 与 DFS 对比", "遍历流程", "课堂总结"]),
        ])
        document = apply_design(PresentationDocument(
            outline=designed_outline,
            points=[["从起点建立搜索范围。", "用队列维护待访问节点。", "记录已访问节点。", "逐层扩展邻居。"]] * 4,
        ))
        self.assertEqual(document.page_layouts, ["mosaic", "paired", "process", "highlight"])
        updated = apply_text_changes(document, [TextChange(field="topic.0.2", value="队列的作用")])
        self.assertEqual(updated.page_layouts, document.page_layouts)
        slides = build_designed_slides(updated)
        self.assertEqual(sum(element.shape == "arrow" for element in slides[4].elements), 3)
        self.assertTrue(any(element.shape == "ellipse" and element.stroke for element in slides[0].elements))
        for page in slides:
            for element in page.elements:
                self.assertLessEqual(element.x + element.width, 1280)
                self.assertLessEqual(element.y + element.height, 720)
                if element.lines is not None:
                    self.assertLessEqual(len(element.lines) * element.line_height, element.height)
        exported = Presentation(BytesIO(export_pptx(slides, document.outline.title)))
        self.assertEqual(len(exported.slides), 6)
        self.assertIn("队列的作用", [shape.text for shape in exported.slides[4].shapes if shape.has_text_frame])

    def test_designed_slides_fit_long_sections_and_dense_content(self) -> None:
        dense = Outline(
            title="课" * 60, subtitle="说明" * 45,
            sections=[Section(title="章节" * 18, topics=["流程" + "讲解" * 17]) for _ in range(6)],
        )
        document = apply_design(PresentationDocument(outline=dense, points=[["数据" * 110] * 4] * 6))
        slides = build_designed_slides(document)
        self.assertFalse(any(element.shape == "arrow" for slide in slides[2:] for element in slide.elements))
        for slide in slides:
            for element in slide.elements:
                if element.lines is not None:
                    self.assertLessEqual(len(element.lines) * element.line_height, element.height)
                    self.assertLessEqual(element.y + element.height, 720)


class DeckCopyTests(IsolatedAsyncioTestCase):
    def test_long_model_points_fit_without_retrying_a_whole_batch(self) -> None:
        first_sentence = "讲解" * 85 + "。"
        points = PageCopy(page=1, points=[first_sentence + "\n" + "示例" * 48, "说明" * 130]).points
        self.assertEqual(points[0], first_sentence)
        self.assertEqual(len(points[1]), 220)
        self.assertTrue(points[1].endswith("…"))

    async def test_outline_retries_when_the_total_omits_cover_and_agenda(self) -> None:
        corrected = outline.model_copy(update={"sections": [Section(title="基础", topics=["队列"])]})
        with patch("app.presentation_agent.agent.request_json", side_effect=[
            OutlineReply(message="大纲草稿", outline=outline), OutlineReply(message="已调整", outline=corrected),
        ]) as model:
            result = await plan_outline(OutlineRequest(message="制作总计 3 页的广度优先搜索 PPT"))
        self.assertEqual(result.outline, corrected)
        self.assertEqual(model.await_args.args[1]["required_content_pages"], 1)

    async def test_copy_pages_retry_duplicates_and_preserve_confirmed_order(self) -> None:
        first = PageCopy(page=1, points=["第 1 页要点 A", "第 1 页要点 B"])
        second = PageCopy(page=2, points=["第 2 页要点 A", "第 2 页要点 B"])
        with patch("app.presentation_agent.agent.request_json", side_effect=[DeckCopy(pages=[first, first]), DeckCopy(pages=[second, first])]) as model:
            self.assertEqual(await write_deck(GenerationRequest(confirmed_outline=outline)), [first.points, second.points])
        self.assertIn("correction", model.await_args.args[1])

    async def test_maximum_deck_limits_parallel_batches_and_keeps_page_order(self) -> None:
        large_outline = outline.model_copy(update={
            "sections": [
                Section(title=f"第 {section} 部分", topics=[f"主题 {section}-{topic}" for topic in range(1, 4)])
                for section in range(1, 7)
            ],
        })
        active = 0
        peak = 0

        async def generate(_prompt, payload, _output, _max_tokens, *, timeout_seconds):
            nonlocal active, peak
            pages = payload["requested_pages"]
            self.assertLessEqual(len(pages), 4)
            self.assertGreater(timeout_seconds, 25)
            self.assertEqual(payload["outline"], large_outline.model_dump())
            active += 1
            peak = max(peak, active)
            try:
                await asyncio.sleep(0.01 * (1 + (pages[0]["page"] == 1)))
                return DeckCopy(pages=[
                    PageCopy(page=page["page"], points=[f'{page["page"]}: A', f'{page["page"]}: B'])
                    for page in reversed(pages)
                ])
            finally:
                active -= 1

        with patch("app.presentation_agent.agent.request_json", side_effect=generate) as model:
            generated = await write_deck(GenerationRequest(confirmed_outline=large_outline))
        self.assertEqual(model.await_count, 5)
        self.assertEqual(peak, 3)
        self.assertEqual([points[0] for points in generated], [f"{page}: A" for page in range(1, 19)])

    async def test_copy_timeout_keeps_the_outline_available_for_retry(self) -> None:
        with (
            patch("app.presentation_agent.agent.request_json", side_effect=HTTPException(504, "model read timeout")),
            self.assertRaises(HTTPException) as failure,
        ):
            await write_deck(GenerationRequest(confirmed_outline=outline))
        self.assertEqual(failure.exception.status_code, 504)
        self.assertIn("大纲已保留", failure.exception.detail)

    async def test_new_outline_keeps_previous_text_for_unchanged_slides(self) -> None:
        from app.presentation_agent.models import PresentationDocument

        previous = PresentationDocument(outline=outline, points=[["手动修订", "原稿"], ["其他正文", "保留"]])
        expanded = outline.model_copy(update={"sections": [
            Section(title=outline.sections[0].title, topics=["补充页", *outline.sections[0].topics]),
        ]})
        with patch("app.presentation_agent.agent.request_json", return_value=DeckCopy(pages=[
            PageCopy(page=1, points=["新增内容", "新增示例"]),
        ])) as model:
            result = await write_deck(GenerationRequest(confirmed_outline=expanded), previous)
        self.assertEqual(result, [["新增内容", "新增示例"], *previous.points])
        self.assertEqual([page["page"] for page in model.await_args.args[1]["requested_pages"]], [1])
