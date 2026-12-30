"""Download BTS On-Time Performance monthly zips into the bronze layer.

Usage:
    python script/download_data.py --start 2018-01 --end 2026-09
    python script/download_data.py --start 2020-03 --end 2020-03 --force
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import time
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import requests

log = logging.getLogger("bts_download")

BASE_URL = (
    "https://transtats.bts.gov/PREZIP/"
    "On_Time_Marketing_Carrier_On_Time_Performance_Beginning_January_2018_{year}_{month}.zip"
)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
BRONZE_DIR = PROJECT_ROOT / "data" / "bronze" / "bts"
MANIFEST_PATH = BRONZE_DIR / "_manifest.json"

CHUNK_SIZE = 1024 * 1024          # 1 MiB
TIMEOUT = (10, 60)                # (connect, read) seconds
MAX_RETRIES = 4                   # waits 2s, 4s, 8s, 16s
SLEEP_BETWEEN_MONTHS = 3          # seconds; be polite to BTS
ZIP_CONTENT_TYPES = ("zip", "octet-stream")


class RetryableError(Exception):
    """Timeouts, connection errors, 5xx. Worth trying again."""


class DownloadError(Exception):
    """Permanent failure (404, bad content, corrupt zip). Do not retry."""


@dataclass
class ManifestRecord:
    url: str
    path: str
    bytes: int
    etag: str | None
    last_modified: str | None
    sha256: str
    downloaded_at: str


@dataclass
class MonthResult:
    year: int
    month: int
    status: str                   # "downloaded" | "skipped" | "failed"
    record: ManifestRecord | None = None
    error: str | None = None


# --------------------------------------------------------------------------- #
# Manifest
# --------------------------------------------------------------------------- #
def month_key(year: int, month: int) -> str:
    return f"{year}-{month:02d}"


def load_manifest() -> dict[str, dict]:
    if MANIFEST_PATH.exists():
        return json.loads(MANIFEST_PATH.read_text())
    return {}


def save_manifest(manifest: dict[str, dict]) -> None:
    """Write atomically so a crash never leaves a half-written manifest."""
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = MANIFEST_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, indent=2, sort_keys=True))
    os.replace(tmp, MANIFEST_PATH)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def build_url(year: int, month: int) -> str:
    return BASE_URL.format(year=year, month=month)  # no zero padding in URL


def bronze_path(year: int, month: int) -> Path:
    # Zero-padded locally so files sort correctly (the URL stays unpadded).
    return BRONZE_DIR / f"bts_{year}_{month:02d}.zip"


def already_done(path: Path, record: dict | None) -> bool:
    return record is not None and path.exists() and path.stat().st_size == record["bytes"]


def validate_zip(path: Path) -> None:
    if not zipfile.is_zipfile(path):
        raise DownloadError("not a valid zip file")
    with zipfile.ZipFile(path) as zf:
        csvs = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if len(csvs) != 1:
            raise DownloadError(f"expected exactly 1 CSV in zip, found {len(csvs)}: {csvs}")
        bad = zf.testzip()  # CRC-checks every member
        if bad is not None:
            raise DownloadError(f"corrupt member in zip: {bad}")


def fetch_once(session: requests.Session, url: str, part: Path) -> tuple[int, str, requests.structures.CaseInsensitiveDict]:
    """Stream url -> part. Returns (bytes_written, sha256, headers)."""
    try:
        with session.get(url, stream=True, timeout=TIMEOUT) as resp:
            if resp.status_code >= 500:
                raise RetryableError(f"HTTP {resp.status_code}")
            if resp.status_code != 200:
                raise DownloadError(f"HTTP {resp.status_code}")

            ctype = resp.headers.get("Content-Type", "").lower()
            if not any(t in ctype for t in ZIP_CONTENT_TYPES):
                raise DownloadError(f"unexpected content-type {ctype!r} (HTML error page?)")

            expected = resp.headers.get("Content-Length")
            sha = hashlib.sha256()
            written = 0
            with part.open("wb") as f:
                for chunk in resp.iter_content(chunk_size=CHUNK_SIZE):
                    f.write(chunk)
                    sha.update(chunk)
                    written += len(chunk)

            if expected is not None and written != int(expected):
                # Truncated transfer: a network problem, so retry.
                raise RetryableError(f"short read: {written} of {expected} bytes")

            return written, sha.hexdigest(), resp.headers
    except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as e:
        raise RetryableError(f"{type(e).__name__}: {e}") from e


# --------------------------------------------------------------------------- #
# One month (future Dagster asset body)
# --------------------------------------------------------------------------- #
def download_month(
    year: int,
    month: int,
    *,
    force: bool = False,
    session: requests.Session | None = None,
    manifest: dict[str, dict] | None = None,
) -> MonthResult:
    url = build_url(year, month)
    dest = bronze_path(year, month)
    part = dest.with_name(dest.name + ".part")
    key = month_key(year, month)
    manifest = load_manifest() if manifest is None else manifest
    session = session or requests.Session()

    if not force and already_done(dest, manifest.get(key)):
        log.info("%s skip (already downloaded)", key)
        return MonthResult(year, month, "skipped", ManifestRecord(**manifest[key]))

    dest.parent.mkdir(parents=True, exist_ok=True)

    for attempt in range(MAX_RETRIES + 1):
        try:
            log.info("%s downloading (attempt %d) %s", key, attempt + 1, url)
            written, sha, headers = fetch_once(session, url, part)
            validate_zip(part)
            os.replace(part, dest)  # atomic: dest is either absent or complete

            record = ManifestRecord(
                url=url,
                path=str(dest.relative_to(PROJECT_ROOT)),
                bytes=written,
                etag=headers.get("ETag"),
                last_modified=headers.get("Last-Modified"),
                sha256=sha,
                downloaded_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            )
            manifest[key] = asdict(record)
            save_manifest(manifest)
            log.info("%s ok (%.1f MB)", key, written / 1e6)
            return MonthResult(year, month, "downloaded", record)

        except RetryableError as e:
            part.unlink(missing_ok=True)
            if attempt == MAX_RETRIES:
                log.error("%s failed after %d attempts: %s", key, attempt + 1, e)
                return MonthResult(year, month, "failed", error=str(e))
            wait = 2 ** (attempt + 1)  # 2, 4, 8, 16
            log.warning("%s retryable error: %s; sleeping %ds", key, e, wait)
            time.sleep(wait)

        except DownloadError as e:
            part.unlink(missing_ok=True)
            log.error("%s failed: %s", key, e)
            return MonthResult(year, month, "failed", error=str(e))

    raise AssertionError("unreachable")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def parse_month(s: str) -> tuple[int, int]:
    try:
        d = datetime.strptime(s, "%Y-%m")
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM, got {s!r}")
    return d.year, d.month


def month_range(start: tuple[int, int], end: tuple[int, int]):
    y, m = start
    while (y, m) <= end:
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start", type=parse_month, default=(2018, 1), help="YYYY-MM (default 2018-01)")
    p.add_argument("--end", type=parse_month, required=True, help="YYYY-MM inclusive")
    p.add_argument("--force", action="store_true", help="re-download even if already in manifest")
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.start > args.end:
        p.error("--start must be <= --end")

    manifest = load_manifest()
    results: list[MonthResult] = []
    with requests.Session() as session:
        session.headers["User-Agent"] = "flight-delay-forecast-downloader/1.0"
        for year, month in month_range(args.start, args.end):  # sequential on purpose
            r = download_month(year, month, force=args.force, session=session, manifest=manifest)
            results.append(r)
            if r.status == "downloaded":
                time.sleep(SLEEP_BETWEEN_MONTHS)

    counts = {s: sum(r.status == s for r in results) for s in ("downloaded", "skipped", "failed")}
    log.info("done: %s", counts)
    for r in results:
        if r.status == "failed":
            log.error("  %s: %s", month_key(r.year, r.month), r.error)
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
