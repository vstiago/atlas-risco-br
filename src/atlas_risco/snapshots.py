"""Per-UF snapshot packaging, SHA-256 verification, and GitHub Releases downloader."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from ecobr_core.snapshots import compute_file_sha256 as sha256_file
from ecobr_core.snapshots import extract_zip_safe, safe_child_path

from atlas_risco.constants import ALL_UFS, DEFAULT_GITHUB_REPO
from atlas_risco.http_client import download_file, fetch_json

_MAX_PACK_FILES = 256
_MAX_CORE_FILES = 64
_MAX_EXTRACT_BYTES = 2 * 1024 * 1024 * 1024
_MAX_COMPRESSION_RATIO = 100.0
_ALLOWED_PACK_FILENAMES: frozenset[str] = frozenset({"manifest.json"})
_ALLOWED_PACK_SUFFIXES: tuple[str, ...] = (".parquet",)
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_READ_CHUNK_BYTES = 1024 * 1024


def _sha256_matches(actual_sha: str, raw_expected: object) -> bool:
    if not isinstance(raw_expected, str):
        return False
    expected = raw_expected.strip().lower()
    if not expected.isascii() or not _SHA256_HEX_RE.fullmatch(expected):
        return False
    actual = actual_sha.strip().lower()
    if not actual.isascii() or not _SHA256_HEX_RE.fullmatch(actual):
        return False
    return hmac.compare_digest(actual.encode("utf-8"), expected.encode("utf-8"))


def _read_regular_file_nofollow(path: Path) -> bytes:
    if path.is_symlink():
        raise ValueError(f"Symlink recusado por segurança: '{path}'.")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(str(path), flags)
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise ValueError(f"Acesso seguro recusado para '{path}': {exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"Arquivo '{path}' não é um arquivo regular.")
        chunks: list[bytes] = []
        while True:
            chunk = os.read(fd, _READ_CHUNK_BYTES)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _hash_and_stat_nofollow(path: Path) -> tuple[str, int]:
    """Compute SHA-256 and exact byte size from a single O_NOFOLLOW regular-file descriptor."""
    if path.is_symlink():
        raise ValueError(f"Symlink recusado por segurança: '{path}'.")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(str(path), flags)
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise ValueError(f"Acesso seguro recusado para '{path}': {exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"Arquivo '{path}' não é um arquivo regular.")
        digest = hashlib.sha256()
        size_bytes = 0
        while True:
            chunk = os.read(fd, _READ_CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
            size_bytes += len(chunk)
        return digest.hexdigest().lower(), size_bytes
    finally:
        os.close(fd)


def _validate_zip_entry_casing(zip_path: Path) -> None:
    """Reject case-colliding or non-canonical-case manifest/parquet entries before extraction."""
    seen_lower: dict[str, str] = {}
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            normalized = info.filename.replace("\\", "/")
            base = normalized.rsplit("/", 1)[-1]
            if not base:
                continue
            lower_base = base.lower()
            if lower_base in seen_lower and seen_lower[lower_base] != base:
                raise ValueError(
                    f"Colisão de nomes (case-insensitive) no zip '{zip_path}': "
                    f"{seen_lower[lower_base]!r} vs {base!r}."
                )
            seen_lower[lower_base] = base
            if lower_base == "manifest.json" and base != "manifest.json":
                raise ValueError(
                    f"Nome de manifesto fora do padrão minúsculo no zip '{zip_path}': {base!r}."
                )
            if lower_base.endswith(".parquet") and not base.endswith(".parquet"):
                raise ValueError(
                    f"Extensão Parquet fora do padrão minúsculo no zip '{zip_path}': {base!r}."
                )


def verify_uf_pack(uf_dir: Path) -> dict[str, Any]:
    """Verify manifest.json and SHA-256 checksums for an installed UF pack directory."""
    manifest_path = uf_dir / "manifest.json"
    if manifest_path.is_symlink():
        return {
            "uf": uf_dir.name,
            "path": str(uf_dir),
            "valid": False,
            "error": "manifest.json não pode ser symlink",
            "files": [],
        }
    try:
        manifest_bytes = _read_regular_file_nofollow(manifest_path)
    except FileNotFoundError:
        return {
            "uf": uf_dir.name,
            "path": str(uf_dir),
            "valid": False,
            "error": "manifest.json ausente",
            "files": [],
        }
    except ValueError as exc:
        return {
            "uf": uf_dir.name,
            "path": str(uf_dir),
            "valid": False,
            "error": str(exc),
            "files": [],
        }

    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {
            "uf": uf_dir.name,
            "path": str(uf_dir),
            "valid": False,
            "error": f"manifest.json inválido: {exc}",
            "files": [],
        }
    if not isinstance(manifest, dict):
        return {
            "uf": uf_dir.name,
            "path": str(uf_dir),
            "valid": False,
            "error": "manifest.json deve conter objeto JSON raiz",
            "files": [],
        }

    raw_files = manifest.get("files")
    if raw_files is None:
        files_meta: dict[str, Any] = {}
    elif isinstance(raw_files, dict):
        files_meta = raw_files
    else:
        return {
            "uf": str(manifest.get("uf") or uf_dir.name).upper(),
            "path": str(uf_dir),
            "valid": False,
            "error": "campo 'files' do manifest.json inválido",
            "files": [],
        }

    file_results: list[dict[str, Any]] = []
    all_ok = True

    for fname, meta in files_meta.items():
        if not isinstance(fname, str):
            all_ok = False
            file_results.append({"filename": str(fname), "ok": False, "reason": "unsafe_path"})
            continue
        if not isinstance(meta, dict):
            all_ok = False
            file_results.append({"filename": fname, "ok": False, "reason": "invalid_meta"})
            continue
        if "/" not in fname and "\\" not in fname and (uf_dir / fname).is_symlink():
            all_ok = False
            file_results.append({"filename": fname, "ok": False, "reason": "symlink_not_allowed"})
            continue
        try:
            fpath = safe_child_path(uf_dir, fname)
        except ValueError:
            all_ok = False
            file_results.append({"filename": fname, "ok": False, "reason": "unsafe_path"})
            continue
        if fpath.is_symlink():
            all_ok = False
            file_results.append({"filename": fname, "ok": False, "reason": "symlink_not_allowed"})
            continue
        try:
            actual_sha, size_bytes = _hash_and_stat_nofollow(fpath)
        except FileNotFoundError:
            all_ok = False
            file_results.append({"filename": fname, "ok": False, "reason": "missing"})
            continue
        except ValueError:
            all_ok = False
            file_results.append({"filename": fname, "ok": False, "reason": "unsafe_file"})
            continue
        ok = _sha256_matches(actual_sha, meta.get("sha256"))
        if not ok:
            all_ok = False
        file_results.append(
            {
                "filename": fname,
                "ok": ok,
                "size_bytes": size_bytes,
                "row_count": meta.get("row_count"),
                "reason": None if ok else "sha256_mismatch",
            }
        )

    return {
        "uf": str(manifest.get("uf") or uf_dir.name).upper(),
        "path": str(uf_dir),
        "snapshot_tag": manifest.get("snapshot_tag"),
        "built_at_utc": manifest.get("built_at_utc"),
        "municipality_count": manifest.get("municipality_count"),
        "total_size_mb": manifest.get("total_size_mb"),
        "valid": all_ok and len(file_results) > 0,
        "files": file_results,
    }


def list_installed_uf_packs(state_roots: list[Path]) -> list[dict[str, Any]]:
    """List installed UF packs across candidate state roots without duplicates."""
    seen: set[str] = set()
    packs: list[dict[str, Any]] = []
    for root in state_roots:
        if not root.exists() or not root.is_dir():
            continue
        for child in sorted(root.iterdir()):
            if not child.is_dir():
                continue
            uf = child.name.upper()
            if uf not in ALL_UFS or uf in seen:
                continue
            manifest_path = child / "manifest.json"
            if not manifest_path.exists():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            seen.add(uf)
            packs.append(
                {
                    "uf": uf,
                    "path": str(child),
                    "snapshot_tag": manifest.get("snapshot_tag"),
                    "municipality_count": manifest.get("municipality_count"),
                    "total_size_mb": manifest.get("total_size_mb"),
                    "hazard_rows": (
                        (manifest.get("files") or {}).get(f"hazard_polygons_{uf}.parquet") or {}
                    ).get("row_count", 0),
                }
            )
    return packs


def package_uf_zip(uf_dir: Path, zip_path: Path) -> dict[str, Any]:
    """Package `<uf_dir>/*.parquet` + `manifest.json` into a clean deterministic zip archive."""
    manifest_path = uf_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"manifest.json não encontrado em {uf_dir}")
    ver = verify_uf_pack(uf_dir)
    if not ver["valid"]:
        raise ValueError(f"Pacote {uf_dir} inválido antes do empacotamento: {ver}")

    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as zf:
        for p in sorted(uf_dir.iterdir()):
            if p.is_file() and (p.suffix == ".parquet" or p.name == "manifest.json"):
                zf.write(p, arcname=p.name)

    return {
        "zip_path": str(zip_path),
        "size_bytes": zip_path.stat().st_size,
        "size_mb": round(zip_path.stat().st_size / 1_048_576, 3),
        "sha256": sha256_file(zip_path),
    }


def install_uf_zip(zip_path: Path, states_dir: Path) -> dict[str, Any]:
    """Extract, verify SHA-256 hashes safely (no zip-slip), and atomically install uf-<UF>.zip."""
    if not zip_path.exists():
        raise FileNotFoundError(f"Arquivo zip não encontrado: {zip_path}")

    states_dir.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix="atlas_risco_install_"))
    try:
        _validate_zip_entry_casing(zip_path)
        extract_zip_safe(
            zip_path,
            stage_dir,
            max_files=_MAX_PACK_FILES,
            max_total_bytes=_MAX_EXTRACT_BYTES,
            max_ratio=_MAX_COMPRESSION_RATIO,
            allowed_filenames=_ALLOWED_PACK_FILENAMES,
            allowed_suffixes=_ALLOWED_PACK_SUFFIXES,
            flatten=True,
        )

        ver = verify_uf_pack(stage_dir)
        if not ver["valid"]:
            raise ValueError(f"Falha na verificação SHA-256 do pacote {zip_path}: {ver}")

        uf = str(ver["uf"]).upper()
        if uf not in ALL_UFS:
            raise ValueError(f"UF inválida no manifesto do zip: {uf}")

        dest_dir = states_dir / uf
        if dest_dir.exists():
            shutil.rmtree(dest_dir)
        shutil.move(str(stage_dir), str(dest_dir))
        return verify_uf_pack(dest_dir)
    finally:
        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)


def _find_release(repo: str, tag: str) -> dict[str, Any]:
    if tag == "latest":
        releases = fetch_json(
            f"https://api.github.com/repos/{repo}/releases?per_page=20", timeout=20.0, retries=2
        )
        for rel in releases or []:
            t = str(rel.get("tag_name") or "")
            if t.startswith("data-v") and not rel.get("draft"):
                return dict(rel)
        raise RuntimeError(
            f"Nenhum release de dados ('data-v*') publicado em https://github.com/{repo}/releases ainda. "
            "Execute localmente `risco dados compilar-uf --uf <UF>` ou dispare o workflow GitHub Actions 'etl-snapshot.yml'."
        )
    rel = fetch_json(f"https://api.github.com/repos/{repo}/releases/tags/{tag}", timeout=20.0, retries=2)
    return dict(rel)


def download_uf_pack(
    uf: str,
    states_dir: Path,
    *,
    repo: str = DEFAULT_GITHUB_REPO,
    tag: str = "latest",
) -> dict[str, Any]:
    """Download uf-<UF>.zip from GitHub Releases and verify SHA-256 checksums."""
    uf_norm = uf.strip().upper()
    if uf_norm not in ALL_UFS:
        raise ValueError(f"UF inválida '{uf}'. Valores válidos: {', '.join(ALL_UFS)}")

    release = _find_release(repo, tag)
    asset_name = f"uf-{uf_norm}.zip"
    asset_url = None
    for asset in release.get("assets") or []:
        if str(asset.get("name")) == asset_name:
            asset_url = str(asset.get("browser_download_url"))
            break
    if not asset_url:
        raise RuntimeError(
            f"Asset '{asset_name}' não encontrado no release {release.get('tag_name')} de {repo}. "
            f"Compile localmente com: risco dados compilar-uf --uf {uf_norm}"
        )

    tmp_dir = Path(tempfile.mkdtemp(prefix="atlas_risco_dl_"))
    try:
        zip_dest = tmp_dir / asset_name
        download_file(asset_url, zip_dest, timeout=180.0, retries=3, overwrite=True)
        return install_uf_zip(zip_dest, states_dir)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def install_national_core_zip(zip_path: Path, data_dir: Path) -> dict[str, Any]:
    """Extract, verify SHA-256 of extracted files against manifest.json, and install national-core.zip."""
    if not zip_path.exists():
        raise FileNotFoundError(f"Arquivo zip não encontrado: {zip_path}")

    stage_dir = Path(tempfile.mkdtemp(prefix="atlas_risco_core_"))
    try:
        _validate_zip_entry_casing(zip_path)
        extracted_paths = extract_zip_safe(
            zip_path,
            stage_dir,
            max_files=_MAX_CORE_FILES,
            max_total_bytes=_MAX_EXTRACT_BYTES,
            max_ratio=_MAX_COMPRESSION_RATIO,
            allowed_filenames=_ALLOWED_PACK_FILENAMES,
            allowed_suffixes=_ALLOWED_PACK_SUFFIXES,
            flatten=True,
        )
        extracted_names = [path.name for path in extracted_paths]

        for req_name in ("municipalities_br.parquet", "s2id_history_br.parquet"):
            req_path = safe_child_path(stage_dir, req_name)
            if req_path.is_symlink() or not req_path.is_file():
                raise ValueError(f"Arquivo obrigatório '{req_name}' ausente em {zip_path}")

        manifest_path = safe_child_path(stage_dir, "manifest.json")
        if manifest_path.is_symlink():
            raise ValueError(f"manifest.json não pode ser symlink em {zip_path}")
        try:
            manifest_bytes = _read_regular_file_nofollow(manifest_path)
        except FileNotFoundError as exc:
            raise ValueError(f"manifest.json obrigatório ausente em {zip_path}") from exc
        try:
            manifest = json.loads(manifest_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"manifest.json inválido em {zip_path}: {exc}") from exc
        if not isinstance(manifest, dict):
            raise ValueError(f"manifest.json deve conter objeto JSON raiz em {zip_path}")
        files_meta = manifest.get("files")
        if not isinstance(files_meta, dict):
            raise ValueError(
                f"Campo 'files' obrigatório ausente/inválido em manifest.json de {zip_path}"
            )

        snapshot_tag = str(manifest.get("snapshot_tag") or "unknown")
        for fname in sorted(set(extracted_names)):
            if fname == "manifest.json":
                continue
            fpath = safe_child_path(stage_dir, fname)
            meta = files_meta.get(fname)
            if not isinstance(meta, dict) or not meta.get("sha256"):
                raise ValueError(
                    f"Metadados SHA-256 obrigatórios ausentes para '{fname}' em manifest.json de {zip_path}"
                )
            actual_sha, _ = _hash_and_stat_nofollow(fpath)
            if not _sha256_matches(actual_sha, meta.get("sha256")):
                raise ValueError(f"Falha na verificação SHA-256 para '{fname}' em {zip_path}.")

        data_dir.mkdir(parents=True, exist_ok=True)
        for fname in sorted(set(extracted_names)):
            src_fp = safe_child_path(stage_dir, fname)
            dst_fp = safe_child_path(data_dir, fname)
            if (data_dir / fname).is_symlink():
                raise ValueError(f"Destino não pode ser symlink: '{data_dir / fname}'.")
            src_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            src_fd = os.open(str(src_fp), src_flags)
            fd, tmp_name = tempfile.mkstemp(prefix=f".{fname}.", suffix=".tmp", dir=data_dir)
            tmp_dst = Path(tmp_name)
            closed_dst = False
            try:
                while True:
                    chunk = os.read(src_fd, _READ_CHUNK_BYTES)
                    if not chunk:
                        break
                    view = memoryview(chunk)
                    written = 0
                    while written < len(view):
                        written += os.write(fd, view[written:])
                os.close(fd)
                closed_dst = True
                os.replace(tmp_dst, dst_fp)
            except Exception:
                if not closed_dst:
                    os.close(fd)
                tmp_dst.unlink(missing_ok=True)
                raise
            finally:
                os.close(src_fd)

        return {
            "data_dir": str(data_dir),
            "snapshot_tag": snapshot_tag,
            "installed_files": sorted(set(extracted_names)),
            "valid": True,
        }
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def download_national_core(
    data_dir: Path,
    *,
    repo: str = DEFAULT_GITHUB_REPO,
    tag: str = "latest",
) -> dict[str, Any]:
    """Download national-core.zip from GitHub Releases and verify SHA-256 checksums."""
    release = _find_release(repo, tag)
    asset_name = "national-core.zip"
    asset_url = None
    for asset in release.get("assets") or []:
        if str(asset.get("name")) == asset_name:
            asset_url = str(asset.get("browser_download_url"))
            break
    if not asset_url:
        raise RuntimeError(
            f"Asset '{asset_name}' não encontrado no release {release.get('tag_name')} de {repo}."
        )

    tmp_dir = Path(tempfile.mkdtemp(prefix="atlas_risco_core_dl_"))
    try:
        zip_dest = tmp_dir / asset_name
        download_file(asset_url, zip_dest, timeout=180.0, retries=3, overwrite=True)
        return install_national_core_zip(zip_dest, data_dir)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
