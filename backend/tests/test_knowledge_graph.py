from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text

from app.knowledge_graph import CATALOG, Graph, GraphDraft, GraphView, build_view, generate_graph
from app.main import app
from app.profile_demo.accounts import Account
from app.profile_demo.qwen import request_json
from app.prompt_refinement import RefinePrompt, RefinedPrompt, refine_prompt
from app.settings import Settings
from postgres_support import use_postgres


def demand_draft() -> GraphDraft:
    return GraphDraft.model_validate({
        "title": "供给与需求",
        "root_id": "market",
        "nodes": [
            {"id": "market", "name": "供给与需求", "parent_id": None, "parent_reason": None,
             "definition": "描述市场中购买与出售意愿的框架。", "key_points": ["价格影响交易量。", "均衡量取决于双方。"],
             "example": "用一周内的鸡蛋价格和成交量观察市场变化。"},
            {"id": "demand", "name": "需求", "parent_id": "market", "parent_reason": "需求表示买方。",
             "definition": "买方在各价格下愿意且能够购买的数量。", "key_points": ["需求是一组价格和数量的关系。", "收入会影响需求。"],
             "example": "水果涨价后，其他条件相同时，消费者可能减少购买。"},
            {"id": "supply", "name": "供给", "parent_id": "market", "parent_reason": "供给表示卖方。",
             "definition": "卖方在各价格下愿意且能够出售的数量。", "key_points": ["价格影响供给量。", "生产成本会影响供给。"],
             "example": "生产成本下降时，商家通常愿意按同一价格出售更多产品。"},
        ],
        "related": [{"source": "demand", "target": "supply", "kind": "compare", "reason": "分别描述买方与卖方的选择。"}],
    })


class CatalogTests(IsolatedAsyncioTestCase):
    async def test_refinement_uses_graph_guidance_and_preserves_draft_limits(self) -> None:
        account = Account(uuid4(), "graph-student")
        draft = "帮我学习数据结构，重点了解3种常见结构。"
        refined = RefinedPrompt(text="以数据结构为主题，围绕3种常见结构组织知识图谱，每一类展开其代表知识点。")
        with patch("app.prompt_refinement.request_json", return_value=refined) as request:
            response = await refine_prompt(RefinePrompt(scope="knowledge_graph", text=draft), account)
            with self.assertRaisesRegex(HTTPException, "最多 600 字"):
                await refine_prompt(RefinePrompt(scope="knowledge_graph", text="学" * 601), account)
        self.assertEqual(response, refined)
        self.assertEqual(request.await_count, 1)
        self.assertIn("展开代表性知识点", request.await_args.args[0])
        self.assertEqual(request.await_args.args[1]["draft"], draft)
        self.assertTrue(request.await_args.kwargs["stream"])

    async def test_creates_a_new_graph_from_an_arbitrary_topic(self) -> None:
        with patch("app.knowledge_graph.request_json", return_value=demand_draft()) as request:
            view = await generate_graph("从入门角度理解供给和需求")
        self.assertEqual(request.await_args.args[1], {"goal": "从入门角度理解供给和需求"})
        self.assertTrue(request.await_args.kwargs["stream"])
        self.assertEqual(view.root_id, "market")
        self.assertEqual([edge.kind for edge in view.relations], ["contains", "contains", "compare"])
        self.assertEqual(view.sources, [])
        self.assertIn("各价格", view.nodes[1].details.definition)

        invalid = demand_draft().model_dump()
        invalid["related"].append({
            "source": "demand", "target": "missing", "kind": "compare", "reason": "模型引用了未输出的节点。",
        })
        self.assertEqual(GraphDraft.model_validate(invalid).to_view(), view)
        invalid["nodes"][1]["parent_id"] = "supply"
        invalid["nodes"][2]["parent_id"] = "demand"
        with self.assertRaisesRegex(ValidationError, "层级不可成环"):
            GraphDraft.model_validate(invalid)

    async def test_streamed_json_joins_content_before_validating(self) -> None:
        expected = demand_draft()
        content = expected.model_dump_json()
        stream = MagicMock()
        stream.__aiter__.return_value = [
            SimpleNamespace(choices=[]),
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=content[:60]), finish_reason=None)]),
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=content[60:]), finish_reason="stop")]),
        ]
        with (
            patch("app.profile_demo.qwen.get_settings", return_value=Settings(dashscope_api_key="test-key")),
            patch("app.profile_demo.qwen.AsyncOpenAI") as client,
        ):
            complete = AsyncMock(return_value=stream)
            client.return_value.__aenter__.return_value.chat.completions.create = complete
            result = await request_json("生成图谱", {"goal": "供给和需求"}, GraphDraft, 2400, stream=True)
        self.assertEqual(result, expected)
        self.assertTrue(complete.await_args.kwargs["stream"])
        self.assertIn("JSON", complete.await_args.kwargs["messages"][0]["content"])
        self.assertEqual(complete.await_args.kwargs["response_format"], {"type": "json_object"})
        stream.__aexit__.assert_awaited_once()

    async def test_read_timeout_retries_once_with_a_smaller_graph_and_same_goal(self) -> None:
        timeout = HTTPException(504, "模型读取超时")
        with patch("app.knowledge_graph.request_json", side_effect=[timeout, demand_draft()]) as request:
            graph = await generate_graph("从例子理解市场均衡")
        self.assertEqual(graph.root_id, "market")
        first, retry = request.await_args_list
        self.assertEqual(first.args[1], retry.args[1])
        self.assertLess(retry.args[3], first.args[3])
        with patch("app.knowledge_graph.request_json", side_effect=timeout) as request:
            with self.assertRaisesRegex(HTTPException, "学习需求已保留"):
                await generate_graph("从例子理解市场均衡")
        self.assertEqual(request.await_count, 2)

    async def test_recommendation_uses_prerequisites_and_only_applicable_evidence(self) -> None:
        first = build_view(["implementation"], {})
        practiced = build_view(["implementation"], {"recursion": "demonstrated", "traversals": "demonstrated"})
        self.assertEqual(first.recommended_ids, ["binary_tree", "recursion"])
        self.assertEqual(practiced.recommended_ids, ["implementation"])
        comparison = build_view(["inorder", "postorder"], {})
        self.assertEqual(comparison.recommended_ids, ["inorder", "postorder"])
        self.assertNotIn("preorder", [node.id for node in comparison.nodes])

    async def test_catalog_validation_rejects_cycles_and_unknown_sources(self) -> None:
        cyclic = CATALOG.model_dump()
        cyclic["relations"].append({
            "source": "implementation", "target": "recursion", "kind": "prerequisite",
            "reason": "故意构造循环", "source_ids": ["recursion_notes"],
        })
        with self.assertRaisesRegex(ValidationError, "形成了循环"):
            Graph.model_validate(cyclic)
        no_source = CATALOG.model_dump()
        no_source["nodes"][0]["source_ids"] = ["missing"]
        with self.assertRaisesRegex(ValidationError, "缺失的资料引用"):
            Graph.model_validate(no_source)

    def test_course_overview_has_a_center_branches_and_detailed_nodes(self) -> None:
        overview = build_view([], {})
        self.assertEqual(overview.root_id, "data_structures")
        self.assertTrue({"binary_tree", "stack", "queue"} <= {
            edge.target for edge in overview.relations if edge.source == overview.root_id and edge.kind == "contains"
        })
        focused = build_view(["bst"], {})
        self.assertEqual([node.id for node in focused.nodes], ["data_structures", "binary_tree", "bst"])
        self.assertIn("左子树中所有键", focused.nodes[-1].details.definition)
        self.assertEqual(len(build_view(["data_structures"], {}).nodes), len(overview.nodes))

        legacy = focused.model_dump(exclude={"root_id"})
        legacy["version"] = "1.0"
        for node in legacy["nodes"]:
            node.pop("details")
        restored = GraphView.model_validate(legacy)
        self.assertEqual(restored.version, "1.0")
        self.assertIsNone(restored.root_id)


class KnowledgeGraphApiTests(TestCase):
    base = "/api/profile-demo"

    def sign_in(self, client: TestClient, username: str) -> None:
        credentials = {"username": username, "password": "temporary-check"}
        self.assertEqual(client.post(self.base + "/register", json=credentials).status_code, 204)
        self.assertEqual(client.post(self.base + "/login", json=credentials).status_code, 204)

    def test_snapshot_survives_reload_and_is_private(self) -> None:
        engine = use_postgres(self)
        client = self.enterContext(TestClient(app))
        self.sign_in(client, "graph-student")
        url = self.base + "/knowledge-graphs"
        overview = client.get(url + "/catalog")
        self.assertEqual(overview.status_code, 200, overview.text)
        self.assertEqual(overview.json()["root_id"], "data_structures")
        self.assertEqual(len(overview.json()["nodes"]), len(CATALOG.nodes))
        self.assertEqual(client.get(url + "/views").json(), [])
        request = {"request_id": str(uuid4()), "goal": "梳理供给和需求"}
        with patch("app.knowledge_graph.request_json", return_value=demand_draft()) as model:
            created = client.post(url + "/views", json=request)
            self.assertEqual(created.status_code, 201, created.text)
            result = created.json()
            self.assertEqual(result["graph"]["root_id"], "market")
            self.assertEqual(client.post(url + "/views", json=request).json(), result)
            self.assertEqual(model.await_count, 1)
            second = client.post(url + "/views", json={"request_id": str(uuid4()), "goal": "从例子理解市场"})
            self.assertEqual(second.status_code, 201, second.text)
        with engine.begin() as connection:
            connection.execute(text("UPDATE knowledge_graph_views SET created_at = NULL WHERE id = :id"), {"id": UUID(result["id"])})
        history = client.get(url + "/views")
        self.assertEqual(history.status_code, 200, history.text)
        summaries = history.json()
        self.assertEqual([item["id"] for item in summaries], [second.json()["id"], result["id"]])
        self.assertEqual(summaries[0]["title"], "供给与需求")
        self.assertIsNotNone(summaries[0]["created_at"])
        self.assertIsNone(summaries[1]["created_at"])
        conflict = client.post(url + "/views", json={**request, "goal": "其他主题"})
        self.assertEqual(conflict.status_code, 409)
        saved = f"{url}/views/{result['id']}"
        self.assertEqual(client.get(saved).json(), result)
        peer = self.enterContext(TestClient(app))
        self.sign_in(peer, "graph-peer")
        self.assertEqual(peer.get(url + "/views").json(), [])
        self.assertEqual(peer.get(saved).status_code, 404)
        self.assertEqual(peer.delete(saved).status_code, 404)
        self.assertEqual(client.delete(saved).status_code, 204)
        self.assertEqual(client.get(saved).status_code, 404)
        self.assertEqual([item["id"] for item in client.get(url + "/views").json()], [second.json()["id"]])
