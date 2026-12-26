"""Portable local PostgreSQL for development on machines without Docker/Postgres.

Downloads the official PostgreSQL binaries packaged by zonky (Maven Central),
verifies the SHA-1 published next to them, and runs a private server bound to
127.0.0.1. Binaries + data live in %LOCALAPPDATA%/twiggy-genie (outside the
OneDrive-synced repo, which can corrupt a live data directory).

Usage (from backend/):
    python -m scripts.dev_postgres start     # download/init if needed, start, create DBs
    python -m scripts.dev_postgres status
    python -m scripts.dev_postgres stop
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import os
import platform
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

PG_VERSION = "17.12.0"
PORT = int(os.environ.get("TWIGGY_PG_PORT", "5433"))
USER = "postgres"
PASSWORD = "postgres"
DATABASES = ("twiggy", "twiggy_test")

ROOT = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "twiggy-genie"
BIN_ROOT = ROOT / f"pg-{PG_VERSION}"
DATA_DIR = ROOT / "pgdata17"
LOG_FILE = ROOT / "postgres.log"

_ARTIFACTS = {
    ("Windows", "AMD64"): "embedded-postgres-binaries-windows-amd64",
    ("Linux", "x86_64"): "embedded-postgres-binaries-linux-amd64",
    ("Darwin", "arm64"): "embedded-postgres-binaries-darwin-arm64v8",
    ("Darwin", "x86_64"): "embedded-postgres-binaries-darwin-amd64",
}


def _exe(name: str) -> str:
    return str(BIN_ROOT / "bin" / (name + (".exe" if os.name == "nt" else "")))


def _download() -> None:
    if Path(_exe("pg_ctl")).exists():
        return
    key = (platform.system(), platform.machine())
    artifact = _ARTIFACTS.get(key)
    if artifact is None:
        sys.exit(f"No portable binaries for {key}; install PostgreSQL manually.")
    base = f"https://repo1.maven.org/maven2/io/zonky/test/postgres/{artifact}/{PG_VERSION}/{artifact}-{PG_VERSION}.jar"
    print(f"Downloading {base}")
    jar = urllib.request.urlopen(base, timeout=300).read()
    expected = urllib.request.urlopen(base + ".sha1", timeout=60).read().decode().split()[0].strip()
    actual = hashlib.sha1(jar).hexdigest()
    if actual != expected:
        sys.exit(f"Checksum mismatch: expected {expected}, got {actual}")
    print(f"SHA-1 verified ({actual})")
    with zipfile.ZipFile(io.BytesIO(jar)) as zf:
        txz_name = next(n for n in zf.namelist() if n.endswith(".txz"))
        txz = zf.read(txz_name)
    BIN_ROOT.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(txz), mode="r:xz") as tf:
        tf.extractall(BIN_ROOT, filter="data")
    if os.name != "nt":
        for p in (BIN_ROOT / "bin").iterdir():
            p.chmod(0o755)
    print(f"Extracted to {BIN_ROOT}")


def _initdb() -> None:
    if (DATA_DIR / "PG_VERSION").exists():
        return
    DATA_DIR.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", delete=False, suffix=".pw") as f:
        f.write(PASSWORD)
        pwfile = f.name
    try:
        subprocess.run(
            [_exe("initdb"), "-D", str(DATA_DIR), "-U", USER, "--pwfile", pwfile,
             "--auth=scram-sha-256", "-E", "UTF8", "--locale=C"],
            check=True,
        )
    finally:
        os.unlink(pwfile)


def _running() -> bool:
    r = subprocess.run([_exe("pg_ctl"), "status", "-D", str(DATA_DIR)], capture_output=True)
    return r.returncode == 0


async def _ensure_databases() -> None:
    # The portable bundle ships no psql, so use asyncpg (already a dependency).
    import asyncpg

    conn = await asyncpg.connect(
        host="127.0.0.1", port=PORT, user=USER, password=PASSWORD, database="postgres"
    )
    try:
        for db in DATABASES:
            if not await conn.fetchval("SELECT 1 FROM pg_database WHERE datname=$1", db):
                await conn.execute(f'CREATE DATABASE "{db}"')
                print(f"created database {db}")
    finally:
        await conn.close()


def start() -> None:
    _download()
    _initdb()
    if not _running():
        # Detach from our stdio: otherwise the server inherits the pipes and a
        # caller reading our output (CI, `| tail`) waits forever for EOF.
        flags = 0
        if os.name == "nt":
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        subprocess.run(
            [_exe("pg_ctl"), "start", "-D", str(DATA_DIR), "-l", str(LOG_FILE), "-w",
             "-o", f"-p {PORT} -c listen_addresses=127.0.0.1"],
            check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=flags,
        )
    asyncio.run(_ensure_databases())
    print(f"PostgreSQL {PG_VERSION} running on 127.0.0.1:{PORT}")
    print(f"DATABASE_URL=postgresql+asyncpg://{USER}:{PASSWORD}@127.0.0.1:{PORT}/twiggy")
    print(f"TEST_DATABASE_URL=postgresql+asyncpg://{USER}:{PASSWORD}@127.0.0.1:{PORT}/twiggy_test")


def stop() -> None:
    if Path(_exe("pg_ctl")).exists() and _running():
        subprocess.run([_exe("pg_ctl"), "stop", "-D", str(DATA_DIR), "-m", "fast", "-w"], check=True)
    print("stopped")


def status() -> None:
    print("running" if Path(_exe("pg_ctl")).exists() and _running() else "not running")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["start", "stop", "status"])
    {"start": start, "stop": stop, "status": status}[ap.parse_args().cmd]()
