#!/usr/bin/env python3
"""Verify the WireScope artifact and license boundary in a built wheel."""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import sys
import zipfile
from email.parser import BytesParser
from pathlib import Path, PurePosixPath


ARCHIVE_PATH = PurePosixPath("mc_remote/_wirescope_app/wirescope-app.zip")
MANIFEST_PATH = PurePosixPath(
    "mc_remote/_wirescope_app/wirescope-app.manifest.json"
)
EXPECTED_FILES = {
    ARCHIVE_PATH: (
        85269,
        "09a62fc044ccd933614dc6a2cdf5c53b368202d450abd3d66680468b06268a1c",
    ),
    MANIFEST_PATH: (
        2339,
        "105f61b4d2c8bcac382228541c7067bcd901969574e133212ad65cd4ef537091",
    ),
}
LICENSE_EXPRESSION = "MIT AND AGPL-3.0-only"
LICENSE_FILES = {
    "LICENSE",
    "LICENSES/AGPL-3.0-only.txt",
    "LICENSES/WireScope-NOTICE.txt",
}
SOURCE_URL = (
    "https://github.com/Naohiro2g/minecraft-remote-tooling/tree/"
    "1a6bc1a12baff31dd4ac944dad93c8018da763a8/packages/live"
)


class WheelCheckError(RuntimeError):
    pass


def _sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _record_digest(body: bytes) -> str:
    digest = hashlib.sha256(body).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _one_path(names: set[str], suffix: str) -> str:
    matches = sorted(name for name in names if name.endswith(suffix))
    if len(matches) != 1:
        raise WheelCheckError(f"expected exactly one {suffix}, got {matches!r}")
    return matches[0]


def check_wheel(path: Path) -> None:
    try:
        wheel = zipfile.ZipFile(path)
    except (FileNotFoundError, OSError, zipfile.BadZipFile) as exc:
        raise WheelCheckError(f"cannot open wheel: {path}") from exc

    with wheel:
        names = set(wheel.namelist())
        metadata_path = _one_path(names, ".dist-info/METADATA")
        record_path = _one_path(names, ".dist-info/RECORD")
        license_root = metadata_path.removesuffix("METADATA") + "licenses/"

        record_rows = {
            row[0]: row[1:]
            for row in csv.reader(
                io.StringIO(wheel.read(record_path).decode("utf-8"))
            )
        }
        for package_path, (expected_size, expected_sha256) in EXPECTED_FILES.items():
            name = package_path.as_posix()
            try:
                body = wheel.read(name)
            except KeyError as exc:
                raise WheelCheckError(f"wheel is missing {name}") from exc
            if len(body) != expected_size or _sha256(body) != expected_sha256:
                raise WheelCheckError(f"immutable artifact mismatch: {name}")
            expected_record = f"sha256={_record_digest(body)}"
            if record_rows.get(name) != [expected_record, str(expected_size)]:
                raise WheelCheckError(f"RECORD mismatch: {name}")

        metadata = BytesParser().parsebytes(wheel.read(metadata_path))
        if metadata.get("License-Expression") != LICENSE_EXPRESSION:
            raise WheelCheckError("distribution license expression mismatch")
        if set(metadata.get_all("License-File", ())) != LICENSE_FILES:
            raise WheelCheckError("distribution license inventory mismatch")
        source_urls = {
            value.removeprefix("WireScope Source, ")
            for value in metadata.get_all("Project-URL", ())
            if value.startswith("WireScope Source, ")
        }
        if source_urls != {SOURCE_URL}:
            raise WheelCheckError("WireScope corresponding source mismatch")

        archive_bytes = wheel.read(ARCHIVE_PATH.as_posix())
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            component_files = {
                "AGPL-3.0-only.txt": archive.read("LICENSE"),
                "WireScope-NOTICE.txt": archive.read("NOTICE"),
            }
        for filename, expected_body in component_files.items():
            wheel_path = license_root + "LICENSES/" + filename
            try:
                actual_body = wheel.read(wheel_path)
            except KeyError as exc:
                raise WheelCheckError(f"wheel is missing {wheel_path}") from exc
            if actual_body != expected_body:
                raise WheelCheckError(f"component license mismatch: {filename}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    args = parser.parse_args(argv)
    try:
        check_wheel(args.wheel)
    except WheelCheckError as exc:
        print(f"WireScope wheel check failed: {exc}", file=sys.stderr)
        return 1
    print(f"WireScope wheel check passed: {args.wheel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
