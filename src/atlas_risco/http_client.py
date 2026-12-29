"""Resilient stdlib HTTP/TLS client with strict ANM Sectigo OV R36 CA support."""

from __future__ import annotations

import json
import ssl
import tempfile
import time
import urllib.error
import urllib.request
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any

from atlas_risco.constants import DEFAULT_BROWSER_UA


@lru_cache(maxsize=1)
def _combined_ca_bundle_path() -> str | None:
    """Return path to system CAs + bundled Sectigo OV R36 intermediate PEM."""
    try:
        sectigo_pem = (
            resources.files("atlas_risco")
            .joinpath("certs")
            .joinpath("sectigo_ov_r36.pem")
            .read_text(encoding="utf-8")
        )
    except Exception:
        return None

    sys_ca = Path("/etc/ssl/certs/ca-certificates.crt")
    base_pem = sys_ca.read_text(encoding="utf-8") if sys_ca.exists() else ""
    cache_dir = Path(tempfile.gettempdir()) / "atlas_risco_ca"
    cache_dir.mkdir(parents=True, exist_ok=True)
    bundle = cache_dir / "ca_bundle_with_sectigo.pem"
    bundle.write_text(base_pem + "\n" + sectigo_pem, encoding="utf-8")
    return str(bundle)


def create_strict_ssl_context(include_anm_sectigo: bool = False) -> ssl.SSLContext:
    """Create a strict CERT_REQUIRED SSL context (optionally adding Sectigo OV R36)."""
    if include_anm_sectigo:
        cafile = _combined_ca_bundle_path()
        if cafile:
            return ssl.create_default_context(cafile=cafile)
    return ssl.create_default_context()


def fetch_bytes(
    url: str,
    *,
    timeout: float = 25.0,
    retries: int = 5,
    headers: dict[str, str] | None = None,
    include_anm_sectigo: bool = False,
) -> bytes:
    """Fetch raw bytes with exponential backoff and browser User-Agent."""
    req_headers = {
        "User-Agent": DEFAULT_BROWSER_UA,
        "Accept": "*/*",
        "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    }
    if headers:
        req_headers.update(headers)

    ctx = create_strict_ssl_context(include_anm_sectigo="anm.gov.br" in url or include_anm_sectigo)
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=req_headers)
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                return resp.read()
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            if isinstance(exc, urllib.error.HTTPError) and exc.code in {400, 403, 404}:
                # Do not waste retries on deterministic client/WAF denials
                if attempt >= 1:
                    break
            time.sleep(1.2 * (2**attempt))
    raise RuntimeError(f"Failed to fetch {url}: {last_err}") from last_err


def fetch_json(
    url: str,
    *,
    timeout: float = 25.0,
    retries: int = 5,
    include_anm_sectigo: bool = False,
) -> Any:
    raw = fetch_bytes(
        url,
        timeout=timeout,
        retries=retries,
        headers={"Accept": "application/json, text/plain, */*"},
        include_anm_sectigo=include_anm_sectigo,
    )
    return json.loads(raw.decode("utf-8", errors="replace"))


def download_file(
    url: str,
    dest: Path,
    *,
    timeout: float = 120.0,
    retries: int = 5,
    overwrite: bool = False,
) -> Path:
    """Download file to local path if missing or overwrite=True."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0 and not overwrite:
        return dest

    ctx = create_strict_ssl_context(include_anm_sectigo="anm.gov.br" in url)
    last_err: Exception | None = None
    for attempt in range(retries):
        tmp_path = dest.with_suffix(dest.suffix + ".part")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_BROWSER_UA})
            with (
                urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp,
                tmp_path.open("wb") as out,
            ):
                while chunk := resp.read(1024 * 256):
                    out.write(chunk)
            tmp_path.replace(dest)
            return dest
        except Exception as exc:
            last_err = exc
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            time.sleep(1.0 * (2**attempt))
    raise RuntimeError(f"Failed to download {url}: {last_err}") from last_err
