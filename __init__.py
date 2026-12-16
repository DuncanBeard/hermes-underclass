"""Underclass model provider for Hermes Agent."""

from __future__ import annotations

import json
import re
import urllib.request
from http.client import HTTPException
from typing import NamedTuple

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


class UnderclassProfile(ProviderProfile):
    def fetch_models(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 8.0,
    ) -> list[str] | None:
        if not api_key:
            return None
        root = base_url or self.base_url
        if not root:
            return None
        try:
            request = urllib.request.Request(
                root.rstrip("/") + "/models",
                headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            )
            with open_credentialed_url(request, timeout=timeout) as response:
                return _shortlist(json.load(response))
        except (OSError, ValueError, HTTPException):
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
    description="One model per family from your Underclass proxy.",
    env_vars=("UNDERCLASS_PROXY_KEY", "UNDERCLASS_BASE_URL"),
    base_url="http://127.0.0.1:8080/v1",
)

register_provider(profile)
