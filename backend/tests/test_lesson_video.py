from io import BytesIO
from pathlib import Path
from struct import pack_into
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch
from uuid import uuid4
import wave

from fastapi.testclient import TestClient

from app.lesson_video import store
from app.lesson_video.lesson import BFS_TRACE, bfs_scenes
from app.lesson_video.models import LessonPlan
from app.lesson_video.render import FRAME_BYTES, mouth_states, padded_audio
from app.lesson_video.voice import RATE, pcm_from_wav, voice_lesson
from app.main import app
from app.media_agent.provider import ProviderFailure
from postgres_support import use_postgres


class LessonVideoTests(TestCase):
    def test_bfs_narration_and_diagram_share_the_queue_trace(self) -> None:
        self.assertEqual([step.queue for step in BFS_TRACE], [("A",), ("B", "C"), ("C", "D", "E"), ("D", "E", "F")])
        self.assertEqual(BFS_TRACE[-1].path, ("A", "C", "F"))
        for index, scene in enumerate(bfs_scenes()):
            self.assertEqual(scene.bfs_step, index)
            self.assertTrue(all(node in scene.narration[0] for node in BFS_TRACE[index].added))

    def test_stream_wav_header_and_silence_for_lip_sync(self) -> None:
        signal = (1800).to_bytes(2, "little", signed=True) * (FRAME_BYTES // 2)
        output = BytesIO()
        with wave.open(output, "wb") as audio:
            audio.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            audio.writeframes(signal)
        stream = bytearray(output.getvalue())
        pack_into("<I", stream, 4, 0x7fffffff)
        pack_into("<I", stream, 40, 0x7fffffff - 36)
        clip = pcm_from_wav(bytes(stream))
        self.assertEqual(clip, signal)
        self.assertEqual(mouth_states(padded_audio(clip)), [2, 0, 0])
        transition = mouth_states(padded_audio(clip * 5))
        self.assertEqual(max(transition), 4)
        self.assertEqual(transition[-2:], [2, 0])
        self.assertTrue(all(abs(a - b) <= 2 for a, b in zip(transition, transition[1:])))

    def test_persistent_owner_scoped_jobs_and_asset_delivery(self) -> None:
        use_postgres(self)
        client = TestClient(app)
        stranger = TestClient(app)
        root = "/api/profile-demo"
        route = root + "/lesson-videos"
        self.assertEqual(client.get(route + "/jobs").status_code, 401)
        for session, username in [(client, "lesson-owner"), (stranger, "lesson-other")]:
            credentials = {"username": username, "password": "temporary-check"}
            self.assertEqual(session.post(root + "/register", json=credentials).status_code, 204)
            self.assertEqual(session.post(root + "/login", json=credentials).status_code, 204)

        request = {"request_id": str(uuid4()), "prompt": "讲解广度优先搜索", "presenter": "dafeiyu"}
        response = client.post(route + "/jobs", json=request)
        self.assertEqual(response.status_code, 202, response.text)
        original = response.json()
        self.assertEqual(original["presenter"], "dafeiyu")
        self.assertNotIn("user_id", original)
        self.assertEqual(client.post(route + "/jobs", json=request).json()["id"], original["id"])
        self.assertEqual(client.post(route + "/jobs", json={**request, "presenter": "male"}).status_code, 409)
        endpoint = route + "/jobs/" + original["id"]
        self.assertEqual(stranger.get(endpoint).status_code, 404)
        self.assertEqual(client.get(endpoint + "/file").status_code, 404)
        self.assertEqual(stranger.get(route + "/jobs").json(), [])
        self.assertEqual(client.get(route + "/presenters/female/sample").headers["content-type"], "audio/mpeg")
        self.assertEqual(client.get(route + "/presenters/dafeiyu/image").headers["content-type"], "image/png")
        self.assertEqual(client.get(route + "/presenters/dafeiyu/sample").headers["content-type"], "audio/mpeg")

        claimed = store.claim()
        self.assertEqual(str(claimed.id), original["id"])
        self.assertIsNone(store.claim())
        self.assertTrue(store.update(claimed, "rendering"))
        with TemporaryDirectory() as folder:
            draft = Path(folder) / "new.mp4"
            final = Path(folder) / "video.mp4"
            draft.write_bytes(b"test mp4 content")
            store.publish(claimed, draft, final, 23.4)
            with patch("app.lesson_video.router.video_path", return_value=final):
                self.assertEqual(stranger.get(endpoint + "/file").status_code, 404)
                result = client.get(endpoint + "/file?download=true")
                self.assertEqual(result.status_code, 200)
                self.assertIn("attachment", result.headers["content-disposition"])
        self.assertEqual(client.get(route + "/jobs").json()[0]["status"], "succeeded")
        self.assertEqual(stranger.delete(endpoint).status_code, 404)
        self.assertEqual(client.delete(endpoint).status_code, 204)
        self.assertEqual(client.get(route + "/jobs").json(), [])
        self.assertEqual(client.get(endpoint).status_code, 404)
        self.assertEqual(client.get(endpoint + "/file").status_code, 404)
        self.assertEqual(client.post(route + "/jobs", json=request).status_code, 404)


class LessonVoiceTests(IsolatedAsyncioTestCase):
    async def test_lesson_uses_mixed_language_and_keeps_original_captions(self) -> None:
        plan = LessonPlan(title="SQL", scenes=bfs_scenes())
        narration = ["在SQL里，WHERE用来筛选，注意some_WHERE。", "然后看筛选结果。"]
        plan.scenes[0].narration = narration.copy()

        with patch("app.lesson_video.voice.synthesize", return_value=b"pcm") as synth:
            await voice_lesson(plan, "dafeiyu")

        spoken = {call.args[1]: call.kwargs["language"] for call in synth.await_args_list}
        self.assertEqual(spoken["在 S Q L 里，where 用来筛选，注意 some_WHERE。"], "Auto")
        self.assertEqual(spoken["然后看筛选结果。"], "Chinese")
        self.assertEqual(plan.scenes[0].narration, narration)

    async def test_a_transient_failure_retries_only_the_affected_line(self) -> None:
        plan = LessonPlan(title="BFS", scenes=bfs_scenes())
        failures = {plan.scenes[0].narration[0]: 1}

        async def synthesize(_client, narration, voice, *, language):
            self.assertEqual(voice.provider_id, "Cherry")
            self.assertEqual(language, "Auto")
            if failures.get(narration, 0):
                failures[narration] -= 1
                raise ProviderFailure("Connection failed", transient=True)
            return narration.encode()

        with (
            patch("app.lesson_video.voice.synthesize", side_effect=synthesize) as synth,
            patch("app.lesson_video.voice.asyncio.sleep", new_callable=AsyncMock),
        ):
            result = await voice_lesson(plan, "female")
        self.assertEqual(result, [scene.narration[0].encode() for scene in plan.scenes])
        self.assertEqual(synth.await_count, 5)
