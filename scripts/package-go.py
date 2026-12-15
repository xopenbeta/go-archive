#!/usr/bin/env python3
"""Repackage an official Go distribution as a go-archive release archive.

The upstream archive is downloaded from dl.google.com, verified against a pinned
SHA256, unpacked, and repacked with a versioned top-level directory plus a small
amount of archive metadata.  The Go toolchain itself is not modified.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
UPSTREAM_BASE = "https://dl.google.com/go"
VERSION_RE = re.compile(r"^\d+\.\d+(?:\.\d+)?$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SUPPORTED_FORMATS = {"tar.gz", "zip"}


def log(message: str) -> None:
    print(f"==> {message}", flush=True)


def load_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, destination: Path, attempts: int = 3) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + ".part")
    log(f"download {url}")

    curl = shutil.which("curl")
    if curl:
        try:
            result = subprocess.run(
                [
                    curl,
                    "-fL",
                    "-sS",
                    "--retry",
                    "3",
                    "--retry-delay",
                    "3",
                    "--connect-timeout",
                    "30",
                    "-o",
                    str(partial),
                    url,
                ],
                timeout=900,
            )
        except subprocess.TimeoutExpired:
            result = None
        if result is not None and result.returncode == 0 and partial.is_file():
            partial.replace(destination)
            return
        if partial.exists():
            partial.unlink()
        log("curl download failed; falling back to Python download")

    request = urllib.request.Request(url, headers={"User-Agent": "go-archive"})
    last_error: Exception | None = None

    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=120) as response, partial.open(
                "wb"
            ) as handle:
                shutil.copyfileobj(response, handle, length=1024 * 1024)
            partial.replace(destination)
            return
        except Exception as exc:  # noqa: BLE001 - surface a compact error to the user
            last_error = exc
            if partial.exists():
                partial.unlink()
            if attempt < attempts:
                delay = 3 * attempt
                log(f"download failed (attempt {attempt}/{attempts}): {exc}; retrying in {delay}s")
                time.sleep(delay)

    raise SystemExit(f"error: failed to download {url}: {last_error}")


def ensure_upstream(url: str, cache_path: Path, expected_sha256: str) -> None:
    if cache_path.exists():
        if sha256_file(cache_path) == expected_sha256:
            log(f"reuse cached {cache_path.name}")
            return
        log(f"discard cached file with unexpected sha256: {cache_path.name}")
        cache_path.unlink()

    download(url, cache_path)
    actual = sha256_file(cache_path)
    if actual != expected_sha256:
        cache_path.unlink()
        raise SystemExit(
            f"error: upstream sha256 mismatch for {cache_path.name}: "
            f"expected {expected_sha256}, got {actual}"
        )


def normalize_archive_name(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    parts = tuple(part for part in path.parts if part not in ("", "."))
    if path.is_absolute() or any(part == ".." for part in parts):
        raise SystemExit(f"error: unsafe path in upstream archive: {name}")
    if not parts or parts[0] != "go":
        raise SystemExit(f"error: unexpected path outside go/ in upstream archive: {name}")
    return PurePosixPath(*parts)


def validate_tar_members(members: list[tarfile.TarInfo]) -> None:
    for member in members:
        path = normalize_archive_name(member.name)
        if member.issym():
            target = PurePosixPath(member.linkname)
            if target.is_absolute():
                raise SystemExit(f"error: absolute symlink in upstream archive: {member.name}")
            resolved = posixpath.normpath(
                posixpath.join(str(path.parent), str(target))
            )
            if resolved != "go" and not resolved.startswith("go/"):
                raise SystemExit(
                    f"error: symlink escapes go/ in upstream archive: {member.name} -> {member.linkname}"
                )
        elif member.islnk():
            target = normalize_archive_name(member.linkname)
            if not target.parts:
                raise SystemExit(f"error: invalid hardlink in upstream archive: {member.name}")


def extract_upstream(archive_path: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)

    if archive_path.name.endswith(".tar.gz"):
        with tarfile.open(archive_path, "r:gz") as tar:
            members = tar.getmembers()
            if not members:
                raise SystemExit(f"error: upstream archive is empty: {archive_path}")
            validate_tar_members(members)
            if hasattr(tarfile, "data_filter"):
                tar.extractall(destination, filter="data")
            else:  # pragma: no cover - fallback for Python < 3.12
                tar.extractall(destination)
    elif archive_path.name.endswith(".zip"):
        with zipfile.ZipFile(archive_path) as zf:
            names = zf.namelist()
            if not names:
                raise SystemExit(f"error: upstream archive is empty: {archive_path}")
            for name in names:
                normalize_archive_name(name)
            zf.extractall(destination)
    else:
        raise SystemExit(f"error: unsupported upstream archive format: {archive_path.name}")

    entries = sorted(entry.name for entry in destination.iterdir())
    if entries != ["go"]:
        raise SystemExit(f"error: unexpected upstream archive layout: {entries}")


def write_metadata(
    package_dir: Path,
    version: str,
    platform: dict,
    platform_id: str,
    upstream_url: str,
    upstream_sha256: str,
) -> None:
    archive_label = f"go-{version}-{platform_id}"
    (package_dir / "VERSION.txt").write_bytes(
        (
            "\n".join(
                [
                    f"Go version: go{version}",
                    f"Archive: {archive_label}",
                    f"Platform: {platform['os']}/{platform['arch']} "
                    f"(GOOS={platform['goos']}, GOARCH={platform['goarch']})",
                    f"Upstream: {upstream_url}",
                    f"Upstream SHA256: {upstream_sha256}",
                    "Packaged by: https://github.com/xopenbeta/go-archive",
                    "",
                ]
            )
        ).encode("utf-8")
    )

    title = f"Go {version} for {platform['os']}/{platform['arch']}"
    lines = [
        title,
        "=" * len(title),
        "",
        "This archive contains the official Go toolchain, repackaged by go-archive.",
        "The upstream URL and SHA256 are recorded in VERSION.txt.",
        "",
    ]
    if platform["os"] == "windows":
        lines.extend(
            [
                "Usage (Windows PowerShell)",
                "--------------------------",
                f"Expand-Archive {archive_label}.zip -DestinationPath .",
                f"cd {archive_label}",
                '$env:Path = "$PWD\\bin;" + $env:Path',
                "go version",
            ]
        )
    else:
        lines.extend(
            [
                "Usage (macOS / Linux)",
                "---------------------",
                f"tar xzf {archive_label}.tar.gz",
                f"cd {archive_label}",
                'export PATH="$PWD/bin:$PATH"',
                "go version",
            ]
        )
    lines.extend(
        [
            "",
            "The toolchain finds GOROOT automatically from bin/go; GOROOT does not",
            "need to be set. Set GOTOOLCHAIN=local to prevent Go from downloading a",
            "different toolchain.",
            "",
            "Verify the archive with the .sha256 file published next to it.",
            "",
        ]
    )
    (package_dir / "README.txt").write_bytes("\n".join(lines).encode("utf-8"))


def create_tar_gz(source_dir: Path, archive_path: Path, arcname: str) -> None:
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive_path, "w:gz") as tar:
        tar.add(source_dir, arcname=arcname)


def create_zip(source_dir: Path, archive_path: Path, arcname: str) -> None:
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(
        archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as zf:
        for path in sorted(source_dir.rglob("*")):
            relative = path.relative_to(source_dir).as_posix()
            if path.is_dir():
                info = zipfile.ZipInfo.from_file(path, f"{arcname}/{relative}/")
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, b"")
            else:
                zf.write(path, f"{arcname}/{relative}")


def find_platform(platforms: list[dict], platform_id: str) -> dict:
    for platform in platforms:
        if f"{platform['os']}-{platform['arch']}" == platform_id:
            if platform["format"] not in SUPPORTED_FORMATS:
                raise SystemExit(
                    f"error: unsupported format for {platform_id}: {platform['format']}"
                )
            return platform
    raise SystemExit(f"error: unknown platform: {platform_id}")


def expected_sha256_from_versions(
    versions: list[dict], version: str, platform_id: str
) -> str:
    for entry in versions:
        if entry.get("version") == version:
            sha256 = entry.get("sha256", {}).get(platform_id)
            if not sha256:
                raise SystemExit(
                    f"error: versions.json has no sha256 for {version} / {platform_id}"
                )
            return sha256
    raise SystemExit(f"error: unknown Go version: {version}")


def normalize_version(version: str) -> str:
    if version.startswith("go"):
        version = version[2:]
    if not VERSION_RE.fullmatch(version):
        raise SystemExit(f"error: invalid Go version: {version!r}")
    return version


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="Go version without the go prefix, e.g. 1.27.5")
    parser.add_argument(
        "--platform",
        required=True,
        help="go-archive platform id, e.g. linux-x86_64 or macos-arm64",
    )
    parser.add_argument(
        "--sha256",
        help="expected upstream SHA256; defaults to the value pinned in versions.json",
    )
    parser.add_argument(
        "--versions-file",
        default=str(ROOT / "versions.json"),
        help="path to versions.json",
    )
    parser.add_argument(
        "--platforms-file",
        default=str(ROOT / "scripts" / "platforms.json"),
        help="path to platforms.json",
    )
    parser.add_argument("--output-dir", default=str(ROOT / "dist"), help="archive output directory")
    parser.add_argument(
        "--work-dir",
        default=str(ROOT / ".work"),
        help="directory for downloaded and temporary files",
    )
    args = parser.parse_args()

    version = normalize_version(args.version)
    platforms = load_json(Path(args.platforms_file))["platforms"]
    platform = find_platform(platforms, args.platform)
    platform_id = f"{platform['os']}-{platform['arch']}"

    if args.sha256:
        expected_sha256 = args.sha256.strip().lower()
        if not SHA256_RE.fullmatch(expected_sha256):
            raise SystemExit(f"error: invalid --sha256 value: {args.sha256!r}")
    else:
        versions = load_json(Path(args.versions_file))["versions"]
        expected_sha256 = expected_sha256_from_versions(versions, version, platform_id)

    output_dir = Path(args.output_dir)
    work_dir = Path(args.work_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    upstream_name = (
        f"go{version}.{platform['goos']}-{platform['goarch']}.{platform['format']}"
    )
    upstream_url = f"{UPSTREAM_BASE}/{upstream_name}"
    upstream_cache = work_dir / "upstream" / upstream_name

    log(f"Go {version} / {platform_id} / {upstream_name}")
    ensure_upstream(upstream_url, upstream_cache, expected_sha256)

    package_name = f"go-{version}-{platform_id}"
    archive_path = output_dir / f"{package_name}.{platform['format']}"

    with tempfile.TemporaryDirectory(prefix="stage-", dir=work_dir) as temporary:
        stage_dir = Path(temporary)
        extract_upstream(upstream_cache, stage_dir)

        extracted = stage_dir / "go"
        package_dir = stage_dir / package_name
        extracted.rename(package_dir)

        write_metadata(
            package_dir=package_dir,
            version=version,
            platform=platform,
            platform_id=platform_id,
            upstream_url=upstream_url,
            upstream_sha256=expected_sha256,
        )

        if platform["format"] == "tar.gz":
            create_tar_gz(package_dir, archive_path, package_name)
        else:
            create_zip(package_dir, archive_path, package_name)

    archive_sha256 = sha256_file(archive_path)
    checksum_path = output_dir / f"{archive_path.name}.sha256"
    checksum_path.write_text(f"{archive_sha256}  {archive_path.name}\n", encoding="utf-8")

    log(f"created {archive_path} ({archive_path.stat().st_size} bytes)")
    log(f"sha256 {archive_sha256}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
