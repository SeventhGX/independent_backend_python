import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import create_engine

from app.models.tables.databaseTables import Search_Record
from app.services.searchServ import AutoSummary, GeneralSearch, SearchPlan, Summary
from app.utils.config import settings

with patch.object(settings, "INITIALIZE_DB", False):
    from app.api.search.v1 import router
    from app.repositories import searchRepo
    from app.utils.auth import get_current_active_user


class GeneralSearchTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        Search_Record.__table__.create(engine)
        self.addCleanup(engine.dispose)
        self.enterContext(patch.object(searchRepo, "engine", engine))
        self.app = FastAPI()
        self.app.include_router(router)
        self.client = self.enterContext(TestClient(self.app))
        self.user = SimpleNamespace(id=uuid4())
        self.app.dependency_overrides[get_current_active_user] = lambda: self.user
        self.enterContext(patch.object(GeneralSearch, "_check_keys"))
        self.generate = self.enterContext(patch.object(GeneralSearch, "_generate", new_callable=AsyncMock))
        self.tool = self.enterContext(patch.object(GeneralSearch, "_tool_request", new_callable=AsyncMock))
        self.base = "/search/v1"

    def test_search_then_summarize_record(self):
        self.generate.side_effect = [
            SearchPlan.model_validate({"keywords": ["电池", "储能"], "options":
                {"count": 30, "after": "2024-01-01", "before": "2025-01-01", "need_content": True}}),
            AutoSummary(summary=None), Summary(summary="来自所选正文 [2]"),
        ]
        a, b = [{"url": f"https://example.com/{i}", "title": i, "snippet": "摘要"} for i in "ab"]
        self.tool.side_effect = [{"results": [a]}, {"results": [a, b]}, {"content": "完整的正文"}]
        opts = {"count": 1, "need_content": False, "localization": "::1", "ori_question": "原问题",
                "after": "2026-01-01", "languages": ["zh"], "sites": ["a.cn", "b.cn"],
                "exclude_sites": ["c.cn"], "exclude_words": ["广告"], "exact_phrases": ["锂电池"],
                "exclude_phrases": ["旧 型号"]}
        res = self.client.post(self.base + "/search", json={"question": "比较电池", "options": opts})
        self.assertEqual(res.status_code, 200, res.text)
        record = res.json()["data"]
        data = record["search_data"]
        self.assertIsNone(data["summary"])
        self.assertEqual([r["url"] for r in data["results"]], [a["url"], b["url"]])
        suffix = 'site:a.cn OR site:b.cn -site:c.cn "锂电池" -"旧 型号" -广告 lang:zh after:2026-01-01'
        self.assertEqual(self.tool.await_args_list, [call("search", {
            "query": f"{q} {suffix}", "count": 1, "ori_question": "原问题", "localization": "::1",
            "need_content": False,
        }) for q in ["电池", "储能"]])
        url = self.base + "/history/" + record["id"]
        self.assertEqual(self.client.post(url + "/summary", json={"result_ids": [3]}).status_code, 422)
        summary = self.client.post(url + "/summary", json={"result_ids": [2]}).json()["data"]
        self.tool.assert_awaited_with("fetch", {"url": b["url"]})
        sources = self.generate.await_args.args[1]["sources"]
        self.assertEqual([(s["id"], s["content"]) for s in sources], [(2, "完整的正文")])
        self.assertEqual(self.client.get(url).json()["data"]["selected_summary"], summary)
        self.assertEqual(self.client.patch(url + "/favorite", json={"favorite": True}).status_code, 200)
        self.assertTrue(self.client.get(url).json()["data"]["favorite"])
        self.assertEqual(self.client.delete(url).status_code, 200)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_explicit_query_and_upstream_failure(self):
        plan = SearchPlan.model_validate({"keywords": ["一", "二"], "options": {"sites": ["a.cn"]}})
        self.generate.side_effect = [plan, AutoSummary(summary="事实 [1]"), plan]
        self.tool.side_effect = [{"results": [{"url": "https://example.com", "title": "网页"}]}, {}]
        body = {"question": "问题", "options": {"query": "指定搜索词", "ori_question": None}}
        result = self.client.post(self.base + "/search", json=body).json()["data"]["search_data"]
        self.assertEqual(result["summary"], "事实 [1]")
        self.tool.assert_awaited_once_with("search", {"query": "指定搜索词"})
        self.assertEqual(self.client.post(self.base + "/search", json=body).status_code, 502)
        self.assertEqual(len(searchRepo.history(self.user.id)), 1)

    def test_private_history_and_fill_rule(self):
        other = searchRepo.create(uuid4(), "私有记录", {"results": []})
        url = f"{self.base}/history/{other.id}"
        for response in [self.client.get(url), self.client.delete(url),
                         self.client.patch(url + "/favorite", json={"favorite": True}),
                         self.client.post(url + "/summary", json={"result_ids": [1]})]:
            self.assertEqual(response.status_code, 404)
        self.tool.assert_not_awaited()
        ids = [searchRepo.create(self.user.id, str(i), {}).id for i in range(16)]
        for n in (0, 2, 7):
            for i in ids[:n]:
                searchRepo.favorite(self.user.id, i, True)
            rows = self.client.get(self.base + "/history").json()["data"]
            expected = ids[:n][::-1] + ids[n:][::-1][:max(5, 10-n)]
            self.assertEqual([r["id"] for r in rows], list(map(str, expected)))
        self.app.dependency_overrides.clear()
        self.assertEqual(self.client.get(self.base + "/history").status_code, 401)

    def test_query_limits_and_empty_results(self):
        for options in ({"count": 51}, {"localization": "not-an-ip"}, {"unknown": True},
                        {"query": "字" * 128, "languages": ["zh"]},
                        {"after": "2026-05-01", "before": "2026-01-01"}):
            with self.subTest(options=options):
                res = self.client.post(self.base + "/search", json={"question": "问题", "options": options})
                self.assertEqual(res.status_code, 422)
        self.generate.assert_not_awaited()
        self.generate.return_value = SearchPlan.model_validate({"keywords": ["查询"], "options": {}})
        self.tool.return_value = {"results": []}
        res = self.client.post(self.base + "/search", json={"question": "字" * 129})
        self.tool.assert_awaited_once_with("search", {"query": "查询"})
        self.generate.assert_awaited_once()
        data = res.json()["data"]["search_data"]
        self.assertEqual(data["results"], [])
        self.assertIsNone(data["summary"])
