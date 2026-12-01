import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx

from app.main import app
from app.media_agent import provider, store, worker
from app.media_agent.models import GenerateMedia
from app.profile_demo.accounts import Account, require_account
from app.prompt_refinement import RefinedPrompt, router as refinement_router
from app.settings import Settings
from postgres_support import use_postgres


ROOT = "/api/profile-demo"
MEDIA = ROOT + "/media/jobs"


class ProviderTests(IsolatedAsyncioTestCase):
    async def test_async_contracts_for_both_models_and_artifact_download(self) -> None:
        directory = Path(self.enterContext(TemporaryDirectory()))
        sent = {}
        image_url = "https://dashscope-a717.oss-accelerate.aliyuncs.com/test.png?Expires=123"
        video_url = "https://dashscope-result-sh.oss-accelerate.aliyuncs.com/test.mp4"
        png = b"\x89PNG\r\n\x1a\n" + b"x" * 128
        mp4 = b"\0\0\0\x18ftypisom" + b"x" * 128

        def handler(request):
            if request.method == "POST":
                self.assertEqual(request.headers["X-DashScope-Async"], "enable")
                self.assertTrue(request.headers["Authorization"].startswith("Bearer "))
                kind = "image" if request.url.path.endswith("/image-generation/generation") else "video"
                sent[kind] = json.loads(request.content)
                return httpx.Response(200, json={"output": {"task_id": f"job-{kind}", "task_status": "PENDING"}})
            if request.url.path.endswith("/job-image"):
                return httpx.Response(200, json={"output": {"task_status": "SUCCEEDED", "choices": [
                    {"message": {"content": [{"type": "image", "image": image_url}]}},
                ]}})
            if request.url.path.endswith("/job-video"):
                return httpx.Response(200, json={"output": {"task_status": "SUCCEEDED", "video_url": video_url}})
            self.assertNotIn("Authorization", request.headers)
            return httpx.Response(200, content=png if request.url.path.endswith(".png") else mp4)

        client = httpx.AsyncClient
        transport = httpx.MockTransport(handler)
        settings = Settings(dashscope_api_key="local-model-fixture", media_storage_dir=directory)
        with (
            patch.object(provider, "get_settings", return_value=settings),
            patch.object(provider.httpx, "AsyncClient", side_effect=lambda **kwargs: client(transport=transport, **kwargs)),
        ):
            for kind, duration, expected in (("image", None, png), ("video", 5, mp4)):
                job_id = uuid4()
                task = await provider.submit(GenerateMedia(
                    kind=kind, request_id=uuid4(), prompt="教学插图", ratio="16:9", duration=duration,
                ))
                status, url = await provider.query(task, kind)
                self.assertEqual(status, "succeeded")
                await provider.save_result(job_id, kind, url)
                self.assertEqual(provider.saved_file(job_id, kind).read_bytes(), expected)
            regional = uuid4()
            await provider.save_result(regional, "image", "https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/test.png")
            self.assertEqual(provider.saved_file(regional, "image").read_bytes(), png)
            for url in (
                "http://127.0.0.1/private",
                "https://other-bucket.oss-accelerate.aliyuncs.com/test.png",
                "https://dashscope-a717.oss-accelerate.aliyuncs.com.example.com/test.png",
            ):
                with self.assertRaisesRegex(provider.ProviderFailure, "下载地址无效"):
                    await provider.save_result(uuid4(), "image", url)
        self.assertEqual(sent["image"]["parameters"]["n"], 1)
        self.assertEqual(sent["image"]["input"]["messages"][0]["content"][0]["text"], "教学插图")
        self.assertEqual(sent["video"]["parameters"]["size"], "1280*720")
        self.assertEqual(sent["video"]["parameters"]["duration"], 5)


class MediaFlowTests(TestCase):
    def test_history_idempotent_submit_isolation_and_download(self) -> None:
        use_postgres(self)
        client, visitor = TestClient(app), TestClient(app)
        self.addCleanup(client.close)
        self.addCleanup(visitor.close)
        directory = Path(self.enterContext(TemporaryDirectory()))
        for browser, username in ((client, "media-owner"), (visitor, "media-visitor")):
            credentials = {"username": username, "password": "unit-test-password"}
            self.assertEqual(browser.post(ROOT + "/register", json=credentials).status_code, 204)
            self.assertEqual(browser.post(ROOT + "/login", json=credentials).status_code, 204)
        data = {"kind": "image", "request_id": str(uuid4()), "prompt": "四步流程插图", "ratio": "1:1"}
        with patch.object(provider, "submit", return_value="task-test") as submit:
            created = client.post(MEDIA, json=data)
            self.assertEqual(created.status_code, 202, created.text)
            job = created.json()
            self.assertNotIn("provider_task_id", job)
            self.assertEqual(client.post(MEDIA, json=data).json()["id"], job["id"])
            self.assertEqual(client.post(MEDIA, json={**data, "prompt": "其他描述"}).status_code, 409)
            self.assertEqual(submit.await_count, 1)
        self.assertEqual(created.json()["status"], "queued")
        self.assertEqual(visitor.get(MEDIA + "?kind=image").json(), [])
        url = MEDIA + "/" + job["id"]
        self.assertEqual(visitor.get(url).status_code, 404)
        self.assertEqual(client.get(url + "/file").status_code, 404)

        png = b"\x89PNG\r\n\x1a\n" + b"x" * 16

        async def save(job_id, kind, url):
            provider.saved_file(job_id, kind).write_bytes(png)

        with (
            patch.object(provider, "get_settings", return_value=Settings(media_storage_dir=directory)),
            patch.object(provider, "query", return_value=("succeeded", "https://example.invalid/image.png")),
            patch.object(provider, "save_result", side_effect=save),
        ):
            claimed = store.claim_jobs()
            self.assertEqual(len(claimed), 1)
            self.assertEqual(store.claim_jobs(), [])
            asyncio.run(worker.refresh(claimed[0]))
            self.assertEqual(client.get(url).json()["status"], "succeeded")
            self.assertEqual(client.get(MEDIA + "?kind=image").json()[0]["id"], job["id"])
            self.assertEqual(visitor.get(url + "/file").status_code, 404)
            download = client.get(url + "/file?download=true")
            self.assertEqual(download.status_code, 200)
            self.assertEqual(download.content, png)
            self.assertTrue(download.headers["Content-Disposition"].startswith("attachment"))
            self.assertEqual(visitor.delete(url + "?kind=image").status_code, 404)
            self.assertEqual(client.delete(url + "?kind=video").status_code, 404)
            self.assertEqual(client.delete(url + "?kind=image").status_code, 204)
            self.assertEqual(client.get(MEDIA + "?kind=image").json(), [])
            self.assertEqual(client.get(url + "/file").status_code, 404)
            self.assertEqual(client.post(MEDIA, json=data).status_code, 404)


class PromptRefinementTests(TestCase):
    def test_refines_only_draft_and_keeps_agent_context(self) -> None:
        test_app = FastAPI()
        test_app.include_router(refinement_router)
        client = TestClient(test_app)
        self.addCleanup(client.close)
        url = ROOT + "/prompt-refinement"
        data = {"scope": "presentation_revision", "text": "第3页只改第2条", "context": "当前页是第1页"}
        self.assertEqual(client.post(url, json=data).status_code, 401)
        test_app.dependency_overrides[require_account] = lambda: Account(uuid4(), "refine-test")
        with patch("app.prompt_refinement.request_json", side_effect=[
            RefinedPrompt(text="用10分钟精简第3页的第2条。"),
            RefinedPrompt(text="只精简第3页的第2条，其余内容保持原样。"),
        ]) as model:
            revised = client.post(url, json=data)
            self.assertEqual(revised.status_code, 200, revised.text)
            self.assertIn("第3页", revised.json()["text"])
            self.assertEqual(model.await_args.args[1]["context"], data["context"])
            self.assertIn("correction", model.await_args.args[1])
            self.assertEqual(client.post(url, json={"scope": "video", "text": "字" * 1501}).status_code, 422)
            self.assertEqual(model.await_count, 2)
