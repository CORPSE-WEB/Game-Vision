"""Local Ollama only. Never fetch a model or follow a redirect during training."""

import json
import os
from pathlib import Path

import httpx
import ollama

HOST = "http://127.0.0.1:11434"
ROOT = Path.home() / ".local/share/game-vision/agents"
DEFAULTS = {
    "vision": "gemma4:e4b",
    "strategy": "deepseek-r1:8b",
    "coder": "devstral:latest",
    "coordinator": "gpt-oss:20b",
    "developer": "gpt-oss:20b",
    "reviewer": "gemma4:e4b",
}


CANDIDATES = {
    "vision": ("moondream:latest", "minicpm-v:latest", "qwen2.5vl:7b"),
    "coder": ("qwen2.5-coder:14b",),
    "reviewer": ("qwen3:8b",),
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
    if os.getenv("GV_NO_LANGUAGE_MODELS") == "1":
        raise RuntimeError("Language models are disabled for this process.")
    return ollama.Client(
        host=HOST, timeout=timeout, trust_env=False, follow_redirects=False
    )


def supports(ai, name, role):
    if "cloud" in name.casefold():
        return False
    # The SDK's typed ShowResponse discards remote_host on some versions.
    response = httpx.post(
        HOST + "/api/show",
        json={"model": name},
        timeout=10,
        trust_env=False,
        follow_redirects=False,
    )
    response.raise_for_status()
    info = response.json()
    if info.get("remote_host") or info.get("remote_model"):
        return False
    if role == "vision" and "vision" not in (info.get("capabilities") or ["vision"]):
        return False
    return True


def select(ai, role):
    default = DEFAULTS[role]
    preferred = config().get("models", {}).get(role, default)
    available = {m.model for m in ai.list().models}
    for name in dict.fromkeys((preferred, default, *CANDIDATES.get(role, ()))):
        if ":" not in name:
            name += ":latest"
        if name not in available or "cloud" in name.casefold():
            continue
        if not supports(ai, name, role):
            continue
        return name
    raise RuntimeError(
        f"No installed local {role} model. Expected {preferred} or {default}."
    )


def apply_local_defaults():
    """Explicit opt-in only. Check every local role before updating configuration."""
    from .storage import atomic

    original = config()
    ai = client(30)
    available = {m.model for m in ai.list().models}
    missing = set(DEFAULTS.values()) - available
    if missing:
        raise RuntimeError("Missing local models: " + ", ".join(sorted(missing)))
    for name in set(DEFAULTS.values()):
        response = httpx.post(
            HOST + "/api/show",
            json={"model": name},
            timeout=15,
            trust_env=False,
            follow_redirects=False,
        )
        response.raise_for_status()
        info = response.json()
        if info.get("remote_host") or info.get("remote_model"):
            raise RuntimeError("Remote models cannot be used")
        if name == DEFAULTS["vision"] and "vision" not in info.get("capabilities", []):
            raise RuntimeError("Vision model has no image support")
    path = ROOT / "config.json"
    backup = ROOT / "config.before-gemma.json"
    if path.exists() and not backup.exists():
        atomic(backup, original)
    atomic(path, {**original, "models": {**original.get("models", {}), **DEFAULTS}})
    return {role: select(ai, role) for role in DEFAULTS}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Check local Game Vision roles")
    parser.add_argument(
        "--use-defaults",
        action="store_true",
        help="Back up settings and select installed default models",
    )
    args = parser.parse_args()
    print(
        apply_local_defaults()
        if args.use_defaults
        else config().get("models", DEFAULTS)
    )
