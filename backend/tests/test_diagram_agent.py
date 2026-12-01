from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.diagram_agent import Draft
from app.main import app
from postgres_support import use_postgres


BASE = "/api/profile-demo"
API = BASE + "/diagrams"
ER = {
    "kind": "er",
    "title": "借阅模型",
    "nodes": [
        {"id": "reader", "kind": "entity", "label": "读者", "attributes": [{"type": "int", "name": "reader_id", "key": "PK"}]},
        {"id": "loan", "kind": "entity", "label": "借阅记录"},
    ],
    "edges": [{"source": "reader", "target": "loan", "label": "发起", "source_cardinality": "1", "target_cardinality": "0..*"}],
}


class DiagramAgentTests(TestCase):
    def setUp(self):
        use_postgres(self)
        self.client = self.sign_in("diagram-author")

    def sign_in(self, username: str) -> TestClient:
        client = self.enterContext(TestClient(app))
        credentials = {"username": username, "password": "temporary-diagram-password"}
        self.assertEqual(client.post(BASE + "/register", json=credentials).status_code, 204)
        self.assertEqual(client.post(BASE + "/login", json=credentials).status_code, 204)
        return client

    def test_draft_and_missing_cardinality(self):
        draft = Draft.model_validate({"graph": ER, "reason": "需要描述实体和数据关系。"})
        with patch("app.diagram_agent.request_json", return_value=draft) as model:
            response = self.client.post(API + "/draft", json={"description": "说明读者和借阅记录的关系"})
        self.assertEqual(response.status_code, 200, response.text)
        model.assert_awaited_once()
        self.assertEqual(response.json()["graph"]["kind"], "er")
        incomplete = {**ER, "edges": [{**ER["edges"][0], "target_cardinality": None}]}
        result = self.client.post(API + "/compile", json=incomplete)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIsNone(result.json()["code"])
        self.assertIn("基数", result.json()["issues"][0])
        valid = self.client.post(API + "/compile", json=ER).json()
        self.assertIn('n1 ||..o{ n2 : "发起"', valid["code"])
        self.assertEqual(valid["issues"], [])

    def test_uml_endpoint_validation_and_document_ownership(self):
        invalid = {
            "kind": "usecase", "title": "借阅系统",
            "nodes": [{"id": "a", "kind": "actor", "label": "读者"}, {"id": "b", "kind": "usecase", "label": "借阅"}],
            "edges": [{"source": "a", "target": "b", "kind": "include"}],
        }
        self.assertIn("起点或终点", self.client.post(API + "/compile", json=invalid).json()["issues"][0])
        graph = {**invalid, "edges": [{"source": "a", "target": "b"}]}
        code = self.client.post(API + "/compile", json=graph).json()["code"]
        self.assertTrue(code.startswith("usecase-beta"))
        url = f"{API}/documents/{uuid4()}"
        data = {"graph": graph, "code": code, "description": "课程设计用例"}
        response = self.client.put(url, json=data)
        self.assertEqual(response.status_code, 200, response.text)
        original = response.json()
        self.assertEqual(original["revision"], 1)
        self.assertEqual(self.client.put(url, json=data).json(), original)
        self.assertEqual(self.client.get(url).json(), original)
        self.assertEqual(self.client.get(API + "/documents").json()[0]["title"], "借阅系统")
        self.assertEqual(self.client.put(url, json={**data, "revision": 1, "description": "已修改"}).json()["revision"], 2)
        self.assertEqual(self.client.put(url, json={**data, "revision": 1}).status_code, 409)
        stranger = self.sign_in("diagram-other")
        self.assertEqual(stranger.get(API + "/documents").json(), [])
        self.assertEqual(stranger.get(url).status_code, 404)
        self.assertEqual(stranger.put(url, json=data).status_code, 404)
        self.assertEqual(stranger.delete(url).status_code, 404)
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.get(API + "/documents").json(), [])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.put(url, json={**data, "revision": 2}).status_code, 404)
