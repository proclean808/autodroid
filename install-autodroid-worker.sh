#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail

AUTODROID_ROOT="${AUTODROID_ROOT:-$HOME/autodroid}"
MODEL="${AUTODROID_MODEL:-qwen3.5:4b}"
OLLAMA_HOST="${OLLAMA_HOST:-http://127.0.0.1:11434}"

fail() {
  printf '\n[FAIL] %s\n' "$*" >&2
  exit 1
}

pass() {
  printf '[PASS] %s\n' "$*"
}

printf '\n=== SHUT AI / AutoDroid Worker Installer ===\n'
printf 'Root:   %s\n' "$AUTODROID_ROOT"
printf 'Model:  %s\n' "$MODEL"
printf 'Ollama: %s\n\n' "$OLLAMA_HOST"

if command -v pkg >/dev/null 2>&1; then
  pkg install -y python curl coreutils
else
  command -v python3 >/dev/null 2>&1 || fail "python3 is not installed"
  command -v curl >/dev/null 2>&1 || fail "curl is not installed"
fi

command -v python3 >/dev/null 2>&1 || fail "python3 unavailable after install"
command -v curl >/dev/null 2>&1 || fail "curl unavailable after install"

mkdir -p "$AUTODROID_ROOT/bin" "$AUTODROID_ROOT/inbox" "$AUTODROID_ROOT/outbox" "$AUTODROID_ROOT/workspace" "$AUTODROID_ROOT/logs"

WORKER="$AUTODROID_ROOT/bin/worker.py"

if [ -f "$WORKER" ]; then
  BACKUP="$WORKER.bak.$(date +%Y%m%d-%H%M%S)"
  cp -p "$WORKER" "$BACKUP"
  printf '[INFO] Existing worker backed up: %s\n' "$BACKUP"
fi

# Pull the canonical worker from this repository when running inside a clone.
SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
if [ -f "$SCRIPT_DIR/bin/worker.py" ]; then
  cp "$SCRIPT_DIR/bin/worker.py" "$WORKER"
elif [ -f "$AUTODROID_ROOT/bin/worker.py" ]; then
  printf '[INFO] Using existing worker at %s\n' "$WORKER"
else
  fail "bin/worker.py not found. Clone/pull the repository before running this installer."
fi

chmod 700 "$WORKER"

export AUTODROID_ROOT
export AUTODROID_MODEL="$MODEL"
export OLLAMA_HOST

python3 -m py_compile "$WORKER" || fail "worker.py syntax validation failed"
pass "worker.py syntax"

SMOKE_ID="install-smoke-$(date +%s)"
SMOKE_GOAL="$AUTODROID_ROOT/inbox/$SMOKE_ID.goal.json"
cat > "$SMOKE_GOAL" <<EOF
{
  "id": "$SMOKE_ID",
  "source": "installer",
  "goal": "Create a safe local-only plan for writing a note under workspace."
}
EOF

python3 "$WORKER" --dry-run || fail "worker dry-run failed"
RECEIPT="$AUTODROID_ROOT/outbox/$SMOKE_ID.receipt.json"
[ -s "$RECEIPT" ] || fail "dry-run receipt was not created"
python3 - "$RECEIPT" <<'PY'
import json, sys
p = sys.argv[1]
with open(p, "r", encoding="utf-8") as f:
    data = json.load(f)
assert data["status"] == "dry_run", data
assert data["schema"] == "autodroid.receipt.v1", data
print("[PASS] dry-run receipt contract")
PY
rm -f "$SMOKE_GOAL"

LAUNCHER="${PREFIX:-$HOME/.local}/bin/autodroid-worker"
mkdir -p "$(dirname "$LAUNCHER")"
cat > "$LAUNCHER" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
export AUTODROID_ROOT="$AUTODROID_ROOT"
export AUTODROID_MODEL="$MODEL"
export OLLAMA_HOST="$OLLAMA_HOST"
exec python3 "$WORKER" "\$@"
EOF
chmod 700 "$LAUNCHER"
pass "launcher installed at $LAUNCHER"

printf '\n=== Live Ollama Gate ===\n'
if ! curl -fsS --max-time 5 "$OLLAMA_HOST/api/tags" > "$AUTODROID_ROOT/logs/ollama-tags.json"; then
  printf '[BLOCKED] Worker is installed and dry-run validated, but Ollama is not reachable at %s\n' "$OLLAMA_HOST"
  printf 'Start your existing Ollama runtime, then run:\n'
  printf '  autodroid-worker --once\n'
  exit 3
fi
pass "Ollama endpoint reachable"

python3 - "$AUTODROID_ROOT/logs/ollama-tags.json" "$MODEL" <<'PY'
import json, sys
path, wanted = sys.argv[1], sys.argv[2]
with open(path, "r", encoding="utf-8") as f:
    data = json.load(f)
names = []
for item in data.get("models", []):
    if isinstance(item, dict):
        name = item.get("name") or item.get("model")
        if name:
            names.append(str(name))
if wanted not in names:
    print(f"[BLOCKED] Ollama is running, but model {wanted!r} is not installed.", file=sys.stderr)
    print("[INFO] Installed models: " + (", ".join(names) if names else "(none)"), file=sys.stderr)
    raise SystemExit(4)
print(f"[PASS] model installed: {wanted}")
PY

LIVE_ID="ollama-smoke-$(date +%s)"
LIVE_GOAL="$AUTODROID_ROOT/inbox/$LIVE_ID.goal.json"
cat > "$LIVE_GOAL" <<EOF
{
  "id": "$LIVE_ID",
  "source": "installer-live-test",
  "goal": "Plan two safe local-only steps for creating a text note under workspace. Do not execute anything."
}
EOF

python3 "$WORKER" --once || fail "live Ollama worker test failed"
LIVE_RECEIPT="$AUTODROID_ROOT/outbox/$LIVE_ID.receipt.json"
[ -s "$LIVE_RECEIPT" ] || fail "live receipt was not created"
python3 - "$LIVE_RECEIPT" <<'PY'
import json, sys
p = sys.argv[1]
with open(p, "r", encoding="utf-8") as f:
    data = json.load(f)
status = data.get("status")
if status != "ok":
    print(f"[BLOCKED] Live model returned worker status={status!r}", file=sys.stderr)
    print(json.dumps(data.get("plan"), indent=2, ensure_ascii=False), file=sys.stderr)
    raise SystemExit(5)
print("[PASS] live Ollama planning receipt")
PY

[ -f "$AUTODROID_ROOT/outbox/$LIVE_ID.goal.done.json" ] || fail "planned live goal was not archived as .done"

printf '\n=== ACCEPTANCE: PASS ===\n'
printf 'Worker:   %s\n' "$WORKER"
printf 'Launcher: %s\n' "$LAUNCHER"
printf 'Model:    %s\n' "$MODEL"
printf '\nRun one goal:   autodroid-worker --once\n'
printf 'Watch inbox:    autodroid-worker --watch 2\n'
