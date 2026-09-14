#!/usr/bin/env python3
"""Grok Auto Cross-Repo: authorization-preserving Git superprojects."""

from __future__ import annotations
import argparse, json, os, re, subprocess, sys, urllib.error, urllib.parse, urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

API = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
DEFAULT_ROOT = Path(os.environ.get("AUTODROID_CROSSREPO_ROOT", Path.home() / "mono-repo")).expanduser()
SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
ASKPASS = Path(__file__).with_name("git-askpass.sh")

class CrossRepoError(RuntimeError): pass

@dataclass(frozen=True)
class Repo:
    full_name: str
    name: str
    owner: str
    clone_url: str
    default_branch: str
    private: bool
    fork: bool = False
    archived: bool = False
    @property
    def path(self) -> str:
        return f"repos/{safe_segment(self.owner)}/{safe_segment(self.name)}"

def now() -> str: return datetime.now(timezone.utc).isoformat()

def safe_segment(value: str) -> str:
    if not SAFE.fullmatch(value):
        raise CrossRepoError(f"unsafe repository path segment: {value!r}")
    return value

def atomic_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)

def github(method: str, path: str, payload: Any | None = None) -> Any:
    if not TOKEN: raise CrossRepoError("GITHUB_TOKEN or GH_TOKEN is required")
    body = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(f"{API}{path}", data=body, method=method, headers={
        "Accept": "application/vnd.github+json", "Authorization": f"Bearer {TOKEN}",
        "Content-Type": "application/json", "User-Agent": "grok-auto-cross-repo/1",
        "X-GitHub-Api-Version": "2022-11-28"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
            return json.loads(raw.decode()) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        raise CrossRepoError(f"GitHub API {method} {path} failed ({exc.code}): {detail}") from exc
    except urllib.error.URLError as exc:
        raise CrossRepoError(f"GitHub API unavailable: {exc}") from exc

def repo_from_api(item: dict[str, Any]) -> Repo:
    owner, name = str(item["owner"]["login"]), str(item["name"])
    return Repo(f"{owner}/{name}", name, owner, str(item["clone_url"]),
                str(item.get("default_branch") or "main"), bool(item.get("private")),
                bool(item.get("fork")), bool(item.get("archived")))

def current_login() -> str: return str(github("GET", "/user")["login"])

def list_accessible_repos() -> list[Repo]:
    repos, page = [], 1
    while True:
        query = urllib.parse.urlencode({"affiliation": "owner,collaborator,organization_member",
            "per_page": 100, "page": page, "sort": "full_name"})
        batch = github("GET", f"/user/repos?{query}")
        repos.extend(repo_from_api(item) for item in batch)
        if len(batch) < 100: return repos
        page += 1

def fetch_repo(full_name: str) -> Repo:
    owner, separator, name = full_name.partition("/")
    if not separator: raise CrossRepoError(f"--repo must be owner/name, got {full_name!r}")
    safe_segment(owner); safe_segment(name)
    return repo_from_api(github("GET", f"/repos/{owner}/{name}"))

def select_repos(candidates: Iterable[Repo], *, owner: str | None, excludes: set[str],
                 include_forks: bool, include_archived: bool) -> list[Repo]:
    owner_fold = owner.casefold() if owner else None
    excluded = {value.casefold() for value in excludes}
    selected = [repo for repo in candidates
        if (not owner_fold or repo.owner.casefold() == owner_fold)
        and repo.name.casefold() not in excluded and repo.full_name.casefold() not in excluded
        and (include_forks or not repo.fork) and (include_archived or not repo.archived)]
    return sorted(selected, key=lambda repo: repo.full_name.casefold())

def git_env() -> dict[str, str]:
    env = os.environ.copy(); env["GIT_TERMINAL_PROMPT"] = "0"
    if TOKEN and ASKPASS.is_file():
        env["GIT_ASKPASS"] = str(ASKPASS); env["GIT_ASKPASS_REQUIRE"] = "force"
    return env

def run_git(args: list[str], *, cwd: Path | None = None, check: bool = True,
            capture: bool = True) -> subprocess.CompletedProcess[str]:
    command = ["git", "-c", "credential.helper=", *args]
    result = subprocess.run(command, cwd=cwd, env=git_env(), text=True,
        stdout=subprocess.PIPE if capture else None, stderr=subprocess.PIPE if capture else None)
    if check and result.returncode:
        message = (result.stderr or result.stdout or "").strip()
        raise CrossRepoError(f"{' '.join(command)} failed: {message}")
    return result

def remote_repo_state(owner: str, name: str, create: bool) -> tuple[str, bool]:
    try:
        data = github("GET", f"/repos/{owner}/{name}")
        return str(data["clone_url"]), int(data.get("size", 0)) > 0
    except CrossRepoError as exc:
        if "(404)" not in str(exc) or not create: raise
    endpoint = "/user/repos" if owner.casefold() == current_login().casefold() else f"/orgs/{owner}/repos"
    data = github("POST", endpoint, {"name": name, "private": True,
        "description": "Grok Auto Cross-Repo authorization-preserving superproject",
        "has_issues": True, "has_projects": False, "has_wiki": False, "auto_init": False})
    return str(data["clone_url"]), False

def prepare_parent(root: Path, parent_remote: str | None, remote_has_commits: bool) -> None:
    if (root / ".git").exists(): return
    if root.exists() and any(root.iterdir()):
        raise CrossRepoError(f"{root} is not empty and is not a Git repository")
    if parent_remote and remote_has_commits:
        root.parent.mkdir(parents=True, exist_ok=True)
        run_git(["clone", parent_remote, str(root)], capture=False)
    else:
        root.mkdir(parents=True, exist_ok=True); run_git(["init", "-b", "main"], cwd=root)
    run_git(["config", "user.name", "Grok Auto Cross-Repo"], cwd=root)
    run_git(["config", "user.email", "cross-repo@users.noreply.github.com"], cwd=root)

def ensure_origin(root: Path, url: str) -> None:
    found = run_git(["remote", "get-url", "origin"], cwd=root, check=False)
    if found.returncode: run_git(["remote", "add", "origin", url], cwd=root)
    elif found.stdout.strip() != url:
        raise CrossRepoError(f"origin is {found.stdout.strip()!r}, expected {url!r}; refusing rewrite")

def module_registered(root: Path, path: str) -> bool:
    result = run_git(["config", "-f", ".gitmodules", "--get-regexp",
                      r"^submodule\..*\.path$"], cwd=root, check=False)
    return result.returncode == 0 and any(
        line.rsplit(" ", 1)[-1] == path for line in result.stdout.splitlines())

def add_or_update_module(root: Path, repo: Repo, transport: str) -> dict[str, Any]:
    relative, target = repo.path, root / repo.path
    url = f"git@github.com:{repo.full_name}.git" if transport == "ssh" else repo.clone_url
    if module_registered(root, relative):
        run_git(["submodule", "sync", "--", relative], cwd=root)
        run_git(["submodule", "update", "--init", "--recursive", "--", relative],
                cwd=root, capture=False)
    else:
        if target.exists() and any(target.iterdir()):
            raise CrossRepoError(f"{relative} exists but is not a registered submodule")
        target.parent.mkdir(parents=True, exist_ok=True)
        run_git(["-c", "protocol.file.allow=always", "submodule", "add", "--name",
                 f"{safe_segment(repo.owner)}__{safe_segment(repo.name)}", "-b",
                 repo.default_branch, url, relative], cwd=root, capture=False)
    commit = run_git(["-C", relative, "rev-parse", "HEAD"], cwd=root).stdout.strip()
    return {**asdict(repo), "path": relative, "url": url, "commit": commit}

def write_receipt(root: Path, operation: str, status: str, details: dict[str, Any]) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = root / "receipts" / f"{stamp}-{operation}.json"
    atomic_json(path, {"schema": "grok-auto.cross-repo.receipt.v1",
        "created_at": now(), "operation": operation, "status": status, "details": details})
    return path

def commit_if_changed(root: Path, message: str) -> bool:
    run_git(["add", ".gitmodules", "crossrepo.lock.json", "receipts", "repos"], cwd=root)
    if not run_git(["status", "--porcelain"], cwd=root).stdout.strip(): return False
    run_git(["commit", "-m", message], cwd=root, capture=False); return True

def command_init(args: argparse.Namespace) -> int:
    root, owner = args.root.resolve(), args.owner or current_login()
    safe_segment(owner); excludes = set(args.exclude)
    parent_remote, remote_has_commits = None, False
    if args.parent_repo:
        safe_segment(args.parent_repo)
        excludes.update({args.parent_repo, f"{owner}/{args.parent_repo}"})
        parent_remote, remote_has_commits = remote_repo_state(owner, args.parent_repo, args.create_parent)
    prepare_parent(root, parent_remote, remote_has_commits)
    if parent_remote: ensure_origin(root, parent_remote)
    candidates = [fetch_repo(name) for name in args.repo] if args.repo else list_accessible_repos()
    repos = select_repos(candidates, owner=owner if not args.repo else None, excludes=excludes,
        include_forks=args.include_forks, include_archived=args.include_archived)
    if not repos: raise CrossRepoError("repository selection is empty")
    completed, failed = [], []
    for index, repo in enumerate(repos, 1):
        print(f"[{index}/{len(repos)}] {repo.full_name}")
        try: completed.append(add_or_update_module(root, repo, args.transport))
        except CrossRepoError as exc: failed.append({"repo": repo.full_name, "error": str(exc)})
    atomic_json(root / "crossrepo.lock.json", {"schema": "grok-auto.cross-repo.lock.v1",
        "generated_at": now(), "owner": owner, "root": ".", "repositories": completed})
    outcome = "partial" if failed else "verified"
    receipt = write_receipt(root, "init", outcome,
        {"selected": len(repos), "completed": len(completed), "failed": failed})
    if failed:
        print(f"[PARTIAL] {len(failed)} failed; receipt={receipt}", file=sys.stderr); return 2
    if args.commit: commit_if_changed(root, f"Initialize Cross-Repo with {len(completed)} repositories")
    if args.push:
        if not parent_remote: raise CrossRepoError("--push requires --parent-repo")
        run_git(["push", "-u", "origin", "HEAD:main"], cwd=root, capture=False)
    print(f"[VERIFIED] {len(completed)} repositories; receipt={receipt}"); return 0

def command_sync(args: argparse.Namespace) -> int:
    root = args.root.resolve()
    if not (root / ".gitmodules").is_file(): raise CrossRepoError(f"{root} is not Cross-Repo")
    run_git(["submodule", "sync", "--recursive"], cwd=root, capture=False)
    command = ["submodule", "update", "--init", "--recursive"]
    if args.remote: command.append("--remote")
    run_git(command, cwd=root, capture=False)
    lines = run_git(["submodule", "status", "--recursive"], cwd=root).stdout.splitlines()
    receipt = write_receipt(root, "sync", "verified", {"remote": args.remote, "modules": lines})
    if args.commit: commit_if_changed(root, "Sync Cross-Repo repository pointers")
    if args.push: run_git(["push"], cwd=root, capture=False)
    print(f"[VERIFIED] {len(lines)} module entries; receipt={receipt}"); return 0

def status_rows(root: Path) -> list[dict[str, str]]:
    meanings = {" ": "pinned", "-": "not_initialized", "+": "moved", "U": "conflict"}; rows = []
    for raw in run_git(["submodule", "status", "--recursive"], cwd=root).stdout.splitlines():
        if not raw: continue
        parts = raw[1:].strip().split()
        rows.append({"path": parts[1] if len(parts) > 1 else "unknown",
            "commit": parts[0] if parts else "", "state": meanings.get(raw[0], "unknown")})
    return rows

def command_status(args: argparse.Namespace) -> int:
    rows = status_rows(args.root.resolve())
    if args.json: print(json.dumps({"root": str(args.root.resolve()), "repositories": rows}, indent=2))
    else:
        for row in rows: print(f"{row['state']:16} {row['path']:48} {row['commit']}")
        print(f"{len(rows)} module entries")
    return 1 if any(row["state"] in {"moved", "conflict", "unknown"} for row in rows) else 0

def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="Grok Auto Cross-Repo")
    result.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    commands = result.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")
    init.add_argument("--owner"); init.add_argument("--repo", action="append", default=[])
    init.add_argument("--exclude", action="append", default=[])
    init.add_argument("--include-forks", action="store_true")
    init.add_argument("--include-archived", action="store_true")
    init.add_argument("--transport", choices=("https", "ssh"), default="https")
    init.add_argument("--parent-repo"); init.add_argument("--create-parent", action="store_true")
    init.add_argument("--commit", action="store_true"); init.add_argument("--push", action="store_true")
    init.set_defaults(handler=command_init)
    sync = commands.add_parser("sync")
    sync.add_argument("--remote", action="store_true"); sync.add_argument("--commit", action="store_true")
    sync.add_argument("--push", action="store_true"); sync.set_defaults(handler=command_sync)
    status = commands.add_parser("status"); status.add_argument("--json", action="store_true")
    status.set_defaults(handler=command_status)
    return result

def main() -> int:
    args = parser().parse_args()
    try: return int(args.handler(args))
    except (CrossRepoError, OSError, ValueError) as exc:
        print(f"[BLOCKED] {exc}", file=sys.stderr); return 1

if __name__ == "__main__": sys.exit(main())
