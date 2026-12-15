#!/usr/bin/env python3
"""Generate the GitHub Release notes for go-archive."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(name: str) -> dict:
    with (ROOT / name).open(encoding="utf-8") as handle:
        return json.load(handle)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True, help="release tag")
    parser.add_argument("--output", help="write notes to this file instead of stdout")
    args = parser.parse_args()

    versions = load("versions.json")["versions"]
    platforms = load("scripts/platforms.json")["platforms"]

    lines = [
        f"# Go Archive {args.tag}",
        "",
        "本 Release 由 [go-archive](https://github.com/xopenbeta/go-archive) 自动构建。"
        "产物为 Go 官方预编译工具链的重新打包版本，工具链本身未经修改。",
        "",
        "## 包含版本",
        "",
        "| 分支 | 版本 |",
        "|------|------|",
    ]
    for entry in versions:
        lines.append(f"| {entry['branch']} | {entry['version']} |")

    lines.extend(
        [
            "",
            "## 平台",
            "",
            "| 平台 | 上游目标 | 归档格式 |",
            "|------|----------|----------|",
        ]
    )
    for platform in platforms:
        lines.append(
            f"| {platform['os']}-{platform['arch']} | "
            f"{platform['goos']}/{platform['goarch']} | {platform['format']} |"
        )

    lines.extend(
        [
            "",
            "## 产物命名",
            "",
            "```",
            "go-{version}-{os}-{arch}.tar.gz   # macOS / Linux",
            "go-{version}-{os}-{arch}.zip      # Windows",
            "```",
            "",
            "每个归档附带对应的 `.sha256` 校验文件，全部归档另有一个汇总的 `SHA256SUMS`。",
            "",
            "## 使用方法",
            "",
            "macOS / Linux：",
            "",
            "```bash",
            "tar xzf go-<version>-<os>-<arch>.tar.gz",
            "cd go-<version>-<os>-<arch>",
            'export PATH="$PWD/bin:$PATH"',
            "go version",
            "```",
            "",
            "Windows（PowerShell）：",
            "",
            "```powershell",
            "Expand-Archive go-<version>-windows-x86_64.zip -DestinationPath .",
            "cd go-<version>-windows-x86_64",
            '$env:Path = "$PWD\\bin;" + $env:Path',
            "go version",
            "```",
            "",
            "## 校验",
            "",
            "```bash",
            "sha256sum -c go-<version>-<os>-<arch>.tar.gz.sha256",
            "# macOS 没有 sha256sum 时:",
            "shasum -a 256 -c go-<version>-<os>-<arch>.tar.gz.sha256",
            "```",
            "",
            "`versions.json` 固定了每个版本的精确补丁号和上游 SHA256；构建时会再次校验。",
            "",
            "## 许可证",
            "",
            "仓库脚本使用 MIT License；归档内的 Go 工具链遵循 Go 项目许可证，"
            "`LICENSE` 与 `PATENTS` 随工具链一并保留。",
            "",
        ]
    )

    rendered = "\n".join(lines)
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
