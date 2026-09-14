#!/usr/bin/env bash
set -Eeuo pipefail
SOURCE_REPO="${AUTODROID_SOURCE_REPO:-proclean808/autodroid}"
SOURCE_REF="${AUTODROID_SOURCE_REF:-main}"
INSTALL_ROOT="${AUTODROID_INSTALL_ROOT:-${PREFIX:-${HOME}/.local}/share/autodroid-crossrepo}"
BIN_DIR="${AUTODROID_BIN_DIR:-${PREFIX:-${HOME}/.local}/bin}"
MONO_ROOT="${AUTODROID_MONO_ROOT:-${HOME}/mono-repo}"
IMAGE="${AUTODROID_IMAGE:-autodroid-crossrepo:local}"
OWNER="${AUTODROID_OWNER:-}"
PARENT="${AUTODROID_PARENT:-mono-repo}"
EXCLUDES="${AUTODROID_EXCLUDE:-autodroid,mono-repo}"
fail() { printf '[BLOCKED] %s\n' "$*" >&2; exit 1; }
pass() { printf '[PASS] %s\n' "$*"; }
command -v git >/dev/null 2>&1 || fail "git is required"
command -v python3 >/dev/null 2>&1 || {
  if command -v pkg >/dev/null 2>&1; then pkg install -y python; else fail "python3 is required"; fi
}
command -v gh >/dev/null 2>&1 || {
  if command -v pkg >/dev/null 2>&1; then pkg install -y gh; else fail "GitHub CLI (gh) is required"; fi
}
gh auth status >/dev/null 2>&1 || fail "run: gh auth login"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
gh repo clone "$SOURCE_REPO" "$tmp/source" -- --depth 1 --branch "$SOURCE_REF"
python3 -m py_compile "$tmp/source/bin/crossrepo.py"
bash -n "$tmp/source/install-crossrepo.sh"
pass "source validation"
mkdir -p "$INSTALL_ROOT" "$BIN_DIR" "$MONO_ROOT"
runtime=""
if command -v docker >/dev/null 2>&1; then runtime="docker"; fi
if [ -z "$runtime" ] && command -v podman >/dev/null 2>&1; then runtime="podman"; fi
launcher="$BIN_DIR/autodroid-crossrepo"
if [ -n "$runtime" ]; then
  "$runtime" build --pull -t "$IMAGE" "$tmp/source"
  {
    printf '%s\n' '#!/usr/bin/env bash' 'set -Eeuo pipefail'
    printf 'runtime=%q\nimage=%q\nroot=%q\n' "$runtime" "$IMAGE" "$MONO_ROOT"
    printf '%s\n' 'mkdir -p "$root"'       'token="${GITHUB_TOKEN:-${GH_TOKEN:-}}"'       'if [ -z "$token" ]; then token="$(gh auth token)"; fi'       'tty=()'       'if [ -t 0 ] && [ -t 1 ]; then tty=(-it); fi'       'exec "$runtime" run --rm "${tty[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -e GITHUB_TOKEN="$token" -e AUTODROID_CROSSREPO_ROOT=/data -v "$root:/data" "$image" "$@"'
  } > "$launcher"
  chmod 700 "$launcher"
  pass "container image $IMAGE"
else
  install -m 700 "$tmp/source/bin/crossrepo.py" "$INSTALL_ROOT/crossrepo.py"
  install -m 700 "$tmp/source/bin/git-askpass.sh" "$INSTALL_ROOT/git-askpass.sh"
  {
    printf '%s\n' '#!/usr/bin/env bash' 'set -Eeuo pipefail'
    printf 'root=%q\nscript=%q\n' "$MONO_ROOT" "$INSTALL_ROOT/crossrepo.py"
    printf '%s\n'       'export AUTODROID_CROSSREPO_ROOT="${AUTODROID_CROSSREPO_ROOT:-$root}"'       'export GITHUB_TOKEN="${GITHUB_TOKEN:-${GH_TOKEN:-$(gh auth token)}}" '       'exec python3 "$script" "$@"'
  } > "$launcher"
  chmod 700 "$launcher"
  pass "native runtime (container engine unavailable)"
fi
case ":$PATH:" in *":$BIN_DIR:"*) ;; *) printf '[INFO] Add to PATH: export PATH="%s:$PATH"\n' "$BIN_DIR" ;; esac
if [ -n "$OWNER" ]; then
  args=(--root "$MONO_ROOT" init --owner "$OWNER" --parent-repo "$PARENT" --create-parent --commit --push)
  IFS=',' read -r -a excluded <<< "$EXCLUDES"
  for repo in "${excluded[@]}"; do [ -z "$repo" ] || args+=(--exclude "$repo"); done
  "$launcher" "${args[@]}"
  pass "A: authenticated"
  pass "B: built private parent and child reticulum"
  pass "C: committed, pushed, and receipt verified"
fi
printf '\n[READY] %s\n' "$launcher"
printf 'Status: %s status\n' "$launcher"
