"""Local Ollama only. Never fetch a model or follow a redirect during training."""

import json
from pathlib import Path

import httpx
import ollama

HOST = "http://127.0.0.1:11434"
ROOT = Path.home() / ".local/share/game-vision/agents"
DEFAULTS = {
    "vision": "qwen2.5vl:7b",
    "strategy": "deepseek-r1:8b",
    "coder": "qwen2.5-coder:14b",
    "coordinator": "gpt-oss:20b",
    "developer": "gpt-oss:20b",
    "reviewer": "qwen3:8b",
}


CANDIDATES = {
    "vision": ("gemma4:e4b", "moondream:latest", "minicpm-v:latest"),
    "coder": ("devstral:latest",),
    "reviewer": ("gemma4:e4b",),
}


def vision_chat(ai, *, model, **kwargs):
    if model.lower().startswith(("gemma4", "qwen3", "deepseek-r1")):
        kwargs["think"] = False
    return ai.chat(model=model, **kwargs)


def config():
    path = ROOT / "config.json"
    cfg = json.loads(path.read_text()) if path.exists() else {}
    if cfg.get("host", HOST) != HOST or cfg.get("local_only", True) is not True:
        raise ValueError("Game Vision requires local Ollama on 127.0.0.1:11434.")
    return cfg


def client(timeout=60):
    return ollama.Client(host=HOST, timeout=timeout, trust_env=False, follow_redirects=False)


def select(ai, role):
    default = DEFAULTS[role]
    preferred = config().get("models", {}).get(role, default)
    available = {m.model for m in ai.list().models}
    for name in dict.fromkeys((preferred, default, *CANDIDATES.get(role, ()))):
        if ":" not in name:
            name += ":latest"
        if name not in available or "cloud" in name.casefold():
            continue
        # The SDK's typed ShowResponse discards remote_host on some versions.
        response = httpx.post(HOST + "/api/show", json={"model": name},
                              timeout=10, trust_env=False, follow_redirects=False)
        response.raise_for_status()
        info = response.json()
        if info.get("remote_host") or info.get("remote_model"):
            continue
        if role == "vision" and "vision" not in (info.get("capabilities") or ["vision"]):
            continue
        return name
    raise RuntimeError(f"No installed local {role} model. Expected {preferred} or {default}.")
