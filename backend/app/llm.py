"""
Pata Bolo – Optional LLM adapter.
Called ONLY when rule parser finds 0 landmarks or confidence is under 0.6.
Validates output strictly against ParsedLandmark schema, 4 s timeout,
caches by transcript hash, and falls back to rules on any error.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Literal, Optional

import httpx
from pydantic import BaseModel, ValidationError

from backend.app.config import settings
from backend.app.parser import ParsedLandmark

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are a multilingual Indian address parser.
Given a spoken address transcript, extract landmark references.
Return ONLY a JSON array of objects with keys:
  text (string), relation (one of: front_or_opposite, opposite, behind, near, above, below, inside, after),
  category (string or null), hints (object), extras (object).
Example: [{"text":"Hari Sweets","relation":"front_or_opposite","category":"sweets","hints":{},"extras":{}}]
If you cannot parse, return an empty array [].
"""

_VALID_RELATIONS = {
    "front_or_opposite",
    "opposite",
    "behind",
    "near",
    "above",
    "below",
    "inside",
    "after",
}

# Transcript hash cache: sha256(provider:lang:transcript) -> Optional[list[dict]]
_llm_cache: dict[str, list[dict]] = {}
_LLM_TIMEOUT = 4.0


class _LLMLandmarkItem(BaseModel):
    text: str
    relation: Literal[
        "front_or_opposite",
        "opposite",
        "behind",
        "near",
        "above",
        "below",
        "inside",
        "after",
    ] = "near"
    category: Optional[str] = None
    hints: dict = {}
    extras: dict = {}


def _cache_key(provider: str, lang: str, transcript: str) -> str:
    raw = f"{provider}:{lang}:{transcript.strip()}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _resolve_provider() -> Optional[str]:
    pref = settings.llm_provider.strip().lower()
    if pref == "gemini" and settings.gemini_api_key:
        return "gemini"
    if pref == "openrouter" and settings.openrouter_api_key:
        return "openrouter"
    if pref == "auto":
        if settings.gemini_api_key:
            return "gemini"
        if settings.openrouter_api_key:
            return "openrouter"
    return None


async def llm_parse(transcript: str, lang: str) -> Optional[list[dict]]:
    """
    Attempt LLM-based parsing. Returns list of landmark dicts or None on failure.
    4 s timeout, cached by transcript hash.
    """
    if not settings.has_llm:
        return None

    provider = _resolve_provider()
    if not provider:
        return None

    ck = _cache_key(provider, lang, transcript)
    if ck in _llm_cache:
        return _llm_cache[ck]

    prompt = f"Language: {lang}\nTranscript: {transcript}"

    try:
        if provider == "gemini":
            res = await _gemini_parse(prompt)
        else:
            res = await _openrouter_parse(prompt)
        if res:
            _llm_cache[ck] = res
        return res
    except Exception as exc:
        logger.warning("LLM parse failed (%s), using rule-based fallback: %s", provider, exc)
    return None


async def _gemini_parse(prompt: str) -> Optional[list[dict]]:
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.0-flash:generateContent?key={settings.gemini_api_key}"
    )
    payload = {
        "contents": [{"parts": [{"text": _SYSTEM_PROMPT + "\n\n" + prompt}]}],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 512},
    }
    async with httpx.AsyncClient(timeout=_LLM_TIMEOUT) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        return _parse_json(text)


async def _openrouter_parse(prompt: str) -> Optional[list[dict]]:
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {"Authorization": f"Bearer {settings.openrouter_api_key}"}
    payload = {
        "model": "google/gemini-flash-1.5",
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
    }
    async with httpx.AsyncClient(timeout=_LLM_TIMEOUT) as client:
        resp = await client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        text = resp.json()["choices"][0]["message"]["content"]
        return _parse_json(text)


def _parse_json(text: str) -> Optional[list[dict]]:
    """Extract JSON array from LLM output and validate with Pydantic."""
    match = re.search(r"\[.*\]", text, re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group())
    except json.JSONDecodeError:
        return None
    if not isinstance(data, list):
        return None

    valid: list[dict] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            validated = _LLMLandmarkItem.model_validate(item)
            pl = ParsedLandmark(
                text=validated.text.strip(),
                relation=validated.relation if validated.relation in _VALID_RELATIONS else "near",
                category=validated.category,
                hints=validated.hints,
                extras=validated.extras,
            )
            if pl.text:
                valid.append(pl.model_dump())
        except ValidationError:
            continue
    return valid if valid else None
