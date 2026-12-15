#!/usr/bin/env bash
#
# Refresh versions.json with the latest patch release of every tracked Go branch
# and the upstream SHA256 of every configured platform.
#
#   ./scripts/check-versions.sh           # update versions.json
#   ./scripts/check-versions.sh --check   # exit 1 if versions.json is stale

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if ! command -v python3 >/dev/null 2>&1; then
    echo "error: python3 is required" >&2
    exit 1
fi

python3 - "$ROOT" "$@" <<'PY'
from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path


def main() -> int:
    root = Path(sys.argv[1])
    check_only = False
    for argument in sys.argv[2:]:
        if argument == "--check":
            check_only = True
        else:
            print("usage: scripts/check-versions.sh [--check]", file=sys.stderr)
            return 2

    versions_path = root / "versions.json"
    platforms_path = root / "scripts" / "platforms.json"

    with versions_path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    with platforms_path.open(encoding="utf-8") as handle:
        platforms = json.load(handle)["platforms"]

    request = urllib.request.Request(
        "https://go.dev/dl/?mode=json&include=all",
        headers={"User-Agent": "go-archive/check-versions"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        releases = json.load(response)

    # short version (1.27.5) -> {"branch": "1.27", "files": {(goos, goarch): file}}
    releases_by_version: dict[str, dict] = {}
    for release in releases:
        match = re.fullmatch(r"go(1\.\d+)\.(\d+)", release.get("version", ""))
        if not match or not release.get("stable"):
            continue
        version = f"{match.group(1)}.{match.group(2)}"
        branch = ".".join(version.split(".")[:2])
        files = {
            (item.get("os"), item.get("arch")): item
            for item in release.get("files", [])
            if item.get("kind") == "archive"
        }
        releases_by_version[version] = {"branch": branch, "files": files}

    def version_key(version: str) -> tuple[int, ...]:
        return tuple(int(part) for part in version.split("."))

    latest_by_branch: dict[str, dict] = {}
    for version, info in releases_by_version.items():
        branch = info["branch"]
        current = latest_by_branch.get(branch)
        if current is None or version_key(version) > version_key(current["version"]):
            latest_by_branch[branch] = {
                "version": version,
                "files": info["files"],
            }

    updated_versions = []
    changed = False

    for entry in data["versions"]:
        branch = entry["branch"]
        latest = latest_by_branch.get(branch)
        if latest is None:
            print(f"error: no stable release found for Go {branch}", file=sys.stderr)
            return 1

        sha256_by_platform = {}
        for platform in platforms:
            platform_id = f"{platform['os']}-{platform['arch']}"
            file_info = latest["files"].get((platform["goos"], platform["goarch"]))
            if not file_info:
                print(
                    f"error: Go {latest['version']} has no archive for "
                    f"{platform['goos']}/{platform['goarch']} ({platform_id})",
                    file=sys.stderr,
                )
                return 1
            sha256_by_platform[platform_id] = file_info["sha256"]

        updated = {
            "branch": branch,
            "version": latest["version"],
            "sha256": sha256_by_platform,
        }
        if updated != entry:
            changed = True
            if entry.get("version") != latest["version"]:
                print(f"{branch}: {entry.get('version')} -> {latest['version']}")
            else:
                print(f"{branch}: sha256 updated ({latest['version']})")
        updated_versions.append(updated)

    updated_data = dict(data)
    updated_data["versions"] = updated_versions
    rendered = json.dumps(updated_data, indent=2, ensure_ascii=False) + "\n"

    tracked_branches = {entry["branch"] for entry in updated_versions}
    if tracked_branches:
        newest_tracked = max(tracked_branches, key=version_key)
        newer_branches = sorted(
            (branch for branch in latest_by_branch if version_key(branch) > version_key(newest_tracked)),
            key=version_key,
        )
        if newer_branches:
            print(
                "note: newer Go branches are available but not tracked: "
                + ", ".join(newer_branches),
                file=sys.stderr,
            )

    if check_only:
        if changed:
            print(
                "versions.json is stale; run ./scripts/check-versions.sh to update it",
                file=sys.stderr,
            )
            return 1
        print("versions.json is up to date")
        return 0

    if changed:
        versions_path.write_text(rendered, encoding="utf-8")
        print(f"updated {versions_path}")
    else:
        print("versions.json is up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY
