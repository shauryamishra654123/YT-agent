import json
import os
import re

import requests


def _gemini(prompt, system, json_mode, cfg):
    model = cfg["llm"]["gemini_model"]
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.9},
    }
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    r = requests.post(
        url,
        headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
        json=body,
        timeout=180,
    )
    r.raise_for_status()
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]


def _ollama(prompt, system, json_mode, cfg):
    body = {
        "model": cfg["llm"]["ollama_model"],
        "prompt": prompt,
        "system": system or "",
        "stream": False,
    }
    if json_mode:
        body["format"] = "json"
    r = requests.post(cfg["llm"]["ollama_url"] + "/api/generate", json=body, timeout=600)
    r.raise_for_status()
    return r.json()["response"]


def ask(prompt, cfg, system="", json_mode=False, retries=3):
    """Returns text, or parsed JSON when json_mode=True."""
    order = [cfg["llm"]["provider"]] + [p for p in ("gemini", "ollama") if p != cfg["llm"]["provider"]]
    last = None
    for attempt in range(retries):
        for p in order:
            if p == "gemini" and not os.environ.get("GEMINI_API_KEY"):
                continue
            try:
                txt = (_gemini if p == "gemini" else _ollama)(prompt, system, json_mode, cfg)
                if not json_mode:
                    return txt.strip()
                txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt.strip(), flags=re.M).strip()
                return json.loads(txt)
            except Exception as e:  # network, quota, bad JSON -> try next provider / retry
                last = e
    raise RuntimeError(f"LLM failed after retries: {last}")
