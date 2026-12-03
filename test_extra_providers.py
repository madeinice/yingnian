"""Offline contract tests for optional model providers. No live accounts or bills."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import extra_providers as extra


class CloudAdaptersTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(extra.http.client, "HTTPSConnection")
        self.connect = patcher.start()
        self.addCleanup(patcher.stop)
        self.connection = self.connect.return_value
        self.response = self.connection.getresponse.return_value
        self.response.status = 200
        self.config = {"apiKey":"test-key-only", "endpoint":"https://unused.invalid"}

    def response_data(self, body):
        self.response.read.return_value = json.dumps(body).encode()

    def request(self):
        args, opts = self.connection.request.call_args
        host = self.connect.call_args.args[0]
        return host, *args, opts

    def test_metadata_discovery_no_material_or_key_disclosure(self):
        self.response_data({"data":[{"id":"model-x"}]})
        status = extra.probe("deepseek", dict(self.config, text="PRIVATE"))
        self.assertTrue(status["connected"])
        self.assertEqual(status["model"], "model-x")
        self.assertNotIn("test-key-only", str(status))
        host, method, path, opts = self.request()
        self.assertEqual((host,method,path), ("api.deepseek.com","GET","/models"))
        self.assertIsNone(opts["body"])
        self.assertEqual(opts["headers"]["Authorization"], "Bearer test-key-only")
        self.assertFalse(extra.probe("deepseek", dict(self.config, model="unknown"))["connected"])

    def test_ark_filters_and_accepts_private_bot_and_endpoint_ids(self):
        self.response_data({"data":[{"id":"image", "domain":"ImageGeneration"},
                                   {"id":"vision", "modalities":{"output_modalities":["image"]}},
                                   {"id":"text", "domain":"LLM"}]})
        self.assertEqual(extra.probe("doubao", self.config)["models"], ["text"])
        for model in ("ep-test","bot-test"):
            result = extra.probe("doubao", dict(self.config, model=model))
            self.assertEqual(result["model"], model)
            self.assertTrue(result["connected"])
            self.assertEqual(self.request()[:3], ("ark.cn-beijing.volces.com","GET","/api/v3/models"))
            if model.startswith("bot-"):
                self.assertIn("工具", result["location"])

    def test_chat_json_and_bot_paths(self):
        self.response_data({"choices":[{"message":{"content":'{"summary":"ok"}'}}]})
        for provider, model, expected in [("deepseek","text","/chat/completions"),
                                          ("doubao","ep-test","/api/v3/chat/completions"),
                                          ("doubao","bot-test","/api/v3/bots/chat/completions")]:
            self.assertEqual(extra.infer(provider,self.config,model,"系统",'{"匿名":"汇总"}',{"type":"object"}), {"summary":"ok"})
            host, method, path, opts = self.request()
            self.assertEqual((host,method,path), (extra.CLOUD[provider][0],"POST",expected))
            body = json.loads(opts["body"])
            self.assertEqual(body["messages"][1], {"role":"user","content":'{"匿名":"汇总"}'})
            self.assertEqual("response_format" in body, provider == "deepseek")
            self.assertEqual(body["model"], model)
            self.assertNotIn("test-key-only", str(body))

    def test_scope_limited_ark_keys_can_target_a_named_endpoint_but_cannot_skip_auth(self):
        self.response.status = 403
        for model in ("ep-named","bot-named"):
            status = extra.probe("doubao", dict(self.config, model=model))
            self.assertTrue(status["connected"])
            self.assertFalse(status["verified"])
            self.assertIn("确认分析时验证", status["detail"])
            with self.assertRaises(extra._ServiceError):
                extra.infer("doubao", self.config, model, "sys","{}",{})
        self.assertFalse(extra.probe("doubao", self.config)["connected"])
        self.assertFalse(extra.probe("doubao", dict(self.config, model="generic"))["connected"])
        self.response.status = 401
        self.assertFalse(extra.probe("doubao", dict(self.config,model="bot-named"))["connected"])

    def test_keys_and_remote_failures_do_not_leak(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(extra.probe("deepseek", {})["connected"])
            self.assertFalse(extra.probe("deepseek", {"apiKey":"a\nb"})["connected"])
            self.connect.assert_not_called()
        with patch.dict(os.environ, {"ARK_API_KEY":"ark-env-value"}, clear=True):
            self.response_data({"data":[{"id":"access"}]})
            self.assertTrue(extra.probe("doubao", {})["connected"])
            self.assertEqual(self.request()[3]["headers"]["Authorization"], "Bearer ark-env-value")
            self.assertFalse(extra.probe("deepseek", {})["connected"])
        self.response_data({"error":"private-prompt-or-server-echo"})
        for status in (302,401,403,429,500):
            with self.subTest(status=status):
                self.response.status = status
                self.connect.reset_mock()
                result = extra.probe("deepseek", self.config)
                self.assertFalse(result["connected"])
                self.assertNotIn("private-prompt", result["detail"])
                self.assertNotIn("test-key", result["detail"])
                self.assertEqual(self.connect.call_count,1)
        self.connection.getresponse.side_effect = TimeoutError()
        self.assertIn("超时", extra.probe("deepseek", self.config)["detail"])

    def test_invalid_response_is_not_a_report(self):
        for data in ({}, {"choices":[{"message":{"content":"plain unstructured result"}}]}):
            self.response_data(data)
            with self.assertRaises(RuntimeError):
                extra.infer("doubao", self.config, "ep-test", "sys", "data", {})


class WorkBuddyAdapterTest(unittest.TestCase):
    def test_actual_subprocess_stdin_and_no_tools_or_other_secrets(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder)/"demo_cli.py"
            script.write_text(
                "import sys,os,json\n"
                "assert not os.environ.get('DEEPSEEK_API_KEY')\n"
                "assert not os.environ.get('ARK_API_KEY')\n"
                "assert os.listdir('.')==[]\n"
                "args=sys.argv[1:]\n"
                "if args==['--help']:\n"
                f" print({' '.join(extra.WORKBUDDY_FLAGS)!r})\n"
                "else:\n"
                " assert args[args.index('--tools')+1]==''\n"
                " assert '--strict-mcp-config' in args and '--no-session-persistence' in args and '-y' not in args\n"
                " assert '--model' not in args\n"
                " assert json.loads(args[args.index('--settings')+1])['disableAllHooks']\n"
                " data=sys.stdin.buffer.read().decode('utf-8')\n"
                " assert 'PRIVATE_EVIDENCE' in data and 'PRIVATE_EVIDENCE' not in str(args)\n"
                " print(json.dumps([{'type':'assistant'}, {'type':'result','subtype':'success','is_error':False,'result':json.dumps({'summary':'ok'})}]))\n",
                encoding="utf-8")
            with patch.object(extra,"_buddy_command", return_value=[sys.executable,str(script)]), \
                 patch.dict(os.environ, {"DEEPSEEK_API_KEY":"isolated","ARK_API_KEY":"isolated"}):
                status = extra.probe("workbuddy", {})
                self.assertTrue(status["connected"])
                self.assertEqual(status["model"], "")
                self.assertIn("权限在分析时验证", status["detail"])
                self.assertEqual(extra.infer("workbuddy",{},"","sys","PRIVATE_EVIDENCE",{}), {"summary":"ok"})

    def test_unavailable_or_legacy_cli(self):
        with patch.object(extra, "_buddy_command", return_value=[]):
            self.assertFalse(extra.probe("workbuddy", {})["connected"])
        with patch.object(extra, "_buddy_command", return_value=["codebuddy"]), \
             patch.object(extra.subprocess, "run", return_value=Mock(stdout=b"--print --tools",returncode=0)):
            self.assertFalse(extra.probe("workbuddy", {})["connected"])

    def test_windows_npm_shim_resolves_package_without_shell(self):
        with tempfile.TemporaryDirectory() as folder:
            npm = Path(folder)
            package = npm/"node_modules/@tencent-ai/codebuddy-code"
            package.mkdir(parents=True)
            target = package/'cli.mjs'
            target.touch()
            manifest = package/'package.json'
            manifest.write_text(json.dumps({"name":"@tencent-ai/codebuddy-code","bin":{"codebuddy":"cli.mjs"}}))
            with patch.object(extra.shutil, "which", return_value="node.exe"):
                self.assertEqual(extra._windows_cli(npm/"codebuddy.cmd"), ["node.exe", str(target.resolve())])
                bin_dir = package/"bin"
                bin_dir.mkdir()
                published_bin = bin_dir/"codebuddy"
                published_bin.write_bytes(b"#!/usr/bin/env node\n")
                manifest.write_text(json.dumps({"name":"@tencent-ai/codebuddy-code","bin":{"codebuddy":"bin/codebuddy"}}))
                self.assertEqual(extra._windows_cli(npm/"codebuddy.cmd"), ["node.exe", str(published_bin.resolve())])
                manifest.write_text(json.dumps({"name":"other-package","bin":"cli.mjs"}))
                self.assertEqual(extra._windows_cli(npm/"codebuddy.cmd"), [])

if __name__ == "__main__":
    unittest.main()
