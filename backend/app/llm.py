"""
Pata Bolo – Optional LLM adapter.
If GEMINI_API_KEY or OPENROUTER_API_KEY is set, re-parses the transcript
using an LLM and validates output against the ParsedLandmark schema.
Falls back to rule-based parse on any error.
"""
from __future__ import annotations

import json
import logging
from typing import Optional

import httpx

from backend.app.config import settings

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are a multilingual Indian address parser. 
Given a spoken address transcript, extract landmark references.
Return ONLY a JSON array of objects with keys:
  text (string), relation (one of: front_or_opposite, opposite, behind, near, above, below, inside, after),
  category (string or null), hints (object), extras (object).
Example: [{"text":"Hari Sweets","relation":"front_or_opposite","category":"sweets","hints":{},"extras":{}}]
If you cannot parse, return an empty array [].
"""


async def llm_parse(transcript: str, lang: str) -> Optional[list[dict]]:
    """
    Attempt LLM-based parsing. Returns list of landmark dicts or None on failure.
    """
    if not settings.has_llm:
        return None

    prompt = f"Language: {lang}\nTranscript: {transcript}"

    try:
        if settings.gemini_api_key:
            return await _gemini_parse(prompt)
        elif settings.openrouter_api_key:
            return await _openrouter_parse(prompt)
    except Exception as exc:
        logger.warning("LLM parse failed, using rule-based fallback: %s", exc)
    return None


async def _gemini_parse(prompt: str) -> Optional[list[dict]]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={settings.gemini_api_key}"
    payload = {
        "contents": [{"parts": [{"text": _SYSTEM_PROMPT + "\n\n" + prompt}]}],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 512},
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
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
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        text = resp.json()["choices"][0]["message"]["content"]
        return _parse_json(text)


def _parse_json(text: str) -> Optional[list[dict]]:
    """Extract JSON array from LLM output."""
    import re
    # Find the first [...] block
    match = re.search(r"\[.*\]", text, re.DOTALL)
    if not match:
        return None
    data = json.loads(match.group())
    if not isinstance(data, list):
        return None
    # Validate each item has required keys
    valid = []
    for item in data:
        if isinstance(item, dict) and "text" in item and "relation" in item:
            valid.append({
                "text": str(item["text"]),
                "relation": str(item.get("relation", "near")),
                "category": item.get("category"),
                "hints": item.get("hints", {}),
                "extras": item.get("extras", {}),
            })
    return valid if valid else None
