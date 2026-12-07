"""Per-UF snapshot packaging, SHA-256 verification, and GitHub Releases downloader."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from atlas_risco.constants import ALL_UFS, DEFAULT_GITHUB_REPO
from atlas_risco.http_client import download_file, fetch_json


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_uf_pack(uf_dir: Path) -> dict[str, Any]:
    """Verify manifest.json and SHA-256 checksums for an installed UF pack directory."""
    manifest_path = uf_dir / "manifest.json"
    if not manifest_path.exists():
        return {
            "uf": uf_dir.name,
            "path": str(uf_dir),
            "valid": False,
            "error": "manifest.json ausente",
            "files": [],
        }

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files_meta: dict[str, dict[str, Any]] = manifest.get("files") or {}
    file_results: list[dict[str, Any]] = []
    all_ok = True

    for fname, meta in files_meta.items():
        fpath = uf_dir / fname
        if not fpath.exists():
            all_ok = False
            file_results.append({"filename": fname, "ok": False, "reason": "missing"})
            continue
        actual_sha = sha256_file(fpath)
        expected_sha = str(meta.get("sha256") or "")
        ok = actual_sha == expected_sha
        if not ok:
            all_ok = False
        file_results.append(
            {
                "filename": fname,
                "ok": ok,
                "size_bytes": fpath.stat().st_size,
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
                    "hazard_rows": ((manifest.get("files") or {}).get(f"hazard_polygons_{uf}.parquet") or {}).get(
                        "row_count", 0
                    ),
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
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                target_name = Path(member.filename).name
                if not target_name or ".." in Path(member.filename).parts:
                    raise ValueError(f"Entrada zip insegura detectada: {member.filename}")
                with zf.open(member, "r") as src, (stage_dir / target_name).open("wb") as dst:
                    shutil.copyfileobj(src, dst)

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
    rel = fetch_json(
        f"https://api.github.com/repos/{repo}/releases/tags/{tag}", timeout=20.0, retries=2
    )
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
        extracted_names: list[str] = []
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                target_name = Path(member.filename).name
                if not target_name or ".." in Path(member.filename).parts:
                    raise ValueError(f"Entrada zip insegura detectada: {member.filename}")
                if not (target_name.endswith(".parquet") or target_name == "manifest.json"):
                    continue
                with zf.open(member, "r") as src, (stage_dir / target_name).open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted_names.append(target_name)

        for req_name in ("municipalities_br.parquet", "s2id_history_br.parquet"):
            if not (stage_dir / req_name).is_file():
                raise ValueError(f"Arquivo obrigatório '{req_name}' ausente em {zip_path}")

        snapshot_tag = "unknown"
        manifest_path = stage_dir / "manifest.json"
        if manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            snapshot_tag = str(manifest.get("snapshot_tag") or "unknown")
            files_meta: dict[str, dict[str, Any]] = manifest.get("files") or {}
            for fname in extracted_names:
                if fname == "manifest.json":
                    continue
                meta = files_meta.get(fname)
                if not meta or not meta.get("sha256"):
                    continue
                fpath = stage_dir / fname
                actual_sha = sha256_file(fpath)
                expected_sha = str(meta["sha256"])
                if actual_sha != expected_sha:
                    raise ValueError(
                        f"Falha na verificação SHA-256 para '{fname}' em {zip_path}: "
                        f"esperado {expected_sha}, obtido {actual_sha}"
                    )

        data_dir.mkdir(parents=True, exist_ok=True)
        for fname in sorted(set(extracted_names)):
            src_fp = stage_dir / fname
            dst_fp = data_dir / fname
            tmp_dst = data_dir / f".{fname}.tmp.{os.getpid()}"
            shutil.copy2(src_fp, tmp_dst)
            os.replace(tmp_dst, dst_fp)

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

