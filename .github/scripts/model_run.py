"""Run a tool-free OpenCode session in an empty directory and save its answer."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

MODEL = "openrouter/anthropic/claude-haiku-5.5"


def answer_from_events(events):
    parts = []
    for line in events.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "error":
            raise ValueError("OpenCode returned an error event.")
        if event.get("type") == "text":
            parts.append(event["part"]["text"])
    answer = "\n".join(parts).strip()
    if not answer:
        raise ValueError("OpenCode returned no text.")
    return answer


def main():
    source, destination = map(Path, sys.argv[1:])
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        sys.exit(22)
    with tempfile.TemporaryDirectory() as isolated:
        environment = {
            "PATH": os.environ["PATH"],
            "OPENCODE_CONFIG_DIR": isolated,
            "OPENROUTER_API_KEY": key,
            "OPENCODE_CONFIG_CONTENT": json.dumps({"share": "disabled", "permission": {"*": "deny"}}),
        }
        try:
            process = subprocess.run(
                ["opencode", "run", "--model", MODEL, "--format", "json", "Обработай запрос из stdin."],
                input=source.read_text(), cwd=isolated, env=environment,
                capture_output=True, text=True, timeout=360,
            )
        except subprocess.TimeoutExpired:
            sys.exit(124)
    if process.returncode:
        sys.exit(1)
    try:
        answer = answer_from_events(process.stdout)
    except ValueError as error:
        print(error, file=sys.stderr)
        sys.exit(1)
    destination.write_text(answer + "\n")


if __name__ == "__main__":
    main()
