#!/usr/bin/env python3
"""Publish the static Trailbox archive received by the restricted SSH command."""

import fcntl
import gzip
import io
import os
import re
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

MAX_ARCHIVE_BYTES = 16 * 1024 * 1024
MAX_RELEASE_BYTES = 64 * 1024 * 1024
MAX_ENTRIES = 2_000
RELEASE_ID = re.compile(r"[0-9a-f]{40}-[0-9]+-[0-9]+")


def extract_site(destination: Path) -> None:
    payload = sys.stdin.buffer.read(MAX_ARCHIVE_BYTES + 1)
    if len(payload) > MAX_ARCHIVE_BYTES:
        raise ValueError("Compressed archive exceeds the staging limit")

    with gzip.GzipFile(fileobj=io.BytesIO(payload)) as compressed:
        contents = compressed.read(MAX_RELEASE_BYTES + 1)
    if len(contents) > MAX_RELEASE_BYTES:
        raise ValueError("Expanded archive exceeds the staging limit")

    with tarfile.open(fileobj=io.BytesIO(contents), mode="r:") as archive:
        total_size = 0
        for count, member in enumerate(archive, start=1):
            if count > MAX_ENTRIES:
                raise ValueError("Archive contains too many entries")
            path = PurePosixPath(member.name)
            if path.is_absolute() or any(part.startswith(".") for part in path.parts):
                raise ValueError("Archive contains a path outside the allowed format")

            target = destination.joinpath(*path.parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or member.sparse is not None or not path.parts:
                raise ValueError("Archive may contain only static files and directories")
            total_size += member.size
            if member.size < 0 or total_size > MAX_RELEASE_BYTES:
                raise ValueError("Release exceeds the staging limit")

            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output)


def publish(root: Path) -> None:
    releases = root / "releases"
    current = root / "current"
    with (root / ".deploy.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if current.exists() and not current.is_symlink():
            raise ValueError("The webroot must use the current symlink")

        directory = Path(tempfile.mkdtemp(prefix="release-", dir=releases))
        next_link = root / f".{directory.name}.next"
        published = False
        try:
            extract_site(directory)
            marker = directory / "trailbox-release.txt"
            index = directory / "index.html"
            if not index.is_file() or not index.stat().st_size or not marker.is_file() or marker.stat().st_size > 128:
                raise ValueError("Index or release marker is missing or invalid")
            release_id = marker.read_text(encoding="ascii").rstrip("\n")
            if not RELEASE_ID.fullmatch(release_id):
                raise ValueError("Invalid release ID")

            directory.chmod(0o755)
            next_link.symlink_to(directory.relative_to(root))
            os.replace(next_link, current)
            published = True
        finally:
            if not published:
                next_link.unlink(missing_ok=True)
                shutil.rmtree(directory)

    print(f"Trailbox staging: {release_id} ({directory.name})", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_absolute():
        sys.exit("Usage: deploy-staging-server.py /absolute/staging/root")
    os.umask(0o022)
    try:
        publish(Path(sys.argv[1]))
    except (OSError, ValueError, EOFError, tarfile.TarError) as error:
        sys.exit(f"Staging deployment failed: {error}")
