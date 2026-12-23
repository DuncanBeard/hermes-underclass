"""Underclass model provider for Hermes Agent."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from http.client import HTTPException
from typing import NamedTuple
from urllib.parse import urlsplit

from hermes_cli.urllib_security import open_credentialed_url
from providers import register_provider
from providers.base import ProviderProfile

_FAMILY_ORDER = ("auto", "gpt", "claude-opus", "claude-sonnet", "claude-haiku", "mai-code")
_TIERS = {"claude": ("opus", "sonnet", "haiku"), "gemini": ("pro", "flash")}
_NON_CHAT = {
    "decision", "decisions", "classifier", "embed", "embedding", "embeddings",
    "whisper", "tts", "dall", "moderation", "rerank", "transcribe", "image",
    "audio", "realtime", "search",
}
_PREVIEW = {"preview", "exp", "experimental", "beta", "alpha", "rc"}
_VARIANT = {"fast", "mini", "nano", "flash", "thinking", "lite"}
_SNAPSHOT = re.compile(r"-(?:\d{4}-\d{2}-\d{2}|\d{8}|\d{4}|\d+k)$")
_VERSION = re.compile(r"\d+(?:[.-]\d+)*")


def _bare(model_id: str) -> str:
    return model_id.lower().rsplit("/", 1)[-1]


def _family(words: list[str]) -> str:
    head = words[0]
    if words[:2] == ["mai", "code"]:
        return "mai-code"
    for tier in _TIERS.get(head, ()):
        if tier in words:
            return f"{head}-{tier}"
    return head


class _Candidate(NamedTuple):
    version: tuple[int, ...]
    stable: bool
    standard: bool
    model_id: str


def _rank(model_id: str, words: list[str]) -> _Candidate:
    name = _bare(model_id)
    # A snapshot date or context size is not a newer model version.
    base = _SNAPSHOT.sub("", name)
    match = _VERSION.search(base)
    version = tuple(map(int, re.split(r"[.-]", match[0]))) if match else ()
    stable = base == name and _PREVIEW.isdisjoint(words)
    return _Candidate(version, stable, _VARIANT.isdisjoint(words), model_id)


def _shortlist(payload: object) -> list[str] | None:
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        return None
    best: dict[str, _Candidate] = {}
    for row in payload["data"]:
        if not isinstance(row, dict) or row.get("owned_by") == "underclass-claude":
            continue
        model_id = row.get("id")
        if not isinstance(model_id, str) or not re.fullmatch(r"\S+", model_id):
            continue
        words = re.findall(r"[a-z]+", _bare(model_id))
        if not words or not _NON_CHAT.isdisjoint(words):
            continue
        family = _family(words)
        candidate = _rank(model_id, words)
        if family not in best or candidate > best[family]:
            best[family] = candidate

    order = [*_FAMILY_ORDER, *sorted(best.keys() - set(_FAMILY_ORDER))]
    return [best[family].model_id for family in order if family in best]


class CatalogError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _read_catalog(base_url: str, api_key: str | None, timeout: float = 8.0) -> list[str]:
    url = base_url.rstrip("/") + "/models"
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        with open_credentialed_url(urllib.request.Request(url, headers=headers), timeout=timeout) as response:
            models = _shortlist(json.load(response))
    except urllib.error.HTTPError as error:
        hint = {
            401: "Check your Underclass proxy key.",
            403: "Check your Underclass proxy key.",
            404: "Check the port and that the URL ends in /v1.",
        }.get(error.code, "")
        raise CatalogError(f"HTTP {error.code} from {url}. {hint}".rstrip(), error.code) from None
    except ValueError:
        raise CatalogError(f"{url} did not return a model catalog.") from None
    except (OSError, HTTPException):
        raise CatalogError(f"Could not connect to {url}. Check that the proxy is running on that port.") from None
    if models is None:
        raise CatalogError(f"{url} did not return a model catalog.")
    return models


def _normalize_base_url(raw: str) -> str:
    try:
        parts = urlsplit(raw.strip())
        valid = parts.scheme in ("http", "https") and parts.hostname and parts.port != 0
    except ValueError:
        valid = False
    if not valid or any(c.isspace() for c in raw.strip()):
        raise CatalogError("Enter a URL like http://127.0.0.1:8080/v1.")
    if parts.username is not None or parts.query or parts.fragment:
        raise CatalogError("Leave credentials, queries and fragments out of the URL.")
    path = parts.path.rstrip("/") or "/v1"
    return f"{parts.scheme}://{parts.netloc}{path}"


def _probe_catalog_without_key(url: str) -> None:
    try:
        _read_catalog(url, None)
    except CatalogError as error:
        if error.status not in (401, 403):
            raise


def _prompt_endpoint(default: str) -> str | None:
    from hermes_cli.setup import prompt

    while True:
        answer = prompt("Base URL" if default else "Base URL (Enter to cancel)", default)
        if not answer:
            return None
        try:
            url = _normalize_base_url(answer)
            _probe_catalog_without_key(url)
            return url
        except CatalogError as error:
            print(error)
            default = ""


def _setup_flow(config, current_model, args) -> None:
    from hermes_cli.auth_model_picker import prompt_model_selection
    from hermes_cli.config import get_env_value_prefer_dotenv, save_env_value
    from hermes_cli.model_setup import persist_model_selection
    from hermes_cli.setup import prompt

    model = config.get("model")
    saved = model.get("base_url") if isinstance(model, dict) and model.get("provider") == profile.name else None
    configured = get_env_value_prefer_dotenv("UNDERCLASS_BASE_URL") or saved or profile.base_url
    try:
        default = _normalize_base_url(configured)
    except CatalogError:
        default = ""

    url = _prompt_endpoint(default)
    if not url:
        return
    stored = get_env_value_prefer_dotenv("UNDERCLASS_PROXY_KEY") if url == default else None
    key = stored
    while True:
        key = key or prompt("Underclass proxy key (Enter to cancel)", password=True)
        if not key:
            return
        try:
            models = _read_catalog(url, key)
            break
        except CatalogError as error:
            print(error)
            if error.status not in (401, 403):
                url = _prompt_endpoint("")
                if not url:
                    return
            key = None
    if not models:
        print(f"No chat models in the Underclass catalog at {url}. Check the proxy's accounts.")
        return

    selected = prompt_model_selection(
        models, current_model=current_model, confirm_provider=profile.name,
        confirm_base_url=url, confirm_api_key=key,
    )
    if not selected:
        return
    if key != stored:
        save_env_value("UNDERCLASS_PROXY_KEY", key)
    save_env_value("UNDERCLASS_BASE_URL", url)
    # Clear a previous provider's pinned wire mode so each model can choose its own.
    persist_model_selection(selected, profile.name, base_url=url, api_mode="")
    print(f"Default model set to: {selected} (via Underclass)")


class UnderclassProfile(ProviderProfile):
    def fetch_models(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 8.0,
    ) -> list[str] | None:
        root = base_url or self.base_url
        if not api_key or not root:
            return None
        try:
            return _read_catalog(root, api_key, timeout)
        except CatalogError:
            return None

    def api_mode_for_model(self, model: str, *, api_key: str | None = None) -> str:
        name = _bare(model)
        if name == "auto" or name.startswith(("mai-code", "grok")) or "codex" in name.split("-"):
            return "codex_responses"
        gpt = re.match(r"gpt-(\d+)", name)
        if gpt and int(gpt[1]) >= 5:
            return "codex_responses"
        return "chat_completions"


profile = UnderclassProfile(
    name="underclass",
    display_name="Underclass",
    description="Underclass (GitHub Copilot and ChatGPT via your proxy)",
    env_vars=("UNDERCLASS_PROXY_KEY", "UNDERCLASS_BASE_URL"),
    base_url="http://127.0.0.1:8080/v1",
    # The plugin host child has no terminal, so it keeps Hermes' generic flow.
    model_setup_flow=None if os.environ.get("HERMES_PLUGIN_HOST_PROCESS") == "1" else _setup_flow,
)

register_provider(profile)
