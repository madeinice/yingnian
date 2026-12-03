"""Optional cloud APIs and the local Tencent WorkBuddy Code CLI."""
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


LABELS = {"deepseek": "DeepSeek", "doubao": "豆包 · 火山方舟", "workbuddy": "腾讯 WorkBuddy Code CLI"}
# Credentials are scoped to one service. Neither the browser nor a remote reply selects a hostname.
CLOUD = {
    "deepseek": ("api.deepseek.com", "", "DEEPSEEK_API_KEY"),
    "doubao": ("ark.cn-beijing.volces.com", "/api/v3", "ARK_API_KEY"),
}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_RESPONSE = 4_000_000
WORKBUDDY_FLAGS = ("--tools", "--strict-mcp-config", "--mcp-config", "--no-session-persistence",
                   "--settings", "--setting-sources", "--permission-mode", "--max-turns", "--output-format")


class _ServiceError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _model_id(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,239}", value) is not None


def _key(provider, config):
    key = config.get("apiKey") or os.environ.get(CLOUD[provider][2], "")
    if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,4096}", key.strip()):
        raise ValueError("请填写有效的 API Key，或在本机设置 " + CLOUD[provider][2] + " 后重启映年。")
    return key.strip()


def _cloud(provider, key, path, body=None):
    host, base, _ = CLOUD[provider]
    conn = http.client.HTTPSConnection(host, timeout=12 if body is None else 180)
    try:
        headers = {"Authorization": "Bearer " + key, "Accept": "application/json"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        conn.request("GET" if body is None else "POST", base + path, body=data, headers=headers)
        reply = conn.getresponse()
        if reply.status != 200:
            messages = {
                400: "请求未被接受，请核对模型或应用 ID 以及模型支持的接口。",
                401: "API Key 未通过验证，请在连接设置中重新填写。",
                402: "账号余额不足，请检查服务商账号。",
                403: "账号无权访问此资源，请核对密钥权限、模型或应用。",
                404: "找不到所选模型或应用，请核对 ID 和开通状态。",
                429: "服务商限制了本次请求，请检查额度或稍后重试。",
            }
            raise _ServiceError(reply.status, messages.get(reply.status, f"服务商返回 HTTP {reply.status}，请稍后重试。"))
        raw = reply.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise RuntimeError("服务商返回的数据过大。")
        decoded = json.loads(raw)
        if not isinstance(decoded, dict):
            raise RuntimeError("服务商返回的数据格式无法读取。")
        return decoded
    except TimeoutError:
        raise RuntimeError("等待服务商响应超时，请稍后重试。") from None
    except (OSError, http.client.HTTPException, ValueError):
        raise RuntimeError("无法读取服务商的 HTTPS 响应，请检查网络后重试。") from None
    finally:
        conn.close()


def _windows_cli(found):
    executable = Path(found)
    if executable.suffix.lower() == ".exe":
        return [str(executable)]
    # npm installs .cmd/.ps1 shims on Windows. Run the package's actual entry
    # with Node directly so private input never passes through a shell.
    package = executable.parent / "node_modules/@tencent-ai/codebuddy-code"
    try:
        metadata = json.loads((package / "package.json").read_text(encoding="utf-8-sig"))
        if metadata.get("name") != "@tencent-ai/codebuddy-code":
            return []
        entry = metadata["bin"]
        if isinstance(entry, dict):
            entry = entry["codebuddy"]
        target = (package / entry).resolve()
        if not target.is_relative_to(package.resolve()) or not target.is_file():
            return []
        if target.suffix.lower() == ".exe":
            return [str(target)]
        node = shutil.which("node.exe")
        is_node = target.suffix.lower() in (".js", ".cjs", ".mjs")
        if not target.suffix:
            with target.open("rb") as script:
                is_node = script.readline(80).strip() in (b"#!/usr/bin/env node", b"#!/usr/bin/node")
        if node and is_node:
            return [node, str(target)]
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        pass
    return []


def _buddy_command():
    for name in ("codebuddy", "cbc"):
        found = shutil.which(name)
        if found:
            command = _windows_cli(found) if os.name == "nt" else [found]
            if command:
                return command
    if os.name == "nt":
        native = Path.home() / ".local/bin/codebuddy.exe"
        if native.is_file():
            return [str(native)]
        if os.environ.get("APPDATA"):
            return _windows_cli(Path(os.environ["APPDATA"]) / "npm/codebuddy.cmd")
    return []


def _buddy_env():
    # Do not expose another provider's key, our local session, or inherited
    # debug / preload flags. Preserve the CLI's own authentication and OS paths.
    allowed = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR",
               "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
               "HOMEDRIVE", "HOMEPATH", "LANG", "LC_ALL", "COMSPEC", "PROGRAMFILES", "PROGRAMFILES(X86)",
               "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "CODEBUDDY_API_KEY", "CODEBUDDY_AUTH_TOKEN",
               "CODEBUDDY_INTERNET_ENVIRONMENT", "CODEBUDDY_BASE_URL"}
    return {k:v for k,v in os.environ.items() if k.upper() in allowed}


def probe(provider, config):
    """Check CLI capabilities or authenticate a metadata-only request; no model generation."""
    model = config.get("model") or ""
    if model and not _model_id(model):
        raise ValueError("模型或应用 ID 无效。")
    status = dict(provider=provider, agent=LABELS[provider], endpoint="", connected=False,
                  model=model, models=[], detail="", location="")
    if provider == "workbuddy":
        status["location"] = "本机 WorkBuddy CLI · 按 CLI 账号配置交给模型服务处理"
        command = _buddy_command()
        if not command:
            status["detail"] = "未找到 WorkBuddy Code CLI。请安装腾讯官方 CLI，在终端运行 codebuddy 完成登录。"
            return status
        status["endpoint"] = command[-1]
        try:
            with tempfile.TemporaryDirectory(prefix="yingnian-buddy-check-") as work:
                help_result = subprocess.run(command + ["--help"], cwd=work, capture_output=True,
                                             stdin=subprocess.DEVNULL, timeout=15, env=_buddy_env(), creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            status["detail"] = "WorkBuddy Code CLI 无法启动，请检查安装。"
            return status
        help_text = help_result.stdout.decode("utf-8", errors="replace")
        supported = set(re.findall(r"--[a-z][a-z-]*", help_text))
        if help_result.returncode or not supported.issuperset(WORKBUDDY_FLAGS):
            status["detail"] = "此 WorkBuddy Code CLI 缺少纯文本分析需要的选项，请更新 CLI。"
            return status
        status.update(connected=True, verified=False, models=[model] if model else [],
                      detail="WorkBuddy CLI 已就绪。请先在 CLI 登录，模型留空使用 CLI 默认；账号额度和调用权限在分析时验证。")
        return status

    host, base, _ = CLOUD[provider]
    status.update(endpoint="https://" + host + base,
                  location="DeepSeek 官方云端" if provider == "deepseek" else "火山方舟北京云端")
    private_ark_resource = provider == "doubao" and model.startswith(("ep-", "bot-"))
    if provider == "doubao" and model.startswith("bot-"):
        status["location"] = "火山方舟北京云端 · 由该 Bot 配置的模型和工具处理"
    try:
        entries = _cloud(provider, _key(provider, config), "/models").get("data")
        if not isinstance(entries, list):
            raise RuntimeError("服务商未返回有效的模型列表。")
    except (RuntimeError, ValueError) as exc:
        # Catalog and inference authorization apply to different resources. A
        # user-scoped endpoint must still pass Ark's check on the actual POST.
        if private_ark_resource and isinstance(exc, _ServiceError) and exc.status == 403:
            status.update(connected=True, verified=False, models=[model],
                          detail="方舟未授权读取公共模型目录。已按手填 ID 配置；密钥和这个资源的权限须在确认分析时验证。")
            return status
        status["detail"] = str(exc)
        return status
    ids = []
    for item in entries:
        if not isinstance(item, dict) or not _model_id(item.get("id")):
            continue
        if provider == "doubao":
            modalities = item.get("modalities")
            modalities = modalities if isinstance(modalities, dict) else {}
            inputs = modalities.get("input_modalities")
            outputs = modalities.get("output_modalities")
            if (outputs and "text" not in outputs) or (inputs and "text" not in inputs):
                continue
            if item.get("domain") not in (None, "", "LLM", "VLM"):
                continue
        ids.append(item["id"])
    status["models"] = list(dict.fromkeys(ids))
    if provider == "deepseek" and model and model not in ids:
        status["detail"] = "密钥已验证，但所填模型未出现在 DeepSeek 的模型列表中。"
        return status
    if provider == "doubao" and model and model not in ids and not private_ark_resource:
        status["detail"] = "密钥已验证。请选择列表内的文本模型，或填写方舟推理接入点 ID（ep-）或已发布应用 ID（bot-）。"
        return status
    if not model and not ids:
        status["detail"] = ("未找到可用文本模型。" if provider == "deepseek" else
                            "未找到可用文本模型。可填写本项目的方舟 ep- 接入点或 bot- 应用 ID。")
        return status
    if model and model not in ids:
        status["models"].insert(0, model)
    status.update(connected=True, model=model or ids[0], detail="已验证密钥并读取模型列表。所选资源的推理权限在分析时验证。")
    return status


def infer(provider, config, model, system, source, schema):
    """Run exactly one requested generation and return the JSON object for the app validator."""
    from agents_backend import _read_response

    if model and not _model_id(model):
        raise ValueError("模型或应用 ID 无效。")
    instructions = system + "\n严格按以下 JSON Schema 输出一个 JSON 对象：\n" + json.dumps(schema, ensure_ascii=False)
    if provider == "workbuddy":
        command = _buddy_command()
        if not command:
            raise RuntimeError("找不到 WorkBuddy Code CLI，请检查安装。")
        args = command + ["-p", "--tools", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
                          "--no-session-persistence", "--setting-sources", "project", "--settings", '{"disableAllHooks":true}',
                          "--permission-mode", "dontAsk", "--max-turns", "1", "--output-format", "json"]
        if model:
            args += ["--model", model]
        try:
            with tempfile.TemporaryDirectory(prefix="yingnian-buddy-") as work:
                # Both schema (which can contain amounts) and source are private.
                prompt = instructions + "\n资料 JSON：\n" + source
                run = subprocess.run(args, input=prompt.encode("utf-8"), cwd=work, env=_buddy_env(),
                                     capture_output=True, timeout=180, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise RuntimeError("WorkBuddy 分析超时，请检查 CLI 登录或缩短材料后重试。") from None
        except OSError:
            raise RuntimeError("WorkBuddy Code CLI 启动失败。") from None
        if run.returncode or len(run.stdout) > MAX_RESPONSE:
            raise RuntimeError("WorkBuddy 未完成分析，请检查 CLI 的登录、模型权限和账号额度。")
        try:
            envelope = json.loads(run.stdout)
        except ValueError:
            raise RuntimeError("WorkBuddy 未返回可读取的分析，请在 CLI 中确认已登录。") from None
        # The published Windows npm CLI can serialize the full event list in
        # JSON mode. Use the final result, never an intermediate assistant/tool event.
        if isinstance(envelope, list):
            if not envelope or not isinstance(envelope[-1], dict) or envelope[-1].get("type") != "result":
                raise RuntimeError("WorkBuddy 没有返回最终结果，请重试。")
            envelope = envelope[-1]
        if not isinstance(envelope, dict) or envelope.get("is_error") or envelope.get("subtype") not in ("success", None):
            raise RuntimeError("WorkBuddy 返回了错误，请在 CLI 中检查账号和模型权限。")
        return _read_response(envelope.get("result"))

    if not model:
        raise ValueError("请选择要调用的模型或应用。")
    body = {"model": model, "messages": [{"role": "system", "content": instructions}, {"role": "user", "content": source}],
            "stream": False}
    path = "/chat/completions"
    if provider == "deepseek":
        body["response_format"] = {"type": "json_object"}
    elif provider == "doubao" and model.startswith("bot-"):
        path = "/bots/chat/completions"
    reply = _cloud(provider, _key(provider, config), path, body)
    choices = reply.get("choices")
    message = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
    return _read_response(message.get("content") if isinstance(message, dict) else None)
