from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from json import dumps
from threading import Barrier
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image

from app.learning_chat.attachments import parse_material
from app.learning_chat.english import SPEECH_KIND, read_audio, text_material
from app.learning_chat.handout import Handout, generate_course_handout, generate_handout
from app.learning_chat.model import build_messages
from app.main import app
from postgres_support import use_postgres


def office_package(entries: dict[str, str]) -> bytes:
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, xml in entries.items():
            archive.writestr(name, xml)
    return stream.getvalue()


def word_material() -> bytes:
    return office_package({"word/document.xml": (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body><w:p><w:r><w:t>FIFO 队列</w:t></w:r></w:p></w:body></w:document>'
    )})


def queue_handout() -> dict:
    return {
        "title": "认识队列", "subject": "数据结构", "audience": "入门", "minutes": 5,
        "summary": "用排队解释先进先出。", "objectives": ["理解队列", "推导出队顺序"],
        "concepts": [{"title": "队首", "body": "从队首移除。"}, {"title": "队尾", "body": "从队尾加入。"}],
        "example": {
            "title": "A 和 B 排队", "setup": "A 先到，B 后到。",
            "figure": {"kind": "flow", "caption": "排队过程", "steps": [
                {"title": "入队", "body": "依次加入 A 和 B。"}, {"title": "出队", "body": "移除 A。"},
            ]},
            "walkthrough": [{"title": "加入", "body": "A 在队首。"}, {"title": "取出", "body": "先取 A。"}],
        },
        "comparison": {"title": "队列与栈", "rows": [
            {"name": "队列", "rule": "先进先出", "example": "先取 A"},
            {"name": "栈", "rule": "后进先出", "example": "先取 B"},
        ]},
        "pitfalls": [{"title": "看清取出位置", "body": "队列从队首取出。"}],
        "self_check": {"question": "A、B 依次出队后还剩什么？", "answer": "空队列", "explanation": "两个元素都已取出。"},
        "source_files": ["reference.docx"],
    }


class HandoutTests(IsolatedAsyncioTestCase):
    async def test_course_handout_covers_the_planned_outline(self) -> None:
        outline = ["线性表", "栈和队列"]
        payload = queue_handout()
        payload["modules"] = [{"title": name, "body": "学习该模块的概念和应用。"} for name in reversed(outline)]
        handout = Handout.model_validate(payload)
        with patch("app.learning_chat.handout.request_json", side_effect=[
            handout, handout.model_copy(update={"modules": handout.modules[:1]}),
        ]) as generate:
            result = await generate_course_handout("数据结构课程概览", outline)
            self.assertEqual([item.title for item in result.modules], outline)
            self.assertFalse(result.source_files)
            with self.assertRaisesRegex(HTTPException, "未覆盖完整课程目录"):
                await generate_course_handout("数据结构课程概览", outline)
        self.assertEqual(generate.await_args.args[1]["course_outline"], outline)

    async def test_handout_uses_actual_evidence_and_rejects_invalid_tree(self) -> None:
        payload = queue_handout()
        payload["source_files"].append("invented.pdf")
        material = parse_material("reference.docx", word_material())
        with patch("app.learning_chat.handout.complete_chat", return_value=dumps(payload)) as chat:
            result = await generate_handout("讲解队列", [], [material])
            self.assertEqual(result.source_files, ["reference.docx"])
            self.assertIn("FIFO 队列", chat.await_args.args[0][-1]["content"])
        payload["example"]["figure"] = {
            "kind": "tree", "caption": "存在环", "root": "A", "nodes": [
                {"label": "A", "left": "B"}, {"label": "B", "left": "A"},
            ],
        }
        with patch("app.learning_chat.handout.complete_chat", return_value=dumps(payload)):
            with self.assertRaises(HTTPException) as error:
                await generate_handout("讲解二叉树", [], [])
        self.assertEqual(error.exception.status_code, 502)


class MaterialTests(TestCase):
    def test_extracts_docx_and_pptx_text_and_builds_vision_context_for_images_and_scans(self) -> None:
        presentation = office_package({
            "ppt/presentation.xml": '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                                    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                                    '<p:sldIdLst><p:sldId r:id="rId1"/></p:sldIdLst></p:presentation>',
            "ppt/_rels/presentation.xml.rels": '<Relationships><Relationship Id="rId1" Type="example/slide" '
                                               'Target="slides/slide3.xml"/></Relationships>',
            "ppt/slides/slide3.xml": '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                                     'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                                     '<a:p><a:r><a:t>图的广度优先遍历</a:t></a:r></a:p></p:sld>',
        })
        with Image.new("RGB", (80, 80), "white") as image:
            photo, scan = BytesIO(), BytesIO()
            image.save(photo, "PNG")
            image.save(scan, "PDF")
        word = parse_material("讲义.docx", word_material())
        slide = parse_material("课件.pptx", presentation)
        picture = parse_material("图.png", photo.getvalue())
        scanned = parse_material("扫描件.pdf", scan.getvalue())
        self.assertEqual(word.text, "FIFO 队列")
        self.assertIn("[第 1 张幻灯片]\n图的广度优先遍历", slide.text)
        self.assertEqual(scanned.images[0].label, "第 1 页")

        messages, vision = build_messages("tutor", "讲义写了什么？", [("上次问题", "上次回答")], [word, slide, picture, scanned])
        self.assertTrue(vision)
        self.assertEqual(messages[2]["content"], "上次回答")
        parts = messages[-1]["content"]
        self.assertIn("图的广度优先遍历", parts[0]["text"])
        self.assertEqual(sum(part["type"] == "image_url" for part in parts), 2)
        with self.assertRaises(ValueError):
            parse_material("wrong.pdf", b"not a PDF")

    def test_rejects_audio_with_a_mismatched_header(self) -> None:
        with self.assertRaises(HTTPException) as error:
            read_audio("test.wav", ".wav", b"not a recording")
        self.assertEqual(error.exception.status_code, 422)


class LearningChatTests(TestCase):
    base = "/api/profile-demo"

    def setUp(self) -> None:
        use_postgres(self)
        self.client = self.enterContext(TestClient(app))
        self.sign_in(self.client, "chat-student")

    def sign_in(self, client: TestClient, username: str) -> None:
        credentials = {"username": username, "password": "temporary-check"}
        self.assertEqual(client.post(self.base + "/register", json=credentials).status_code, 204)
        self.assertEqual(client.post(self.base + "/login", json=credentials).status_code, 204)

    def test_history_keeps_successful_turns_and_previous_material_is_available_for_followups(self) -> None:
        url = self.base + "/chat/tutor/threads"
        created = self.client.post(url)
        self.assertEqual(created.status_code, 201)
        thread_url = url + "/" + created.json()["id"]
        payload = {"request_id": str(uuid4()), "message": "这个讲义在说明什么？"}
        first_data = [("files", ("reference.docx", word_material(), "application/octet-stream"))]

        with patch("app.learning_chat.router.generate_reply", side_effect=[
            HTTPException(504, "超时"), "讲义介绍了先进先出队列。", "队列按先入先出的顺序取出元素。",
        ]) as generate:
            response = self.client.post(thread_url + "/turns", data=payload, files=first_data)
            self.assertEqual(response.status_code, 504)
            self.assertEqual(self.client.get(url).json(), [])
            response = self.client.post(thread_url + "/turns", data=payload, files=first_data)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.client.post(thread_url + "/turns", data=payload, files=first_data).json(), response.json())
            self.assertEqual(generate.await_count, 2)
            followup = {"request_id": str(uuid4()), "message": "继续讲解"}
            self.assertEqual(self.client.post(thread_url + "/turns", data=followup).status_code, 200)
            self.assertEqual(generate.await_args.args[2][0][0], payload["message"])
            self.assertEqual(generate.await_args.args[3][0].text, "FIFO 队列")

        history = self.client.get(thread_url).json()["messages"]
        self.assertEqual(len(history), 4)
        self.assertEqual(history[0]["attachments"][0]["name"], "reference.docx")
        self.assertEqual(self.client.get(url).json()[0]["title"], payload["message"])
        self.assertEqual(self.client.get(self.base + "/chat/study/threads").json(), [])
        stranger = self.enterContext(TestClient(app))
        self.assertEqual(stranger.get(thread_url).status_code, 401)
        self.sign_in(stranger, "other-student")
        self.assertEqual(stranger.get(thread_url).status_code, 404)
        self.assertEqual(stranger.get(url).json(), [])

    def test_practice_generates_basis_from_graded_single_attempts(self) -> None:
        url = self.base + "/practice/items"
        self.assertTrue(all(item["correct"] is None for item in self.client.get(url).json()))
        for item, option in [("ds-bfs", 1), ("ds-dfs", 2), ("ds-stack", 1)]:
            self.assertEqual(self.client.post(f"{url}/{item}/answer", json={"option": option}).status_code, 200)
        repeat = self.client.post(f"{url}/ds-stack/answer", json={"option": 0})
        self.assertEqual(repeat.json()["selected"], 1)
        assessment = self.client.get(self.base + "/assessment").json()
        self.assertEqual(assessment["rule_version"], 2)
        concept = assessment["axes"][0]
        self.assertEqual((concept["score"], concept["samples"]), (59, 3))
        self.assertAlmostEqual(sum(skill["weight"] for skill in concept["skills"]), 1)
        self.assertTrue(all(axis["status"] == "pending" for axis in assessment["axes"][1:]))

    def test_handout_generation_is_persisted_in_tutor_history(self) -> None:
        url = self.base + "/chat/tutor/threads"
        thread_url = f"{url}/{self.client.post(url).json()['id']}"
        request_id = str(uuid4())
        payload = {"request_id": request_id, "output": "handout"}
        files = {"files": ("reference.docx", word_material())}
        handout = Handout.model_validate(queue_handout())
        with patch("app.learning_chat.router.generate_handout", return_value=handout) as generate:
            response = self.client.post(thread_url + "/turns", data=payload, files=files)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.client.post(thread_url + "/turns", data=payload, files=files).json(), response.json())
            self.assertEqual(generate.await_count, 1)
            self.assertEqual(generate.await_args.args[2][0].text, "FIFO 队列")
        messages = self.client.get(thread_url).json()["messages"]
        self.assertEqual(messages[1]["request_id"], request_id)
        self.assertEqual(messages[1]["handout"], handout.model_dump(mode="json"))
        with patch("app.learning_chat.router.generate_reply", return_value="因为队列先进先出。") as reply:
            follow_up = {"request_id": str(uuid4()), "message": "例子里为什么先取 A？"}
            self.assertEqual(self.client.post(thread_url + "/turns", data=follow_up).status_code, 200)
            self.assertIn("认识队列", reply.await_args.args[2][0][1])

    def test_english_transcripts_are_preserved_and_available_for_follow_ups(self) -> None:
        url = self.base + "/chat/english/threads"
        thread = self.client.post(url)
        self.assertEqual(thread.status_code, 201, thread.text)
        thread_url = f"{url}/{thread.json()['id']}"
        with Image.new("RGB", (50, 50), "white") as image:
            image_data = BytesIO()
            image.save(image_data, "PNG")
        raw_audio = b"RIFF\x00\x00\x00\x00WAVE"
        files = [
            ("files", ("voice.wav", raw_audio, "audio/wav")),
            ("files", ("notebook.png", image_data.getvalue(), "image/png")),
        ]
        payload = {"request_id": str(uuid4()), "message": "Please help me improve my writing."}
        with (
            patch("app.learning_chat.english.transcribe_audio", return_value=text_material("voice.wav", SPEECH_KIND, "I wrote a letter.")) as audio,
            patch("app.learning_chat.english.complete_chat", return_value="I writed a letter.\nIt was [illegible].") as ocr,
            patch("app.learning_chat.router.generate_reply", side_effect=["Use **wrote** here.", "It is the past tense of write."]) as chat,
        ):
            bad_audio = [("files", ("bad.wav", b"invalid", "audio/wav"))]
            self.assertEqual(self.client.post(thread_url + "/turns", data=payload, files=bad_audio).status_code, 422)
            self.assertEqual(chat.await_count, 0)
            result = self.client.post(thread_url + "/turns", data=payload, files=files)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(self.client.post(thread_url + "/turns", data=payload, files=files).json(), result.json())
            self.assertEqual(audio.await_count, 1)
            self.assertEqual(ocr.await_count, 1)
            self.assertTrue(ocr.await_args.kwargs["use_vision"])
            self.assertIn("data:image/jpeg;base64,", ocr.await_args.args[0][0]["content"][0]["image_url"]["url"])
            attachments = result.json()["messages"][0]["attachments"]
            self.assertEqual([item["transcript"] for item in attachments], ["I wrote a letter.", "I writed a letter.\nIt was [illegible]."])
            mode, _, _, sources = chat.await_args.args
            self.assertEqual(mode, "english")
            self.assertTrue(all(not item.images and item.name.startswith("This turn") for item in sources))
            followup = {"request_id": str(uuid4()), "message": "Why is that?"}
            self.assertEqual(self.client.post(thread_url + "/turns", data=followup).status_code, 200)
            self.assertTrue(all(item.name.startswith("Earlier turn") for item in chat.await_args.args[3]))
        history = self.client.get(thread_url).json()["messages"]
        self.assertEqual(history[0]["attachments"], attachments)
        self.assertEqual(history[-1]["content"], "It is the past tense of write.")
        self.assertEqual(self.client.get(self.base + "/chat/tutor/threads").json(), [])

    def test_custom_agents_use_saved_roles_and_isolate_histories(self) -> None:
        agents_url = self.base + "/custom-agents"
        threads_url = self.base + "/chat/custom/threads"
        self.assertEqual(self.client.get(agents_url).json(), [])
        self.assertEqual(self.client.get(threads_url).status_code, 422)
        self.assertEqual(self.client.post(agents_url, json={"name": " ", "role_prompt": "背景"}).status_code, 422)

        first_creation = self.client.post(agents_url, json={
            "name": "  情绪支持伙伴  ", "role_prompt": "先倾听，再提一个开放问题。", "greeting": "你好，今天想聊聊什么？",
        })
        self.assertEqual(first_creation.status_code, 201, first_creation.text)
        first = first_creation.json()
        self.assertEqual(first["name"], "情绪支持伙伴")
        second = self.client.post(agents_url, json={"name": "阅读搭档", "role_prompt": "讨论书里的观点。"}).json()
        self.assertCountEqual([entry["id"] for entry in self.client.get(agents_url).json()], [first["id"], second["id"]])

        first_scope = {"agent_id": first["id"]}
        second_scope = {"agent_id": second["id"]}
        thread = self.client.post(threads_url, params=first_scope)
        self.assertEqual(thread.status_code, 201, thread.text)
        entry_url = f"{threads_url}/{thread.json()['id']}"
        self.assertEqual(self.client.get(entry_url, params=second_scope).status_code, 404)
        self.assertEqual(self.client.get(self.base + "/chat/study/threads", params=first_scope).status_code, 422)
        payload = {"request_id": str(uuid4()), "message": "最近准备考试有点紧张。"}
        self.assertEqual(self.client.post(entry_url + "/turns", params=first_scope, data=payload,
                                          files={"files": ("file.txt", b"notes")}).status_code, 422)

        with patch("app.learning_chat.router.generate_reply", side_effect=["哪件事让你最紧张？", "我们可以一起梳理。"]) as reply:
            response = self.client.post(entry_url + "/turns", params=first_scope, data=payload)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIn(first["role_prompt"], reply.await_args.kwargs["additional_instructions"])
            self.assertEqual(self.client.post(entry_url + "/turns", params=first_scope, data=payload).json(), response.json())
            change = self.client.put(f"{agents_url}/{first['id']}", json={"name": "支持伙伴", "role_prompt": "用两句话回答。"})
            self.assertEqual(change.status_code, 200, change.text)
            self.assertEqual(self.client.get(f"{agents_url}/{first['id']}").json()["name"], "支持伙伴")
            follow_up = {"request_id": str(uuid4()), "message": "怕时间不够。"}
            self.assertEqual(self.client.post(entry_url + "/turns", params=first_scope, data=follow_up).status_code, 200)
            self.assertIn("用两句话回答。", reply.await_args.kwargs["additional_instructions"])
            self.assertEqual(reply.await_args.args[2], [(payload["message"], "哪件事让你最紧张？")])

        self.assertEqual(len(self.client.get(entry_url, params=first_scope).json()["messages"]), 4)
        self.assertEqual(self.client.get(threads_url, params=second_scope).json(), [])
        stranger = self.enterContext(TestClient(app))
        self.assertEqual(stranger.get(agents_url).status_code, 401)
        self.sign_in(stranger, "other-custom-student")
        self.assertEqual(stranger.get(agents_url).json(), [])
        self.assertEqual(stranger.get(f"{agents_url}/{first['id']}").status_code, 404)
        self.assertEqual(stranger.put(f"{agents_url}/{first['id']}", json={"name": "他人角色", "role_prompt": "他人提示词"}).status_code, 404)
        self.assertEqual(stranger.get(entry_url, params=first_scope).status_code, 404)
        self.assertEqual(stranger.delete(entry_url, params=first_scope).status_code, 404)
        self.assertEqual(self.client.delete(entry_url, params=second_scope).status_code, 404)
        self.assertEqual(self.client.delete(entry_url, params=first_scope).status_code, 204)
        self.assertEqual(self.client.get(threads_url, params=first_scope).json(), [])
        self.assertEqual(self.client.get(entry_url, params=first_scope).status_code, 404)
        self.assertEqual(self.client.post(entry_url + "/turns", params=first_scope, data=payload).status_code, 404)
        self.assertEqual(self.client.get(f"{agents_url}/{first['id']}").status_code, 200)

    def test_custom_agent_slots_are_limited_and_edits_keep_creation_order(self) -> None:
        url = self.base + "/custom-agents"

        def create(name: str):
            return self.client.post(url, json={"name": name, "role_prompt": "帮助我复习。"})

        first = create("第一个")
        second = create("第二个")
        self.assertEqual((first.status_code, second.status_code), (201, 201))
        barrier = Barrier(2, timeout=5)

        def try_last_slot(name: str):
            barrier.wait()
            return create(name)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(try_last_slot, ["请求 A", "请求 B"]))
        self.assertCountEqual([response.status_code for response in responses], [201, 409])
        third = next(response.json() for response in responses if response.status_code == 201)
        self.assertEqual(create("超出上限").status_code, 409)

        ids = [first.json()["id"], second.json()["id"], third["id"]]
        edited = self.client.put(f"{url}/{ids[0]}", json={"name": "第一个已修改", "role_prompt": "练习新题目。"})
        self.assertEqual(edited.status_code, 200, edited.text)
        items = self.client.get(url).json()
        self.assertEqual([agent["id"] for agent in items], ids)
        self.assertEqual(items[0]["name"], "第一个已修改")
