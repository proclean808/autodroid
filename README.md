# autodroid (Path A + compiler bridge)

Local-first SHUT AI spine for Termux + Ollama.

## Current paths

- **Path A**: inbox goal -> Ollama plan -> receipt. No device side effects.
- **Compiler bridge**: app document + bounded script -> Logic Lattice action manifest.

The compiler never executes Android actions. It validates and canonicalizes a proposed
script, binds every target to an app-document selector, assigns approval requirements,
and emits hashes that the native executor can verify before committing an action.

## Path A layout

```text
~/autodroid/
  bin/worker.py
  inbox/          # *.goal.json
  outbox/         # *.receipt.json
  workspace/
  logs/
  policy.json
```

## Path A quick start (Termux)

```bash
mkdir -p "$HOME/autodroid"/{inbox,outbox,workspace,logs,bin}
cp bin/worker.py "$HOME/autodroid/bin/"
cp policy.json "$HOME/autodroid/"
chmod +x "$HOME/autodroid/bin/worker.py"

curl -sf http://127.0.0.1:11434/api/tags
cp examples/test1.goal.json "$HOME/autodroid/inbox/"
python3 "$HOME/autodroid/bin/worker.py" --once
cat "$HOME/autodroid/outbox/test1.receipt.json"
```

## Compiler smoke test

```bash
python3 -m unittest discover -s tests -v
python3 -m autodroid_compiler.cli \
  --app-doc examples/calendar.app.json \
  --script examples/create_event.script.json \
  --policy policy.json \
  --out /tmp/create_event.manifest.json
python3 -m autodroid_compiler.cli verify /tmp/create_event.manifest.json
```

## Security boundary

Models propose. Logic Lattice authorizes. A separately reviewed native Android adapter
executes. The evidence ledger proves the result. No direct model-to-device path exists.
