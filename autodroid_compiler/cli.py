from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .compiler import CompileError, compile_manifest, verify_manifest


def _read(path: str) -> dict:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise CompileError(f"{path} must contain a JSON object")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile bounded Android scripts into Logic Lattice manifests")
    subparsers = parser.add_subparsers(dest="command")
    verify_parser = subparsers.add_parser("verify", help="verify a manifest hash")
    verify_parser.add_argument("manifest")
    parser.add_argument("--app-doc")
    parser.add_argument("--script")
    parser.add_argument("--policy")
    parser.add_argument("--out")
    args = parser.parse_args()

    try:
        if args.command == "verify":
            ok = verify_manifest(_read(args.manifest))
            print("VALID" if ok else "INVALID")
            return 0 if ok else 1
        if not all((args.app_doc, args.script, args.policy, args.out)):
            parser.error("--app-doc, --script, --policy and --out are required")
        manifest = compile_manifest(_read(args.app_doc), _read(args.script), _read(args.policy))
        destination = Path(args.out)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"PROPOSED {destination} sha256={manifest['manifest_sha256']}")
        return 0
    except (OSError, json.JSONDecodeError, CompileError) as exc:
        print(f"REJECTED {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

