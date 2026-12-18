"""Local KEMS diagnostic comparison, focused checks and release evidence."""

import argparse
import hashlib
import json
import runpy
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEMS = ROOT / "custom_components/kems"
GROUPS = {
    "release": "release_publishing or update_bundle or development_tools",
    "diagnostics": "diagnostic or development_tools or shadow_validation",
    "energy": "cheap_grid or dynamic_import or intelligent_dispatch",
}


def verify(version, sha, tag_sha, release, bundle, checksum):
    """Verify downloaded bytes and exact release identity independently."""
    digest = hashlib.sha256(bundle).hexdigest()
    parsed = json.loads(bundle)
    if not (
        sha == tag_sha
        and release["tag_name"] == version
        and release["draft"] is False
        and release["published_at"]
        and checksum.strip() == f"{digest}  kems-bundle.json"
        and parsed["bundle"] == version
        and parsed["components"]["kems_core"]["version"] == version
        and parsed["components"]["dashboard"]["version"] == version
    ):
        raise ValueError("Release identity or bundle integrity mismatch")
    return {"version": version, "commit": sha, "sha256": digest, "verified": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="action")
    diag = commands.add_parser("diag")
    diag.add_argument("current", type=Path)
    diag.add_argument("--previous", type=Path)
    commands.add_parser("test").add_argument("group", choices=GROUPS)
    commands.add_parser("status")
    check = commands.add_parser("verify")
    check.add_argument("directory", type=Path)
    check.add_argument("sha")
    check.add_argument("tag_sha")
    args = parser.parse_args()
    version = json.loads((KEMS / "manifest.json").read_text())["version"]
    if args.action == "test":
        command = [sys.executable, "-m", "pytest", "-q", "-k", GROUPS[args.group]]
        sys.exit(subprocess.call(command, cwd=ROOT))
    if args.action == "diag":
        module = runpy.run_path(str(KEMS / "kems_core/diagnostic_summary.py"))
        current = json.loads(args.current.read_text())
        result = {"summary": module["summary"](current)}
        if args.previous:
            previous = json.loads(args.previous.read_text())
            result["changes"] = module["changes"](previous, current)
    elif args.action == "verify":
        directory = args.directory
        result = verify(
            version,
            args.sha,
            args.tag_sha,
            json.loads((directory / "release.json").read_text()),
            (directory / "kems-bundle.json").read_bytes(),
            (directory / "kems-bundle.json.sha256").read_text(),
        )
    else:
        result = json.loads((ROOT / "docs/development-status.json").read_text())
        result["source_version"] = version
        result["commit"] = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip()
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
