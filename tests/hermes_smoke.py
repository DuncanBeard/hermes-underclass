"""Run with the Python interpreter that has Hermes Agent installed."""

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

PLUGIN = Path(__file__).resolve().parents[1]
KEY = "underclass-test-only"


class Proxy(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.gets.append((self.path, "Authorization" in self.headers))
        if self.path != "/v1/models":
            return self.send_error(404)
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            return self.send_error(401)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(self.server.catalog).encode())

    def do_POST(self):
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            return self.send_error(401)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        model = body["model"]
        self.server.calls.append((self.path, model, body.get("stream")))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def send(data):
            self.wfile.write(f"data: {json.dumps(data)}\n\n".encode())

        if self.path == "/v1/chat/completions" and "messages" in body:
            for delta, finish in [({"role": "assistant", "content": "CHAT_OK"}, None), ({}, "stop")]:
                send({"id": "chatcmpl_local", "object": "chat.completion.chunk", "created": 1,
                      "model": model, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})
            self.wfile.write(b"data: [DONE]\n\n")
        elif self.path == "/v1/responses" and "input" in body:
            message = {
                "type": "message", "id": "msg_local", "role": "assistant", "status": "completed",
                "content": [{"type": "output_text", "text": "RESPONSES_OK", "annotations": []}],
            }
            send({"type": "response.output_text.delta", "item_id": "msg_local", "output_index": 0,
                  "content_index": 0, "sequence_number": 1, "delta": "RESPONSES_OK"})
            send({"type": "response.completed", "sequence_number": 2, "response": {
                "id": "resp_local", "object": "response", "model": model, "created_at": 1,
                "status": "completed", "output": [message],
            }})

    def log_message(self, *args):
        pass


def check(server, url):
    from hermes_cli.inventory import build_model_options_payload, load_picker_context
    from hermes_cli.models import cached_provider_model_ids
    from hermes_cli.models_validate import validate_requested_model
    from providers import get_provider_profile

    profile = get_provider_profile("underclass")
    assert profile and profile.name == "underclass"
    assert profile.base_url == "http://127.0.0.1:8080/v1"

    def picker(expected):
        live = cached_provider_model_ids("underclass", force_refresh=True)
        assert live == expected, live
        options = build_model_options_payload(load_picker_context(), explicit_only=True)
        rows = [row for row in options["providers"] if row["slug"] == "underclass"]
        assert len(rows) == 1 and rows[0]["models"] == expected, rows
        print("Underclass:", ", ".join(expected))

    ids = [
        "gpt-6.9-sol", "gpt-6.10-astra-fast", "gpt-4.1", "gpt-6.10-astra",
        "gpt-5.3-codex", "auto", "auto", "claude-sonnet-5.5", "claude-sonnet-4.6",
        "claude-opus-5.5", "mai-code-2-flash", "microsoft-decision-1-1",
        "text-embedding-3-small", "claude-sonnet-5-5-20261001", "gpt-6.10-astra-900k",
    ]
    rows = [{"id": mid, "owned_by": "underclass-copilot"} for mid in ids]
    rows += [
        {"id": "claude-opus-9", "owned_by": "underclass-claude"},
        {"id": "gpt-5.5", "owned_by": "underclass-codex"},
    ]
    server.catalog = {"object": "list", "data": rows}
    expected = ["auto", "gpt-6.10-astra", "claude-opus-5.5", "claude-sonnet-5.5", "mai-code-2-flash"]
    picker(expected)
    verdict = validate_requested_model("gpt-4.1", "underclass", api_key=KEY, base_url=url)
    assert verdict["accepted"] and verdict["recognized"], verdict
    rows.reverse()
    rows.extend([None, {}, {"id": ""}, {"id": 5}, {"id": "not a model"}])
    assert profile.fetch_models(api_key=KEY, base_url=url) == expected

    server.catalog = {"data": [
        {"id": "gpt-6.11", "owned_by": "underclass-codex"},
        {"id": "gemini-2.5-flash"},
        {"id": "gemini-3-flash-preview"},
        {"id": "gemini-3-pro-preview"},
    ]}
    picker(["gpt-6.11", "gemini-3-flash-preview", "gemini-3-pro-preview"])
    assert profile.fetch_models(base_url=url) is None
    assert profile.fetch_models(api_key="wrong", base_url=url) is None
    server.catalog = {"data": []}
    assert not profile.fetch_models(api_key=KEY, base_url=url)
    server.catalog = {"data": "bad"}
    assert not profile.fetch_models(api_key=KEY, base_url=url)
    for mid in ("auto", "gpt-5.3-codex", "gpt-6.10-astra", "mai-code-2-flash"):
        assert profile.api_mode_for_model(mid) == "codex_responses", mid
    for mid in ("gpt-4.1", "claude-sonnet-5.5"):
        assert profile.api_mode_for_model(mid) == "chat_completions", mid
    print("ok: catalog, refresh, typed model, authentication, API modes")


def check_setup(server, url):
    from hermes_cli.config import load_config
    from providers import get_provider_profile

    provider = get_provider_profile("underclass")
    assert provider.description.startswith("Underclass (")
    root = url.removesuffix("/v1")
    bad = root + "/wrong/v1"
    env_file = Path(os.environ["HERMES_HOME"]) / ".env"
    server.catalog = {"data": [{"id": mid} for mid in ("auto", "gpt-6.11", "claude-opus-5.5")]}

    def run(*replies, selection=None):
        answers = iter(replies)
        output = io.StringIO()
        server.gets.clear()
        with (
            patch("hermes_cli.cli_output.line_input", side_effect=answers),
            patch("hermes_cli.setup.masked_secret_prompt", side_effect=answers),
            patch("hermes_cli.auth_model_picker.prompt_model_selection", return_value=selection) as picker,
            patch.dict(os.environ, UNDERCLASS_PROXY_KEY="stale-proxy-key", UNDERCLASS_BASE_URL=bad),
            redirect_stdout(output),
        ):
            provider.model_setup_flow(load_config(), "", None)
        text = output.getvalue()
        assert not list(answers), "Setup stopped before offering a retry"
        assert not any(secret in text for secret in ("Error response", "stale-proxy-key", KEY))
        assert not any(auth for path, auth in server.gets if path.startswith("/wrong")), server.gets
        return picker, text

    picker, text = run("", "")
    assert "404" in text and not picker.called, text
    assert server.gets == [("/wrong/v1/models", False)], server.gets
    with patch.object(server, "catalog", {"error": "not a catalog"}):
        picker, text = run(root, KEY, "")
        assert "did not return a model catalog" in text and not picker.called, text
    picker, text = run(root, KEY)
    assert picker.called
    assert not env_file.exists() or "UNDERCLASS_" not in env_file.read_text()
    assert (load_config().get("model") or {}).get("provider") != "underclass"

    picker, text = run("", root, "bad-key", KEY, selection="gpt-6.11")
    assert "404" in text and "401" in text, text
    assert picker.call_args.args[0] == ["auto", "gpt-6.11", "claude-opus-5.5"]
    model = load_config()["model"]
    assert (model["provider"], model["default"], model["base_url"]) == ("underclass", "gpt-6.11", url)
    assert not model.get("api_mode")
    saved = env_file.read_text()
    assert f"UNDERCLASS_BASE_URL={url}" in saved and "/wrong" not in saved
    assert f"UNDERCLASS_PROXY_KEY={KEY}" in saved
    print("ok: hermes model setup retries a wrong URL and a rejected key")


def check_chat(server):
    import hermes_cli

    server.calls = []
    server.catalog = {"data": [{"id": mid} for mid in ("auto", "gpt-6.3-astra", "gpt-4.1")]}
    for model, path, answer in [
        ("auto", "/v1/responses", "RESPONSES_OK"),
        ("gpt-4.1", "/v1/chat/completions", "CHAT_OK"),
    ]:
        server.calls.clear()
        result = subprocess.run(
            [sys.executable, "-m", "hermes_cli.main", "chat", "--provider", "underclass",
             "-m", model, "--ignore-rules", "-Q", "-q", "Reply OK", "--max-turns", "1"],
            cwd=os.environ["HOME"],
            env={**os.environ, "PYTHONPATH": str(Path(hermes_cli.__file__).resolve().parents[1])},
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90,
        )
        assert result.returncode == 0 and answer in result.stdout, (result.stdout, result.stderr)
        assert (path, model, True) in server.calls, server.calls
        print(f"ok: {model} streamed on {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chat", action="store_true", help="also stream two replies through the CLI")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Proxy) as server:
        home = Path(tmp) / ".hermes"
        dest = home / "plugins" / "underclass"
        dest.mkdir(parents=True)
        for filename in ("__init__.py", "plugin.yaml"):
            shutil.copy2(PLUGIN / filename, dest)
        server.gets = []
        url = f"http://127.0.0.1:{server.server_port}/v1"
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
        env.update(
            HOME=tmp, USERPROFILE=tmp, HERMES_HOME=str(home),
            UNDERCLASS_PROXY_KEY=KEY, UNDERCLASS_BASE_URL=url,
            NO_PROXY="127.0.0.1", HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
        )
        with patch.dict(os.environ, env, clear=True):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                check(server, url)
                check_setup(server, url)
                if args.chat:
                    check_chat(server)
            finally:
                server.shutdown()


if __name__ == "__main__":
    main()
