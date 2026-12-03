"""映年 · 本机年度复盘服务。"""
import argparse
import base64
import binascii
import hmac
import hashlib
import http.client
import io
import json
import os
import secrets
import sqlite3
import threading
import time
import uuid
import webbrowser
import zipfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

import agents_backend
import ledger

ROOT = Path(__file__).resolve().parent
APP_ID = "yingnian-local-v1"
BUILD = "offline-reviews-4"
DEFAULT_PORT = 43157
MAX_BODY = 35 * 1024 * 1024
DEFAULT_CONFIG = {"provider": "local", "endpoint": "", "model": ""}


def database(path):
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def load_config(path):
    with database(path) as db:
        row = db.execute("SELECT value FROM settings WHERE key='agent'").fetchone()
    return config_fields(json.loads(row[0])) if row else dict(DEFAULT_CONFIG)


def config_fields(value):
    if not isinstance(value, dict):
        raise ValueError("连接配置格式有误。")
    config = {key: str(value.get(key, default)).strip() for key, default in DEFAULT_CONFIG.items()}
    if config["provider"] not in agents_backend.PROVIDERS:
        raise ValueError("请选择支持的分析方式。")
    if config["provider"] not in {"ollama", "compatible"}:
        config["endpoint"] = ""
    if any(len(v) > 500 for v in config.values()):
        raise ValueError("连接设置过长。")
    return config


def document_text(body):
    if not str(body.get("name", "")).lower().endswith(".docx"):
        raise ValueError("请选择 DOCX 文档。")
    try:
        raw = base64.b64decode(body["data"], validate=True)
        if len(raw) > 10 * 1024 * 1024:
            raise ValueError("请选择 10 MB 以内的 DOCX。")
        with zipfile.ZipFile(io.BytesIO(raw)) as doc:
            part = doc.getinfo("word/document.xml")
            if part.file_size > 8 * 1024 * 1024:
                raise ValueError("文档内容过长，请按章节导入。")
            xml = doc.read(part)
        if b"<!DOCTYPE" in xml.upper():
            raise ValueError("无法读取这种文档结构。")
        root = ElementTree.fromstring(xml)
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paragraphs = ["".join(t.text or "" for t in p.iter(ns+"t")) for p in root.iter(ns+"p")]
        text = "\n".join(p for p in paragraphs if p.strip()).strip()
        if not text:
            raise ValueError("文档里没有可读取的文字。")
        return {"text": text}
    except (KeyError, TypeError, zipfile.BadZipFile, binascii.Error, ElementTree.ParseError, RuntimeError) as exc:
        raise ValueError("无法读取文档，请使用未加密的 DOCX，或直接粘贴文字。") from exc


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, port, data_dir):
        super().__init__(("127.0.0.1", port), Handler)
        # An in-place update can hand off the existing opaque token so already-open
        # tabs can still save their in-memory work. Normal launches get a fresh token.
        handoff = os.environ.pop("YINGNIAN_HANDOFF_TOKEN", "")
        self.session = handoff if len(handoff)==38 and all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in handoff) else secrets.token_urlsafe(28)
        self.agent_slots = threading.BoundedSemaphore(2)
        self.bill_jobs = {}
        self.jobs_lock = threading.Lock()
        self.settings_lock = threading.Lock()
        self.api_keys = {}
        data_dir.mkdir(parents=True, exist_ok=True)
        self.dbpath = data_dir / "yingnian.sqlite3"
        with database(self.dbpath) as db:
            db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS archive (id TEXT PRIMARY KEY, saved TEXT NOT NULL, body TEXT NOT NULL)")

    def runtime_config(self, value, *, allow_key=False):
        config = config_fields(value)
        provider = config["provider"]
        if provider in {"deepseek", "doubao"}:
            entered = value.get("apiKey", "") if allow_key else ""
            if not isinstance(entered, str) or len(entered) > 2048 or (entered and not all(33 <= ord(c) < 127 for c in entered)):
                raise ValueError("API Key 格式有误，请重新粘贴。")
            with self.settings_lock:
                key = entered or self.api_keys.get(provider)
            if key:
                config["apiKey"] = key
        return config

    def save_connection(self, config, status):
        public = config_fields(status)
        with self.settings_lock:
            with database(self.dbpath) as db:
                db.execute("INSERT OR REPLACE INTO settings VALUES ('agent',?)", (json.dumps(public),))
            self.api_keys.clear()
            if config.get("apiKey") and public["provider"] == config["provider"]:
                self.api_keys[config["provider"]] = config["apiKey"]

    def bill_job(self, job_id):
        with self.jobs_lock:
            job = self.bill_jobs.get(job_id)
            if not job or time.monotonic() - job["updated"] > 1800:
                self.bill_jobs.pop(job_id, None)
                return None
            return dict(job["reply"])

    def submit_bill_job(self, job_id, config, payload):
        # The same confirmed request may be retried if the browser misses the acknowledgement.
        signature = hashlib.sha256(json.dumps([config,payload],sort_keys=True,ensure_ascii=False).encode()).digest()
        with self.jobs_lock:
            now = time.monotonic()
            self.bill_jobs = {k:v for k,v in self.bill_jobs.items() if now-v["updated"] <= 1800}
            old = self.bill_jobs.get(job_id)
            if old:
                if old["signature"] != signature:
                    raise ValueError("此请求编号已用于不同的账单，请重新确认。")
                return dict(old["reply"])
            if not self.agent_slots.acquire(blocking=False):
                raise ValueError("已有两项分析正在进行，请稍后重试。")
            pending = {"id":job_id,"state":"running"}
            job = {"signature":signature,"reply":pending,"updated":now}
            self.bill_jobs[job_id] = job

        def work():
            try:
                result = agents_backend.analyze(config, "bills", payload)
                reply = {"id":job_id,"state":"done","answer":result}
            except (ValueError, RuntimeError, OSError) as exc:
                reply = {"id":job_id,"state":"failed","error":str(exc)[:1400]}
            except Exception:
                reply = {"id":job_id,"state":"failed","error":"Agent 未能生成可读取的报告，请重试或更换模型。"}
            finally:
                self.agent_slots.release()
            with self.jobs_lock:
                job.update(reply=reply, updated=time.monotonic())

        try:
            threading.Thread(target=work,daemon=True).start()
        except RuntimeError:
            with self.jobs_lock:
                self.bill_jobs.pop(job_id, None)
            self.agent_slots.release()
            raise
        return pending


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def output(self, code, data, mime="application/json; charset=utf-8"):
        if isinstance(data, (dict, list)):
            data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def access(self, protected):
        local = f"127.0.0.1:{self.server.server_port}"
        origin = self.headers.get("Origin")
        permitted = self.headers.get("Host") == local and origin in (None, "http://"+local)
        if protected:
            permitted = permitted and hmac.compare_digest(self.headers.get("X-Yingnian-Session",""), self.server.session)
        if not permitted:
            self.output(403, {"error": "请从本机映年窗口重新打开。"})
        return permitted

    def do_GET(self):
        path = urlsplit(self.path).path
        if not self.access(path.startswith("/api/") and path != "/api/health"):
            return
        if path == "/api/health":
            return self.output(200, {"app": APP_ID,"build":BUILD})
        if path.startswith("/api/bill-jobs/"):
            result = self.server.bill_job(path.rsplit("/",1)[-1])
            if result is None:
                return self.output(404, {"error":"找不到这次分析。服务可能已重启，或报告已过期，请重新分析。"})
            return self.output(200, result)
        if path == "/api/config":
            return self.output(200, load_config(self.server.dbpath))
        if path == "/api/archive":
            with database(self.server.dbpath) as db:
                rows = db.execute("SELECT id,saved,body FROM archive ORDER BY saved DESC").fetchall()
            return self.output(200, {"records":[dict(json.loads(r["body"]), id=r["id"], saved=r["saved"]) for r in rows]})
        if path == "/":
            page = (ROOT/"static"/"index.html").read_text(encoding="utf-8-sig")
            return self.output(200, page.replace("__SESSION__", self.server.session).encode(), "text/html; charset=utf-8")
        pieces = unquote(path).strip("/").split("/")
        if len(pieces) == 2 and pieces[0] in {"static","samples"} and all(c not in pieces[1] for c in ("\\",":","..","\0")):
            file = ROOT / pieces[0] / pieces[1]
            types = {".js":"application/javascript; charset=utf-8", ".css":"text/css; charset=utf-8", ".jpg":"image/jpeg", ".csv":"text/csv; charset=utf-8"}
            if file.is_file() and file.suffix in types:
                return self.output(200, file.read_bytes(), types[file.suffix])
        self.output(404, {"error": "页面不存在。"})

    def do_POST(self):
        if not self.access(True):
            return
        try:
            size = int(self.headers.get("Content-Length","0"))
            if self.headers.get_content_type() != "application/json":
                return self.output(415, {"error":"需要 JSON 请求。"})
            if size < 1 or size > MAX_BODY:
                return self.output(413, {"error":"文件过大，请分批导入。"})
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("请求格式有误。")
            result = self.dispatch(urlsplit(self.path).path, body)
            self.output(200, result)
        except (ValueError, KeyError, TypeError, RuntimeError, OSError, sqlite3.Error) as exc:
            self.output(400, {"error": str(exc)[:1400] or "操作未完成，请重试。"})
        except Exception:
            self.output(500, {"error":"本次操作未完成。请检查文件和连接后重试。"})

    def dispatch(self, path, body):
        dbpath = self.server.dbpath
        if path == "/api/agent":
            public = body["config"] if "config" in body else load_config(dbpath)
            config = self.server.runtime_config(public, allow_key=True)
            status = agents_backend.discover(config)
            if body.get("save") is True and status.get("connected"):
                self.server.save_connection(config, status)
            return status
        if path == "/api/document":
            return document_text(body)
        if path == "/api/ledger":
            return ledger.summarize(body.get("files", []), body.get("overrides", {}))
        if path in ("/api/analyze","/api/bill-jobs"):
            config = self.server.runtime_config(body.get("config", DEFAULT_CONFIG))
            if config["provider"] == "auto" or (config["provider"] != "local" and body.get("confirmed") is not True):
                raise ValueError("请先确认实际处理服务和发送内容。")
            kind, payload = body.get("kind"), body.get("payload")
            if kind not in {"story","bills"} or not isinstance(payload, dict):
                raise ValueError("请选择经历或账单分析。")
            if len(json.dumps(payload,ensure_ascii=False)) > 250000:
                raise ValueError("本次资料过长，请按年度或部分经历拆分。")
            if path == "/api/bill-jobs":
                if kind != "bills":
                    raise ValueError("请选择消费账单。")
                job_id = str(uuid.UUID(str(body.get("requestId",""))))
                return self.server.submit_bill_job(job_id, config, payload)
            if not self.server.agent_slots.acquire(blocking=False):
                raise ValueError("已有两项分析正在进行，请稍后重试。")
            try:
                return agents_backend.analyze(config, kind, payload)
            finally:
                self.server.agent_slots.release()
        if path == "/api/archive":
            entry = {k:body.get(k) for k in ("year","title","plan","report","source","summary") if k in body}
            if not all(isinstance(entry.get(k),str) and entry[k].strip() for k in ("year","title","plan")):
                raise ValueError("请选择年份并填写行动。")
            if len(json.dumps(entry,ensure_ascii=False))>500000:
                raise ValueError("归档资料过长。")
            identity = body.get("id") or str(uuid.uuid4())
            saved = datetime.now().astimezone().isoformat(timespec="microseconds")
            with database(dbpath) as db:
                db.execute("INSERT OR REPLACE INTO archive VALUES(?,?,?)",(identity,saved,json.dumps(entry,ensure_ascii=False)))
            return {"id":identity, "saved":saved}
        if path == "/api/quit":
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return {"stopped":True}
        raise ValueError("未知操作。")


def existing(port):
    try:
        conn = http.client.HTTPConnection("127.0.0.1",port,timeout=1)
        conn.request("GET","/api/health")
        return json.loads(conn.getresponse().read(512)).get("app")==APP_ID
    except (ValueError,OSError,http.client.HTTPException,AttributeError):
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--data-dir", type=Path, default=Path(os.environ.get("LOCALAPPDATA",Path.home()))/"映年")
    parser.add_argument("--open", action="store_true")
    args=parser.parse_args()
    try:
        server = LocalServer(args.port,args.data_dir)
    except OSError:
        if args.open and existing(args.port):
            webbrowser.open(f"http://127.0.0.1:{args.port}/")
            return
        raise
    if args.open:
        threading.Timer(0.2, lambda:webbrowser.open(f"http://127.0.0.1:{server.server_port}/")).start()
    with server:
        server.serve_forever(poll_interval=.25)


if __name__ == "__main__":
    main()
