# autodroid / Grok Auto

Local-first Android command hub plus an authorization-preserving Cross-Repo Git control plane.

## Path A: planner worker

The original worker remains unchanged: inbox goal to local Ollama plan to evidence receipt, with no device side effects.

~~~bash
mkdir -p "$HOME/autodroid"/{inbox,outbox,workspace,logs,bin}
cp bin/worker.py "$HOME/autodroid/bin/"
cp policy.json "$HOME/autodroid/"
python3 "$HOME/autodroid/bin/worker.py" --once
~~~

## Path B: Grok Auto Cross-Repo

Cross-Repo creates a private outer Git superproject and adds each selected repository as a Git submodule under:

~~~
mono-repo/
  repos/<owner>/<repository>/
  crossrepo.lock.json
  receipts/
~~~

The outer repository stores Git pointers, configuration, and receipts. Every child stays an independent GitHub repository with its own visibility, collaborators, branches, commits, pull requests, and authorization. A user needs access to both layers to clone private children. No token is written to the repository or to .gitmodules.

### A, B, C, done

This authenticated one-liner installs the container/native launcher, creates the missing private proclean808/mono-repo parent, discovers the account's non-archived non-fork repositories, adds them as children, commits, pushes, and writes a verification receipt:

~~~bash
AUTODROID_OWNER=proclean808 gh api -H "Accept: application/vnd.github.raw+json" repos/proclean808/autodroid/contents/install-crossrepo.sh | bash
~~~

The source repository is private, so the one-liner uses the authenticated GitHub CLI instead of placing a personal token in shell history.

### Operations

~~~bash
autodroid-crossrepo status
autodroid-crossrepo sync
autodroid-crossrepo sync --remote --commit --push
~~~

sync restores exact pinned child commits. sync --remote explicitly advances children to their configured branches. Cross-Repo never broadens repository permissions and never marks a partial materialization as verified.

## Verification

~~~bash
python3 -m py_compile bin/worker.py bin/crossrepo.py
python3 -m unittest discover -s tests -v
bash -n install-autodroid-worker.sh install-crossrepo.sh bin/git-askpass.sh
docker build -t autodroid-crossrepo:test .
~~~
