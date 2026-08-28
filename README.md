# autodroid (Path A)

Local-first SHUT AI spine for Termux + Ollama.

## Layout

```
~/autodroid/
  bin/worker.py
  inbox/          # *.goal.json
  outbox/         # *.receipt.json
  workspace/
  logs/
  policy.json
```

## Quick start (Termux)

```bash
mkdir -p "$HOME/autodroid"/{inbox,outbox,workspace,logs,bin}
# private repo — clone with gh auth, then:
cp bin/worker.py "$HOME/autodroid/bin/"
cp policy.json "$HOME/autodroid/"
chmod +x "$HOME/autodroid/bin/worker.py"

curl -sf http://127.0.0.1:11434/api/tags
cp examples/test1.goal.json "$HOME/autodroid/inbox/"
python3 "$HOME/autodroid/bin/worker.py" --once
cat "$HOME/autodroid/outbox/test1.receipt.json"
```

## Policy

`allow_shell: false` until a grant-wrapped executor exists.
No Accessibility / KiraService until separately reviewed.

## Status

Path A only: inbox → Ollama plan → receipt. No device side effects.
