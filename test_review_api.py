"""Exercise the desktop HTTP API against isolated files and synthetic provider replies."""
import base64
import gc
import http.client
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid

import extra_providers
import server


class ReviewApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        env = patch.dict(os.environ, {"ARK_API_KEY": "", "DEEPSEEK_API_KEY": "", "YINGNIAN_HANDOFF_TOKEN": ""})
        env.start()
        self.addCleanup(env.stop)
        self.start()
        self.addCleanup(self.stop)
        # Tests have no reason to contact a provider or inspect a real CLI.
        mock_cloud = patch.object(extra_providers, "_cloud", side_effect=self.cloud_reply)
        self.cloud = mock_cloud.start()
        self.addCleanup(mock_cloud.stop)
        self.sent = []

    def start(self):
        self.app = server.LocalServer(0, self.folder)
        self.thread = threading.Thread(target=self.app.serve_forever, kwargs={"poll_interval": .02})
        self.thread.start()

    def stop(self):
        self.app.shutdown()
        self.thread.join(timeout=5)
        self.app.server_close()
        gc.collect()  # Release sqlite statement caches before Windows removes the temporary directory.

    def request(self, path, data=None, expected=200):
        conn = http.client.HTTPConnection("127.0.0.1", self.app.server_port, timeout=3)
        headers = {"X-Yingnian-Session": self.app.session, "Content-Type": "application/json"}
        try:
            conn.request("GET" if data is None else "POST", path,
                         None if data is None else json.dumps(data).encode(), headers)
            res = conn.getresponse()
            result = json.loads(res.read())
            self.assertEqual(res.status, expected, result)
            return result
        finally:
            conn.close()

    def cloud_reply(self, provider, key, path, body=None):
        # The fake identifiers and credentials are test fixtures, not real accounts.
        if key != f"fixture-{provider}-key":
            raise RuntimeError("模拟服务拒绝当前凭据。")
        if path == "/models":
            return {"data": [{"id": provider + "-fixture"}]}
        payload = json.loads(body["messages"][1]["content"])
        self.sent.append((provider, path, payload))
        fact = payload["text"]
        result = dict(title="演示片名", tagline="演示", quote=fact, reason="摘自经历",
                      question="下一步做什么？", action="试一次", insights=[
                          {"title": name, "body": "演示建议", "evidence": fact}
                          for name in ("投入", "卡点", "继续", "方向")])
        return {"choices": [{"message": {"content": json.dumps(result)}}]}

    def connect(self, provider, *, save=False, key="", model=""):
        return self.request("/api/agent", {"save": save, "config": {
            "provider": provider, "apiKey": key, "model": model}})

    def test_default_and_spending_flow_need_no_agent(self):
        self.assertEqual(self.request("/api/config")["provider"], "local")
        self.assertTrue(self.connect("local")["connected"])
        files = [{"name": p.name, "data": base64.b64encode(p.read_bytes()).decode()} for p in
                 sorted(Path(__file__).with_name("samples").glob("*.csv"))]
        report = self.request("/api/ledger", {"files": files})
        self.assertIn("6,830 元", report["localReport"]["summary"])
        self.assertIn("合计", report["localReport"]["findings"][0]["body"])
        job = {"kind": "bills", "payload": report["analysisInput"], "requestId": str(uuid.uuid4())}
        self.assertEqual(self.request("/api/bill-jobs", job)["id"], job["requestId"])
        deadline = time.monotonic() + 4
        while True:
            result = self.request("/api/bill-jobs/" + job["requestId"])
            if result["state"] != "running" or time.monotonic() >= deadline:
                break
            time.sleep(.02)
        self.assertEqual(result["state"], "done", result)
        self.assertEqual(result["answer"]["provider"], "local")
        self.assertEqual(result["answer"]["result"], report["localReport"])
        self.assertEqual(self.request("/api/bill-jobs", job), result)
        self.cloud.assert_not_called()

    def test_story_reveal_and_archive_through_http(self):
        story = "下班的时间做出了几条视频。明年希望每周一条。"
        response = self.request("/api/analyze", {"kind": "story", "payload": {"year": "2026", "text": story}})
        self.assertEqual(response["provider"], "local")
        self.assertEqual(response["result"]["title"], "下班后的镜头")
        self.assertTrue(all(item["evidence"] in story for item in response["result"]["insights"]))
        saved = self.request("/api/archive", {"year": "2026", "title": response["result"]["title"],
                             "source": story, "plan": response["result"]["action"], "report": response})
        record, = self.request("/api/archive")["records"]
        self.assertEqual((record["id"], record["report"]), (saved["id"], response))
        self.cloud.assert_not_called()

    def test_required_confirmation_happens_before_contacting_providers(self):
        story = {"kind":"story", "payload":{"text":"试做了一个小样。"}}
        for provider in ("deepseek", "doubao", "workbuddy", "codex", "compatible", "ollama"):
            with self.subTest(provider=provider):
                for flag in (False, "true"):
                    result = self.request("/api/analyze", {**story, "config":{"provider":provider},
                                          "confirmed":flag}, expected=400)
                    self.assertIn("确认", result["error"])
                result = self.request("/api/bill-jobs", {"config":{"provider":provider}, "kind":"bills",
                                      "payload":{}, "requestId":str(uuid.uuid4())}, expected=400)
                self.assertIn("确认", result["error"])
        self.cloud.assert_not_called()

    def test_itemized_records_cannot_be_submitted_as_a_spending_summary(self):
        for kind, payload in (("bills", {"rows": []}),
                              ("story", {"text": "今年做了一条视频。", "bills": {"rows": []}})):
            response = self.request("/api/analyze", {"kind":kind, "payload":payload,
                                    "config":{"provider":"deepseek"}, "confirmed":True}, expected=400)
            self.assertIn("汇总", response["error"])
        self.cloud.assert_not_called()

    def test_keys_only_kept_in_memory_for_the_saved_provider(self):
        key = "fixture-deepseek-key"
        self.assertTrue(self.connect("deepseek", key=key)["connected"])
        self.assertEqual(self.request("/api/config")["provider"], "local")
        self.assertFalse(self.connect("deepseek")["connected"])
        status = self.connect("deepseek", key=key, save=True)
        self.assertTrue(status["connected"])
        self.assertNotIn(key, json.dumps(status))
        public = self.request("/api/config")
        self.assertEqual(public["provider"], "deepseek")
        self.assertNotIn("apiKey", public)
        self.assertFalse(self.connect("doubao")["connected"])
        self.assertFalse(self.connect("deepseek", key="fixture-rejected", save=True)["connected"])
        self.assertTrue(self.connect("deepseek")["connected"])
        self.assertEqual(self.sent, [])
        data = {"text":"这一年我做了一件手工。"}
        result = self.request("/api/analyze", {"kind":"story", "config":public, "payload":data, "confirmed":True})
        self.assertEqual(result["provider"], "deepseek")
        self.assertNotIn(key, json.dumps(result))
        self.assertEqual(self.sent, [("deepseek","/chat/completions",data)])
        ark = self.connect("doubao", key="fixture-doubao-key", model="bot-fixture", save=True)
        self.assertTrue(ark["connected"])
        self.assertFalse(self.connect("deepseek")["connected"])
        cloud_config = self.request("/api/config")
        self.assertEqual((cloud_config["provider"],cloud_config["model"]), ("doubao","bot-fixture"))
        self.request("/api/analyze", {"kind":"story", "config":cloud_config, "payload":data, "confirmed":True})
        self.assertEqual(self.sent[-1], ("doubao","/bots/chat/completions",data))
        self.stop()
        self.start()
        self.assertEqual(self.request("/api/config"), cloud_config)
        self.assertFalse(self.connect("doubao")["connected"])
        for p in self.folder.glob("yingnian.sqlite3*"):
            contents = p.read_bytes()
            self.assertNotIn(key.encode(), contents)
            self.assertNotIn(b"fixture-doubao-key", contents)

    def test_existing_archive_and_connection_survive_upgrade(self):
        old_config = {"provider":"codex", "endpoint":"", "model":"synthetic-old-model"}
        old_record = {"year":"2025","title":"旧片名","plan":"回顾一次","report":{"provider":"codex"}}
        self.stop()
        with sqlite3.connect(self.folder / "yingnian.sqlite3") as db:
            db.execute("INSERT INTO settings VALUES ('agent',?)", (json.dumps(old_config),))
            db.execute("INSERT INTO archive VALUES ('old','2025-12-31',?)", (json.dumps(old_record),))
        db.close()
        self.start()
        self.assertEqual(self.request("/api/config"), old_config)
        record, = self.request("/api/archive")["records"]
        self.assertEqual(record, {**old_record, "id":"old", "saved":"2025-12-31"})
        result = self.request("/api/analyze", {"kind":"story","config":{"provider":"local"},
                              "payload":{"text":"今年完成了匿名演示稿。"}})
        self.assertEqual(result["provider"], "local")
        self.assertEqual(self.request("/api/config"), old_config)
        self.cloud.assert_not_called()


if __name__ == "__main__":
    unittest.main()
