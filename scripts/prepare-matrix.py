#!/usr/bin/env python3
"""Turn versions.json + platforms.json into the GitHub Actions build matrix."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(name: str) -> dict:
    with (ROOT / name).open(encoding="utf-8") as handle:
        return json.load(handle)


def main() -> int:
    versions = load("versions.json")["versions"]
    platforms = load("scripts/platforms.json")["platforms"]

    wanted = [
        token.strip()
        for token in os.environ.get("VERSIONS_FILTER", "").split(",")
        if token.strip()
    ]

    if wanted:
        known = {entry["branch"] for entry in versions} | {
            entry["version"] for entry in versions
        }
        unknown = sorted(token for token in wanted if token not in known)
        if unknown:
            print(f"error: unknown Go versions: {', '.join(unknown)}", file=sys.stderr)
            return 1

        selected = [
            entry
            for entry in versions
            if entry["branch"] in wanted or entry["version"] in wanted
        ]
        if not selected:
            print(f"error: no Go versions matched: {', '.join(wanted)}", file=sys.stderr)
            return 1
        versions = selected

    seen_versions = set()
    for entry in versions:
        version = entry.get("version", "")
        branch = entry.get("branch", "")
        if not version or not branch:
            print("error: versions.json entries need both branch and version", file=sys.stderr)
            return 1
        if ".".join(version.split(".")[:2]) != branch:
            print(
                f"error: version {version} does not belong to branch {branch}",
                file=sys.stderr,
            )
            return 1
        if version in seen_versions:
            print(f"error: duplicate Go version: {version}", file=sys.stderr)
            return 1
        seen_versions.add(version)

    matrix = []
    for entry in versions:
        version = entry["version"]
        for platform in platforms:
            platform_id = f"{platform['os']}-{platform['arch']}"
            if platform.get("format") not in {"tar.gz", "zip"}:
                print(
                    f"error: invalid format for {platform_id}: {platform.get('format')}",
                    file=sys.stderr,
                )
                return 1
            sha256 = entry.get("sha256", {}).get(platform_id)
            if not sha256:
                print(
                    f"error: versions.json has no sha256 for {version} / {platform_id}",
                    file=sys.stderr,
                )
                return 1
            if not isinstance(sha256, str) or len(sha256) != 64 or any(
                char not in "0123456789abcdef" for char in sha256
            ):
                print(
                    f"error: invalid sha256 for {version} / {platform_id}: {sha256!r}",
                    file=sys.stderr,
                )
                return 1

            package_name = f"go-{version}-{platform_id}"
            matrix.append(
                {
                    "version": version,
                    "branch": entry["branch"],
                    "platform": platform_id,
                    "os": platform["os"],
                    "arch": platform["arch"],
                    "goos": platform["goos"],
                    "goarch": platform["goarch"],
                    "runner": platform["runner"],
                    "format": platform["format"],
                    "sha256": sha256,
                    "package_name": package_name,
                    "archive_name": f"{package_name}.{platform['format']}",
                }
            )

    if not matrix:
        print("error: empty build matrix", file=sys.stderr)
        return 1

    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"matrix={json.dumps(matrix, separators=(',', ':'))}\n")
            handle.write(f"versions={json.dumps(versions, separators=(',', ':'))}\n")
            handle.write(f"expected_count={len(matrix)}\n")
    else:
        print(
            json.dumps(
                {
                    "matrix": matrix,
                    "versions": versions,
                    "expected_count": len(matrix),
                },
                indent=2,
                ensure_ascii=False,
            )
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
