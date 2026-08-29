#!/usr/bin/env python3
"""
SHUT AI / autodroid headless worker (Path A).

Reads one goal from inbox/, calls local Ollama, writes a receipt to outbox/.
Does not execute shell, Accessibility, or network side effects beyond Ollama.

Usage (Termux):
export AUTODROID_ROOT="$HOME/autodroid"
python3 "$AUTODROID_ROOT/bin/worker.py"
python3 "$AUTODROID_ROOT/bin/worker.py" --once
python3 "$AUTODROID_ROOT/bin/worker.py" --dry-run
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(
    os.environ.get("AUTODROID_ROOT", Path.home() / "autodroid")
).expanduser().resolve()

INBOX = ROOT / "inbox"
OUTBOX = ROOT / "outbox"
WORKSPACE = ROOT / "workspace"
LOGS = ROOT / "logs"

OLLAMA_BASE = os.environ.get(
    "OLLAMA_HOST", "http://127.0.0.1:11434"
).rstrip("/")
MODEL = os.environ.get("AUTODROID_MODEL", "qwen3.5:4b")
MAX_STEPS = int(os.environ.get("AUTODROID_MAX_STEPS", "20"))
REQUEST_TIMEOUT = float(os.environ.get("AUTODROID_TIMEOUT", "120"))

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

SYSTEM_PROMPT = """You are the SHUT AI local planner seat for autodroid.
You do NOT execute device actions, shell, or network calls.

Given a goal, respond with JSON only (no markdown fences) in this shape:
{
  "status": "planned" | "rejected" | "needs_clarification",
  "summary": "one short sentence",
  "steps": ["step 1", "step 2"],
  "workspace_note": "what may be written under workspace/ only",
  "risk": "low" | "medium" | "high"
}

Rules:
- Never propose banking, authenticator, wallet, or purchase actions.
- Never propose shell or paths outside workspace/.
- If the goal is unsafe or ambiguous, use needs_clarification or rejected.
- Keep steps <= 20.
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_dirs() -> None:
    for directory in (INBOX, OUTBOX, WORKSPACE, LOGS):
        directory.mkdir(parents=True, exist_ok=True)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def list_goals() -> list[Path]:
    return sorted(
        INBOX.glob("*.goal.json"),
        key=lambda path: path.stat().st_mtime,
    )


def validate_goal_id(value: Any) -> str:
    goal_id = str(value)
    if not SAFE_ID_RE.fullmatch(goal_id):
        raise ValueError(
            "goal.id must be 1-128 characters using only "
            "letters, numbers, '.', '_' or '-', and must start alphanumeric"
        )
    return goal_id


def load_goal(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)

    if not isinstance(data, dict):
        raise ValueError("goal root must be a JSON object")

    goal = data.get("goal")
    if not goal or not isinstance(goal, str):
        raise ValueError("goal.goal must be a non-empty string")

    fallback_id = path.name.removesuffix(".goal.json")
    goal_id = validate_goal_id(data.get("id") or fallback_id)

    data["id"] = goal_id
    data["goal"] = goal.strip()
    data["_source_path"] = str(path)
    data["_source_sha256"] = sha256_text(raw)

    return data


def ollama_chat(goal_text: str) -> dict[str, Any]:
    url = f"{OLLAMA_BASE}/api/chat"

    body = {
        "model": MODEL,
        "stream": False,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": goal_text},
        ],
        "options": {"temperature": 0.2},
    }

    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(
            request,
            timeout=REQUEST_TIMEOUT,
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(
            f"Ollama unreachable at {OLLAMA_BASE}: {exc}"
        ) from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("Ollama returned invalid JSON") from exc

    message = payload.get("message")
    content = message.get("content") if isinstance(message, dict) else None

    if not content or not isinstance(content, str):
        raise RuntimeError(
            f"Ollama returned no message content: {payload!r}"
        )

    return {"raw_content": content, "ollama": payload}


def parse_model_json(content: str) -> dict[str, Any]:
    text = content.strip()

    if text.startswith("```"):
        lines = text.splitlines()
        lines = lines[1:]

        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]

        text = "\n".join(lines).strip()

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    end = text.rfind("}")

    if start >= 0 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    return {
        "status": "needs_clarification",
        "summary": "Model did not return valid JSON",
        "steps": [],
        "workspace_note": "",
        "risk": "low",
        "parse_error": True,
        "raw_excerpt": text[:500],
    }


def clamp_plan(plan: dict[str, Any]) -> dict[str, Any]:
    status = str(plan.get("status") or "planned")
    if status not in ("planned", "rejected", "needs_clarification"):
        status = "needs_clarification"

    steps = plan.get("steps") or []
    if not isinstance(steps, list):
        steps = [str(steps)]

    risk = str(plan.get("risk") or "low")
    if risk not in ("low", "medium", "high"):
        risk = "medium"

    return {
        "status": status,
        "summary": str(plan.get("summary") or "")[:500],
        "steps": [str(step) for step in steps][:MAX_STEPS],
        "workspace_note": str(plan.get("workspace_note") or "")[:500],
        "risk": risk,
        "parse_error": bool(plan.get("parse_error")),
        "raw_excerpt": plan.get("raw_excerpt"),
    }


def write_receipt(
    goal: dict[str, Any],
    plan: dict[str, Any] | None,
    *,
    status: str,
    error: str | None = None,
    model_raw: str | None = None,
) -> Path:
    receipt = {
        "id": goal["id"],
        "schema": "autodroid.receipt.v1",
        "created_at": utc_now(),
        "goal": goal.get("goal"),
        "source": goal.get("source", "unknown"),
        "source_sha256": goal.get("_source_sha256"),
        "workspace": str(WORKSPACE),
        "model": MODEL,
        "ollama_base": OLLAMA_BASE,
        "status": status,
        "plan": plan,
        "error": error,
        "model_raw": model_raw,
        "policy": {
            "allow_shell": False,
            "allow_network": False,
            "side_effects": "none",
            "max_steps": MAX_STEPS,
        },
    }

    canonical_receipt = json.dumps(
        receipt,
        sort_keys=True,
        ensure_ascii=False,
    )
    receipt["receipt_sha256"] = sha256_text(canonical_receipt)

    output_path = OUTBOX / f"{goal['id']}.receipt.json"
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    tmp_path.write_text(
        json.dumps(receipt, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    tmp_path.replace(output_path)

    return output_path


def archive_goal(path: Path, goal_id: str, ok: bool) -> None:
    suffix = "done" if ok else "failed"
    destination = OUTBOX / f"{goal_id}.goal.{suffix}.json"
    path.replace(destination)


def append_log(line: str) -> None:
    with (LOGS / "worker.log").open("a", encoding="utf-8") as log:
        log.write(f"{utc_now()} {line}\n")


def process_one(*, dry_run: bool) -> int:
    ensure_dirs()
    goals = list_goals()

    if not goals:
        print("No goals in inbox.")
        return 0

    path = goals[0]

    try:
        goal = load_goal(path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Bad goal file {path}: {exc}", file=sys.stderr)
        append_log(f"BAD_GOAL {path} {exc}")
        return 2

    goal_id = goal["id"]
    print(f"Processing goal id={goal_id} file={path.name}")

    if dry_run:
        receipt_path = write_receipt(goal, None, status="dry_run")
        print(f"Dry run OK — receipt written to {receipt_path}")
        return 0

    try:
        result = ollama_chat(goal["goal"])
        plan = clamp_plan(parse_model_json(result["raw_content"]))

        status = "ok" if plan["status"] == "planned" else plan["status"]

        receipt_path = write_receipt(
            goal,
            plan,
            status=status,
            model_raw=result["raw_content"][:4000],
        )

        # Only a usable plan is considered complete.
        archive_goal(path, goal_id, ok=(status == "ok"))

        append_log(
            f"OK {goal_id} status={status} "
            f"receipt={receipt_path.name}"
        )
        print(f"Done status={status} receipt={receipt_path}")
        return 0

    except Exception as exc:
        error_text = f"{type(exc).__name__}: {exc}"
        try:
            write_receipt(goal, None, status="error", error=error_text)
        finally:
            archive_goal(path, goal_id, ok=False)
        append_log(f"ERROR {goal_id} {error_text}")
        print(f"Error: {error_text}", file=sys.stderr)
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="autodroid Ollama worker"
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process one goal (default)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Load goal only; skip Ollama",
    )
    parser.add_argument(
        "--watch",
        type=float,
        metavar="SECONDS",
        help="Loop: process goals, then sleep SECONDS (0 disables)",
    )

    args = parser.parse_args()

    if args.watch and args.watch > 0:
        ensure_dirs()
        print(f"Watching {INBOX} every {args.watch}s (Ctrl+C to stop)")

        while True:
            code = process_one(dry_run=args.dry_run)

            if code == 0 and not list_goals():
                time.sleep(args.watch)
            elif code != 0:
                time.sleep(min(args.watch, 5.0))
            else:
                time.sleep(0.5)

    return process_one(dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
