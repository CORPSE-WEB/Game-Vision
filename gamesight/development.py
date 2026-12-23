"""Local development agent integration."""

import os
import subprocess
from datetime import datetime
from pathlib import Path
from .models import ROOT, HOST, client, select

PROJECT = Path(__file__).resolve().parent.parent

def run_agent(name, command, prompt, env=None):
    print(f"\n=== {name} ===", flush=True)

    result = subprocess.run(
        command + [prompt],
        cwd=PROJECT,
        env=env,
        capture_output=True,
        text=True,
        timeout=1800
    )

    folder = ROOT / "logs"
    folder.mkdir(parents=True, exist_ok=True)

    path = folder / (
        name.lower() + "-" +
        datetime.now().strftime("%Y%m%d-%H%M%S")
        + ".txt"
    )

    path.write_text(
        result.stdout + "\n" + result.stderr
    )

    print(result.stdout)
    print(f"Exit code: {result.returncode}")
    print(f"Log saved: {path}")

    if result.returncode != 0:
        raise RuntimeError(f"{name} failed")

    return result.stdout

def main():
    ai = client()
    developer = select(ai, "developer")
    reviewer = select(ai, "reviewer")
    codex = [
        "codex", "exec",
        "--ignore-user-config",
        "--skip-git-repo-check",
        "--sandbox", "read-only",
        "--no-subagents", "--model", developer,
        "-c", 'model_provider="local_ollama"',
        "-c", 'model_providers.local_ollama.name="Local Ollama"',
        "-c", 'model_providers.local_ollama.base_url="http://127.0.0.1:11434/v1"',
        "-c", 'model_providers.local_ollama.wire_api="responses"',
        "-c", 'model_providers.local_ollama.requires_openai_auth=false',
        "-c", 'model_context_window=65536',
        "-c", 'model_reasoning_effort="low"',
        "-c", 'approval_policy="never"'
    ]

    findings = run_agent(
        "Codex",
        codex,
        "Inspect gamesight/learning.py and "
        "gamesight/experience.py. Identify three "
        "concrete improvements to game-independent "
        "learning from recorded outcomes. "
        "Do not modify files or use network tools. "
        "Finish with a concise report."
    )

    subprocess.run(
        ["ollama", "stop", developer], env={**os.environ, "OLLAMA_HOST": HOST},
        capture_output=True
    )

    env = os.environ.copy()
    env.update({
        "ANTHROPIC_BASE_URL": "http://127.0.0.1:11434",
        "ANTHROPIC_AUTH_TOKEN": "ollama",
        "ANTHROPIC_API_KEY": "",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"
    })

    run_agent(
        "Claude",
        [
            "claude", "-p",
            "--bare", "--strict-mcp-config", "--no-session-persistence",
            "--model", reviewer,
            "--tools", "Read",
            "--max-turns", "4"
        ],
        "Review these Codex findings. Verify them "
        "against gamesight/learning.py and "
        "gamesight/experience.py using Read. "
        "Identify errors and recommend tests. "
        "Do not modify files or access the internet.\n"
        + findings[-12000:],
        env
    )

    print("\nDevelopment review completed.")

if __name__ == "__main__":
    main()
