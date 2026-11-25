from base64 import b64decode
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from pptx import Presentation
from sqlalchemy import text

from app.main import app
from app.presentation_agent.chart_input import charts_from_history
from app.presentation_agent.models import Message, Outline, OutlineReply, Section
from app.presentation_agent.template_library import named_styles
from app.presentation_agent.template_types import TemplateStyle
from postgres_support import use_postgres


PIXEL = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+iL14AAAAASUVORK5CYII=")


class PresentationTemplateTests(TestCase):
    def test_style_negation_and_charts_only_use_valid_student_data(self) -> None:
        self.assertEqual(named_styles("不要科技风，改用国风"), ("ink", {"tech"}))
        charts = charts_from_history([
            Message(role="assistant", content="第4页图表：样本 A=5，样本 B=7"),
            Message(role="user", content="第3页图表：上期=-2%、本期=5.25%\n第4页图表：样本 A=5%，样本 B=7"),
        ], last_page=4)
        self.assertEqual(set(charts), {3})
        self.assertEqual(charts[3].values, [-2, 5.25])
        self.assertEqual(charts[3].unit, "%")

    def test_template_and_chart_survive_text_edits_and_historical_download(self) -> None:
        engine = use_postgres(self)
        folder = Path(self.enterContext(TemporaryDirectory()))
        asset = sha256(PIXEL).hexdigest() + ".png"
        (folder / "covers").mkdir()
        (folder / "covers" / asset).write_bytes(PIXEL)
        settings = SimpleNamespace(presentation_template_dir=folder, dashscope_embedding_model="fixture")
        self.enterContext(patch("app.presentation_agent.template_library.get_settings", return_value=settings))
        theme = TemplateStyle(
            slug="minimal", name="简约风", tagline="暖白", version=1, cover_asset=asset,
            cover_layout="split", agenda_layout="editorial", body_layout="editorial", chart_type="column",
            background="#F7F5EF", foreground="#1B211D", muted="#505A50", accent="#485F3D",
            divider="#CBD1C3", panel="#EBEFE5", cover_background="#F7F5EF", cover_foreground="#1B211D",
            cover_accent="#485F3D", emphasis_background="#2D3F31", emphasis_foreground="#F7F5EF", emphasis_accent="#C8D7BE",
        )
        alternate = theme.model_copy(update={
            "slug": "tech", "name": "科技风", "cover_layout": "image", "body_layout": "rail", "chart_type": "line",
        })
        with engine.begin() as connection:
            for style in (theme, alternate):
                connection.execute(text("""
                    INSERT INTO presentation_templates
                        (slug, version, description, specification, source_sha256, source_filename, embedding_model, embedding)
                    VALUES (:slug, 1, :name, CAST(:specification AS jsonb), :sha, 'fixture.pptx', 'fixture', CAST(:vector AS vector))
                """), {
                    "slug": style.slug, "name": style.name, "specification": style.model_dump_json(),
                    "sha": "0" * 64, "vector": str([1, *([0] * 1023)]),
                })
        client = self.enterContext(TestClient(app))
        root = "/api/profile-demo"
        api = root + "/presentation"
        credentials = {"username": "template-test", "password": "temporary-check"}
        self.assertEqual(client.post(root + "/register", json=credentials).status_code, 204)
        self.assertEqual(client.post(root + "/login", json=credentials).status_code, 204)
        catalog = client.get(api + "/templates").json()
        self.assertEqual({item["slug"] for item in catalog}, {"minimal", "tech"})
        self.assertTrue(all(item["cover_asset"] == asset for item in catalog))
        thumb = client.get(f"{api}/templates/covers/{asset}?thumbnail=true")
        self.assertEqual(thumb.headers["content-type"], "image/jpeg")
        self.assertTrue(thumb.content.startswith(bytes.fromhex("ffd8")))
        first = client.post(api + "/threads").json()
        outline = Outline(title="练习反馈", sections=[Section(title="进度", topics=["每周练习完成量"])])
        thread = f"{api}/threads/{first['id']}"
        with patch("app.presentation_agent.router.plan_outline", return_value=OutlineReply(message="已拟好大纲。", outline=outline)):
            planned = client.post(thread + "/messages", json={
                "revision": first["revision"], "mode": "outline", "message": "用简约风。\n第3页图表：上期=8，本期=15",
            })
        self.assertEqual(planned.status_code, 200, planned.text)
        self.assertEqual(planned.json()["template_hint"]["slug"], "minimal")
        confirmed = {"revision": planned.json()["workspace"]["revision"], "confirmed_outline": outline.model_dump()}
        with patch("app.presentation_agent.router.write_deck", return_value=[["测试通过率 99%", "每周回顾"]]) as writer:
            self.assertEqual(client.post(thread + "/decks", json=confirmed).status_code, 422)
            self.assertEqual(client.post(thread + "/decks", json={**confirmed, "template_id": "unknown"}).status_code, 422)
            writer.assert_not_called()
            generated = client.post(thread + "/decks", json={**confirmed, "template_id": "tech"})
            writer.assert_awaited_once()
        self.assertEqual(generated.status_code, 201, generated.text)
        self.assertEqual(generated.json()["deck"]["template"]["slug"], "tech")
        self.assertNotIn("99%", generated.text)
        self.assertIn("最高，为 15", generated.text)
        current = generated.json()
        with_chart = client.post(thread + "/messages", json={
            "revision": current["revision"], "mode": "revise", "message": "第3页图表：上期=12，本期=18",
        })
        self.assertEqual(with_chart.status_code, 200, with_chart.text)
        self.assertIn("最高，为 18", with_chart.text)
        current = with_chart.json()["workspace"]
        edited = client.put(thread + "/text", json={
            "revision": current["revision"], "field": "point.0.1", "value": "修改后的小结",
        }).json()
        old = edited["deck"]
        styled = client.post(thread + "/design", json={"revision": edited["revision"], "template_id": "minimal"})
        self.assertEqual(styled.status_code, 200, styled.text)
        new = styled.json()["deck"]
        self.assertEqual(new["template"]["slug"], "minimal")
        self.assertEqual(client.get(f"{api}/decks/{old['id']}").json(), old)
        self.assertEqual(client.get(f"{api}/templates/covers/{asset}").content, PIXEL)
        pptx = client.get(f"{api}/decks/{new['id']}/download")
        self.assertEqual(pptx.status_code, 200, pptx.text[:100] if pptx.status_code != 200 else "")
        slide = Presentation(BytesIO(pptx.content)).slides[2]
        self.assertIn("修改后的小结", [shape.text for shape in slide.shapes if shape.has_text_frame])
        chart = next(shape.chart for shape in slide.shapes if shape.has_chart)
        self.assertEqual(list(chart.series[0].values), [12, 18])
