#!/usr/bin/env python3
"""Smoke test a go-archive package by extracting it into a temporary directory.

The test only runs when the host matches the package platform. It verifies the
toolchain without relying on any preinstalled Go or on the network.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import struct
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
VERSION_RE = re.compile(r"^\d+\.\d+(?:\.\d+)?$")
MACHO_CPU_TYPES = {
    "x86_64": 0x01000007,
    "arm64": 0x0100000C,
}


def log(message: str) -> None:
    print(f"==> {message}", flush=True)


def fail(message: str) -> SystemExit:
    return SystemExit(f"error: {message}")


def load_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def normalize_version(version: str) -> str:
    if version.startswith("go"):
        version = version[2:]
    if not VERSION_RE.fullmatch(version):
        raise fail(f"invalid Go version: {version!r}")
    return version


def host_platform_id() -> str:
    system = platform.system().lower()
    os_name = {"darwin": "macos", "linux": "linux", "windows": "windows"}.get(system)
    if not os_name:
        raise fail(f"unsupported host operating system: {system}")

    machine = platform.machine().lower()
    arch = {
        "x86_64": "x86_64",
        "amd64": "x86_64",
        "arm64": "arm64",
        "aarch64": "arm64",
    }.get(machine)
    if not arch:
        raise fail(f"unsupported host architecture: {machine}")
    return f"{os_name}-{arch}"


def macho_cpu_types(binary_path: Path) -> set[int]:
    with binary_path.open("rb") as handle:
        magic = handle.read(4)
        if magic in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf"):
            handle.seek(4)
            endian = "<" if magic == b"\xcf\xfa\xed\xfe" else ">"
            return {struct.unpack(endian + "I", handle.read(4))[0]}
        if magic == b"\xca\xfe\xba\xbe":
            handle.seek(4)
            nfat = struct.unpack(">I", handle.read(4))[0]
            if not 0 < nfat <= 32:
                raise fail(f"unsupported Mach-O fat header in {binary_path.name}")
            cpus = set()
            for _ in range(nfat):
                entry = handle.read(20)
                if len(entry) != 20:
                    raise fail(f"truncated Mach-O fat header in {binary_path.name}")
                cpus.add(struct.unpack(">I", entry[:4])[0])
            return cpus
    raise fail(f"not a Mach-O binary: {binary_path.name}")


def check_macho_architecture(binary_path: Path, expected_arch: str) -> None:
    expected_cpu = MACHO_CPU_TYPES.get(expected_arch)
    if expected_cpu is None:
        raise fail(f"unsupported expected Mach-O architecture: {expected_arch}")
    cpus = macho_cpu_types(binary_path)
    if expected_cpu not in cpus:
        raise fail(
            f"{binary_path.name} has Mach-O CPU types {sorted(cpus)}, "
            f"expected {expected_arch} ({expected_cpu:#x})"
        )
    log(f"{binary_path.name} is a Mach-O {expected_arch} binary")


def check_sidecar_checksum(archive_path: Path) -> None:
    checksum_path = archive_path.with_name(archive_path.name + ".sha256")
    if not checksum_path.exists():
        log(f"no checksum sidecar found for {archive_path.name}; skipping sidecar verification")
        return
    text = checksum_path.read_text(encoding="utf-8").strip()
    parts = text.split()
    if len(parts) != 2 or not re.fullmatch(r"[0-9a-f]{64}", parts[0]):
        raise fail(f"malformed checksum file: {checksum_path}")
    digest, filename = parts
    if filename != archive_path.name:
        raise fail(f"checksum file names {filename}, expected {archive_path.name}")
    actual = hashlib.sha256()
    with archive_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            actual.update(chunk)
    if actual.hexdigest() != digest:
        raise fail(f"archive sha256 mismatch: {archive_path}")
    log(f"verified {checksum_path.name}")


def validate_archive_members(names: list[str], expected_top: str) -> None:
    if not names:
        raise fail("archive is empty")
    for name in names:
        path = PurePosixPath(name)
        parts = tuple(part for part in path.parts if part not in ("", "."))
        if path.is_absolute() or not parts or parts[0] != expected_top or ".." in parts:
            raise fail(f"unexpected archive path: {name}")


def extract_archive(archive_path: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    if archive_path.name.endswith(".tar.gz"):
        with tarfile.open(archive_path, "r:gz") as tar:
            names = [member.name for member in tar.getmembers()]
            validate_archive_members(names, archive_path.name.split(".tar.gz")[0])
            if hasattr(tarfile, "data_filter"):
                tar.extractall(destination, filter="data")
            else:  # pragma: no cover - fallback for Python < 3.12
                tar.extractall(destination)
    elif archive_path.name.endswith(".zip"):
        with zipfile.ZipFile(archive_path) as zf:
            names = zf.namelist()
            validate_archive_members(names, archive_path.name[:-4])
            zf.extractall(destination)
    else:
        raise fail(f"unsupported archive format: {archive_path.name}")


def run_checked(
    args: list[str],
    *,
    env: dict[str, str],
    cwd: Path,
    timeout: int = 600,
) -> str:
    log("run " + " ".join(args))
    try:
        result = subprocess.run(
            args,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise fail(f"command timed out after {timeout}s: {args}") from exc
    if result.stdout.strip():
        print(result.stdout.strip())
    if result.returncode != 0:
        if result.stderr.strip():
            print(result.stderr.strip(), file=sys.stderr)
        raise fail(f"command failed with exit code {result.returncode}: {args}")
    return result.stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, help="path to the generated archive")
    parser.add_argument("--platform-id", required=True, help="go-archive platform id, e.g. linux-x86_64")
    parser.add_argument("--version", required=True, help="Go version without the go prefix, e.g. 1.27.5")
    parser.add_argument(
        "--platforms-file",
        default=str(ROOT / "scripts" / "platforms.json"),
        help="path to platforms.json",
    )
    args = parser.parse_args()

    version = normalize_version(args.version)
    platforms = load_json(Path(args.platforms_file))["platforms"]
    platform = next(
        (
            item
            for item in platforms
            if f"{item['os']}-{item['arch']}" == args.platform_id
        ),
        None,
    )
    if platform is None:
        raise fail(f"unknown platform: {args.platform_id}")

    host_id = host_platform_id()
    if host_id == args.platform_id:
        native = True
    elif platform.get("smoke") == "structural" and host_id.split("-", 1)[0] == platform["os"]:
        native = False
        log(
            f"structural smoke for {args.platform_id} on {host_id}: "
            "native execution is skipped"
        )
    else:
        raise fail(
            f"package platform {args.platform_id} does not match host {host_id}; "
            "run smoke tests on a native runner"
        )

    archive_path = Path(args.archive)
    if not archive_path.is_file():
        raise fail(f"archive not found: {archive_path}")
    check_sidecar_checksum(archive_path)

    expected_top = f"go-{version}-{args.platform_id}"
    if archive_path.name not in (
        f"{expected_top}.tar.gz",
        f"{expected_top}.zip",
    ):
        raise fail(f"unexpected archive name: {archive_path.name}")

    with tempfile.TemporaryDirectory(prefix="go-archive-smoke-") as temporary:
        root = Path(temporary)
        extract_dir = root / "extract"
        log(f"extract {archive_path.name}")
        extract_archive(archive_path, extract_dir)

        entries = sorted(entry.name for entry in extract_dir.iterdir())
        if entries != [expected_top]:
            raise fail(f"unexpected archive layout: {entries}")

        package_dir = extract_dir / expected_top
        is_windows = platform["os"] == "windows"
        go_name = "go.exe" if is_windows else "go"
        gofmt_name = "gofmt.exe" if is_windows else "gofmt"
        go_bin = package_dir / "bin" / go_name
        gofmt_bin = package_dir / "bin" / gofmt_name

        for required in (
            go_bin,
            gofmt_bin,
            package_dir / "VERSION",
            package_dir / "VERSION.txt",
            package_dir / "README.txt",
            package_dir / "LICENSE",
            package_dir / "PATENTS",
            package_dir / "src" / "runtime",
        ):
            if not required.exists():
                raise fail(f"missing package file: {required.relative_to(package_dir)}")

        version_file = (package_dir / "VERSION").read_text(encoding="utf-8").strip()
        if version_file.splitlines()[0] != f"go{version}":
            raise fail(f"unexpected VERSION content: {version_file!r}")

        if not native:
            if platform["os"] != "macos":
                raise fail("structural smoke is only implemented for macOS packages")
            if not os.access(go_bin, os.X_OK) or not os.access(gofmt_bin, os.X_OK):
                raise fail("go/gofmt are not executable after extraction")
            check_macho_architecture(go_bin, platform["arch"])
            check_macho_architecture(gofmt_bin, platform["arch"])
            log("structural smoke test passed")
            return 0

        home = root / "home"
        gocache = root / "gocache"
        gopath = root / "gopath"
        gotmp = root / "gotmp"
        for directory in (home, gocache, gopath, gotmp):
            directory.mkdir(parents=True, exist_ok=True)

        env = os.environ.copy()
        for key in (
            "GOROOT",
            "GOROOT_FINAL",
            "GOTOOLCHAIN",
            "GOPROXY",
            "GOSUMDB",
            "GOFLAGS",
            "GO111MODULE",
            "GOOS",
            "GOARCH",
            "GOWORK",
            "GOENV",
            "GOBIN",
        ):
            env.pop(key, None)
        env.update(
            {
                "PATH": os.pathsep.join(
                    [str(package_dir / "bin"), env.get("PATH", "")]
                ),
                "HOME": str(home),
                "USERPROFILE": str(home),
                "GOCACHE": str(gocache),
                "GOPATH": str(gopath),
                "GOMODCACHE": str(gopath / "pkg" / "mod"),
                "GOENV": str(home / "env"),
                "GOTOOLCHAIN": "local",
                "GOPROXY": "off",
                "GOSUMDB": "off",
                "GO111MODULE": "on",
                "GOTMPDIR": str(gotmp),
                "TMPDIR": str(gotmp),
                "TEMP": str(gotmp),
                "TMP": str(gotmp),
            }
        )

        output = run_checked([str(go_bin), "version"], env=env, cwd=root)
        expected_version = f"go version go{version} {platform['goos']}/{platform['goarch']}"
        if output != expected_version:
            raise fail(f"unexpected go version output: {output!r} (expected {expected_version!r})")

        go_env = json.loads(
            run_checked(
                [str(go_bin), "env", "-json", "GOROOT", "GOOS", "GOARCH"],
                env=env,
                cwd=root,
            )
        )
        if Path(go_env["GOROOT"]).resolve() != package_dir.resolve():
            raise fail(
                f"unexpected GOROOT: {go_env['GOROOT']} (expected {package_dir})"
            )
        if go_env["GOOS"] != platform["goos"] or go_env["GOARCH"] != platform["goarch"]:
            raise fail(
                f"unexpected go env target: {go_env['GOOS']}/{go_env['GOARCH']}"
            )

        module_dir = root / "module"
        module_dir.mkdir()
        go_directive = ".".join(version.split(".")[:2])
        (module_dir / "go.mod").write_bytes(
            f"module example.com/goarchive/smoke\n\ngo {go_directive}\n".encode("utf-8")
        )
        (module_dir / "main.go").write_bytes(
            (
                "package main\n\n"
                'import (\n\t"fmt"\n\t"runtime"\n)\n\n'
                'func main() { fmt.Println(runtime.Version()) }\n'
            ).encode("utf-8")
        )

        hello = module_dir / ("hello.exe" if is_windows else "hello")
        run_checked(
            [str(go_bin), "build", "-trimpath", "-o", str(hello), "."],
            env=env,
            cwd=module_dir,
        )
        hello_output = run_checked([str(hello)], env=env, cwd=module_dir)
        if hello_output != f"go{version}":
            raise fail(
                f"unexpected smoke program output: {hello_output!r} (expected go{version!r})"
            )

        unformatted = run_checked(
            [str(gofmt_bin), "-l", "main.go"], env=env, cwd=module_dir
        )
        if unformatted:
            raise fail(f"gofmt reported unformatted files: {unformatted}")

        log("smoke test passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
