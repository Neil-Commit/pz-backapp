"""
Core backup/restore logic for PZ Save Manager.

"""

from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional
from uuid import uuid4

class BackupError(Exception):
    pass

@dataclass(frozen=True)
class BackupProgress:
    phase: str
    current_relative_path: Optional[str]
    files_done: int
    files_total: int
    bytes_done: int
    bytes_total: int
    archive_bytes: int
    elapsed_seconds: float
    throughput_mib_s: float
    eta_seconds: Optional[float]
    compression_name: str
    compression_level: Optional[int]
    fallback_used: bool


@dataclass(frozen=True)
class BackupResult:
    zip_path: Path
    metadata_path: Path
    archive_bytes: int
    source_bytes: int
    file_count: int
    elapsed_seconds: float
    compression_name: str
    compression_level: Optional[int]
    zip_method_id: int
    fallback_used: bool
    phase_seconds: dict


ProgressCallback = Callable[[BackupProgress], None]

_ALWAYS_SUPPORTED_READ_METHODS = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}

_MIN_EMIT_INTERVAL_SECONDS = 0.15
_MIN_EMIT_BYTE_DELTA = 512 * 1024

def _detect_zstandard() -> bool:
    try:
        if not hasattr(zipfile, "ZIP_ZSTANDARD"):
            return False
        import compression.zstd  # noqa: F401  (import-availability probe)

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_ZSTANDARD) as zf:
            zf.writestr("selftest.txt", b"pz-backup-zstd-selftest")
        buf.seek(0)
        with zipfile.ZipFile(buf, "r") as zf:
            return zf.read("selftest.txt") == b"pz-backup-zstd-selftest"
    except Exception:
        return False


def _resolve_compression_policy(compression, compresslevel):
    if compression is not None:
        # respect it as-is heh
        name = "zstandard" if compression == getattr(zipfile, "ZIP_ZSTANDARD", object()) else (
            "deflate" if compression == zipfile.ZIP_DEFLATED else "stored"
        )
        level = compresslevel
        return compression, level, name, False

    if _detect_zstandard():
        level = compresslevel if compresslevel is not None else 3
        return zipfile.ZIP_ZSTANDARD, level, "zstandard", False
    return zipfile.ZIP_DEFLATED, 1, "deflate", True

def _scan_source(source_dir: Path):
    root = source_dir.resolve()
    entries = []
    stack = [root]

    while stack:
        current = stack.pop()
        try:
            scan_iter = os.scandir(current)
        except OSError as e:
            raise BackupError(f"Cannot read directory during scan: {e}") from e

        had_children = False
        try:
            with scan_iter as it:
                for entry in it:
                    had_children = True
                    try:
                        is_symlink = entry.is_symlink()
                    except OSError as e:
                        raise BackupError(f"Cannot inspect entry during scan: {e}") from e

                    if is_symlink:
                        raise BackupError(
                            f"Symlink/reparse point not supported in backups: {entry.name}"
                        )

                    rel = os.path.relpath(entry.path, root).replace(os.sep, "/")
                    if rel.startswith("../") or rel == ".." or os.path.isabs(rel):
                        raise BackupError(f"Entry outside source root rejected: {rel}")

                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError as e:
                        raise BackupError(f"Cannot inspect entry during scan: {e}") from e

                    if is_dir:
                        stack.append(entry.path)
                        continue

                    try:
                        is_file = entry.is_file(follow_symlinks=False)
                    except OSError as e:
                        raise BackupError(f"Cannot inspect entry during scan: {e}") from e

                    if not is_file:
                        # Sockets, devices, etc. Fail loudly rather than skip silently.
                        raise BackupError(f"Unsupported filesystem entry type: {rel}")

                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError as e:
                        raise BackupError(f"Cannot read file during scan: {rel}: {e}") from e

                    entries.append({"abs": entry.path, "rel": rel, "size": st.st_size, "is_dir": False})
        except OSError as e:
            raise BackupError(f"Directory changed or became unreadable during scan: {e}") from e

        if not had_children and current != root:
            rel_dir = os.path.relpath(current, root).replace(os.sep, "/") + "/"
            entries.append({"abs": str(current), "rel": rel_dir, "size": 0, "is_dir": True})

    return entries

class _ProgressThrottle:

    def __init__(self, callback: Optional[ProgressCallback]):
        self._callback = callback
        self._last_time = 0.0
        self._last_bytes = -1
        self._last_phase = None

    def maybe_emit(self, progress: BackupProgress, force: bool = False) -> None:
        if self._callback is None:
            return
        now = time.monotonic()
        phase_changed = progress.phase != self._last_phase
        bytes_delta = progress.bytes_done - self._last_bytes
        time_elapsed = now - self._last_time
        if force or phase_changed or time_elapsed >= _MIN_EMIT_INTERVAL_SECONDS or bytes_delta >= _MIN_EMIT_BYTE_DELTA:
            self._callback(progress)
            self._last_time = now
            self._last_bytes = progress.bytes_done
            self._last_phase = progress.phase

def _reserve_final_names(dest_dir: Path, slot_name: str, timestamp: str):
    base = f"{slot_name}_{timestamp}"
    candidate = base
    n = 2
    while (dest_dir / f"{candidate}.zip").exists() or (dest_dir / f"{candidate}.json").exists():
        candidate = f"{base}_{n}"
        n += 1
    return dest_dir / f"{candidate}.zip", dest_dir / f"{candidate}.json"


def _make_temp_path(dest_dir: Path, suffix: str) -> Path:
    fd, path = tempfile.mkstemp(prefix=".pzbackup-", suffix=suffix, dir=str(dest_dir))
    os.close(fd)
    return Path(path)


def _cleanup(*paths: Path) -> None:
    for p in paths:
        try:
            if p and p.exists():
                p.unlink()
        except OSError:
            pass

def create_backup(
    source_dir: Path,
    dest_dir: Path,
    slot_name: str,
    label: str = "",
    *,
    compression: Optional[int] = None,
    compresslevel: Optional[int] = None,
    progress_callback: Optional[ProgressCallback] = None,
    on_source_copied: Optional[Callable[[], None]] = None,
) -> BackupResult:

    source_dir = Path(source_dir)
    dest_dir = Path(dest_dir)

    if not source_dir.exists() or not source_dir.is_dir():
        raise BackupError(f"World folder not found: {source_dir.name}")

    dest_dir.mkdir(parents=True, exist_ok=True)

    start = time.monotonic()
    phase_seconds: dict = {}
    throttle = _ProgressThrottle(progress_callback)

    compress_type, level, compression_name, fallback_used = _resolve_compression_policy(
        compression, compresslevel
    )
    zip_method_id = int(compress_type)

    _RATE_TRACKED_PHASES = {"Copying", "Compressing"}

    def emit(phase, phase_start, current_rel=None, files_done=0, files_total=0, bytes_done=0,
              bytes_total=0, archive_bytes=0, force=False):
        now = time.monotonic()
        elapsed_total = now - start
        phase_elapsed = now - phase_start
        throughput = 0.0
        eta = None
        if phase in _RATE_TRACKED_PHASES and phase_elapsed > 0.05:
            throughput = (bytes_done / (1024 * 1024)) / phase_elapsed
            if bytes_total > 0 and bytes_done > 0 and phase_elapsed > 1.0:
                rate = bytes_done / phase_elapsed
                if rate > 0:
                    eta = max(0.0, (bytes_total - bytes_done) / rate)
        throttle.maybe_emit(
            BackupProgress(
                phase=phase,
                current_relative_path=current_rel,
                files_done=files_done,
                files_total=files_total,
                bytes_done=bytes_done,
                bytes_total=bytes_total,
                archive_bytes=archive_bytes,
                elapsed_seconds=elapsed_total,
                throughput_mib_s=throughput,
                eta_seconds=eta,
                compression_name=compression_name,
                compression_level=level,
                fallback_used=fallback_used,
            ),
            force=force,
        )

    zip_tmp: Optional[Path] = None
    meta_tmp: Optional[Path] = None
    zip_final: Optional[Path] = None
    meta_final: Optional[Path] = None
    meta_finalized = False
    staging_dir: Optional[Path] = None

    try:
        # scanning
        scan_start = time.monotonic()
        emit("Scanning", scan_start, force=True)
        entries = _scan_source(source_dir)
        phase_seconds["scan"] = time.monotonic() - scan_start

        files = [e for e in entries if not e["is_dir"]]
        empty_dirs = sorted((e["rel"] for e in entries if e["is_dir"]))
        files_total = len(files)
        bytes_total = sum(e["size"] for e in files)

        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        zip_final, meta_final = _reserve_final_names(dest_dir, slot_name, timestamp)
        zip_tmp = _make_temp_path(dest_dir, ".zip.tmp")
        meta_tmp = _make_temp_path(dest_dir, ".json.tmp")

        # copying
        staging_dir = dest_dir / f".pzbackup-staging-{uuid4().hex[:8]}"
        staging_dir.mkdir(parents=True, exist_ok=True)

        copy_start = time.monotonic()
        emit("Copying", copy_start, files_total=files_total, bytes_total=bytes_total, force=True)

        for rel_dir in empty_dirs:
            (staging_dir / rel_dir).mkdir(parents=True, exist_ok=True)

        copy_files_done = 0
        copy_bytes_done = 0
        for entry in files:
            rel = entry["rel"]
            dest_path = staging_dir / rel
            try:
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(entry["abs"], dest_path)
            except OSError as e:
                raise BackupError(f"Failed to copy source file '{rel}': {e}") from e

            copy_files_done += 1
            copy_bytes_done += entry["size"]
            emit(
                "Copying",
                copy_start,
                current_rel=rel,
                files_done=copy_files_done,
                files_total=files_total,
                bytes_done=copy_bytes_done,
                bytes_total=bytes_total,
            )
        phase_seconds["copy"] = time.monotonic() - copy_start
        emit("Copying", copy_start, files_done=copy_files_done, files_total=files_total,
             bytes_done=copy_bytes_done, bytes_total=bytes_total, force=True)
        if on_source_copied is not None:
            try:
                on_source_copied()
            except Exception:
                pass

        # compress
        write_start = time.monotonic()
        emit("Compressing", write_start, files_total=files_total, bytes_total=bytes_total, force=True)
        files_done = 0
        bytes_done = 0
        with zipfile.ZipFile(zip_tmp, "w", compress_type, compresslevel=level, allowZip64=True) as zf:
            for rel_dir in empty_dirs:
                zf.mkdir(rel_dir)

            for entry in files:
                rel = entry["rel"]
                staged_abs = staging_dir / rel
                try:
                    zf.write(staged_abs, rel, compress_type=compress_type, compresslevel=level)
                except OSError as e:
                    raise BackupError(f"Failed to read staged file '{rel}': {e}") from e

                files_done += 1
                bytes_done += entry["size"]
                emit(
                    "Compressing",
                    write_start,
                    current_rel=rel,
                    files_done=files_done,
                    files_total=files_total,
                    bytes_done=bytes_done,
                    bytes_total=bytes_total,
                )
        phase_seconds["compress"] = time.monotonic() - write_start
        emit("Compressing", write_start, files_done=files_done, files_total=files_total,
             bytes_done=bytes_done, bytes_total=bytes_total, force=True)

        # verify
        verify_start = time.monotonic()
        emit("Verifying", verify_start, files_done=files_done, files_total=files_total,
             bytes_done=bytes_done, bytes_total=bytes_total, force=True)
        with zipfile.ZipFile(zip_tmp, "r") as zf:
            bad_member = zf.testzip()
        if bad_member is not None:
            raise BackupError(f"Backup archive failed integrity check at: {bad_member}")
        phase_seconds["verify"] = time.monotonic() - verify_start

        archive_bytes = zip_tmp.stat().st_size

        # metadata
        meta_start = time.monotonic()
        emit("Writing metadata", meta_start, files_done=files_done, files_total=files_total,
             bytes_done=bytes_done, bytes_total=bytes_total,
             archive_bytes=archive_bytes, force=True)
        elapsed_total = time.monotonic() - start
        meta = {
            # Legacy keys
            "slot": slot_name,
            "world": source_dir.name,
            "timestamp": timestamp,
            "label": label,
            "size": archive_bytes,
            # New optional keys.
            "compression": compression_name,
            "compression_level": level,
            "zip_method_id": zip_method_id,
            "compression_fallback": fallback_used,
            "source_size": bytes_total,
            "file_count": files_total,
            "elapsed_seconds": round(elapsed_total, 3),
        }
        with open(meta_tmp, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=4)
            f.flush()
            os.fsync(f.fileno())
        phase_seconds["metadata"] = time.monotonic() - meta_start

        # final
        finalize_start = time.monotonic()
        emit("Finalizing", finalize_start, files_done=files_done, files_total=files_total,
             bytes_done=bytes_done, bytes_total=bytes_total,
             archive_bytes=archive_bytes, force=True)

        if meta_final.exists() or zip_final.exists():
            raise BackupError("A backup with the reserved name already exists; aborting.")

        meta_tmp.rename(meta_final)
        meta_finalized = True
        meta_tmp = None

        zip_tmp.rename(zip_final)
        zip_tmp = None
        phase_seconds["finalize"] = time.monotonic() - finalize_start

        total_elapsed = time.monotonic() - start
        emit("Finalizing", finalize_start, files_done=files_done, files_total=files_total,
             bytes_done=bytes_done, bytes_total=bytes_total,
             archive_bytes=archive_bytes, force=True)

        return BackupResult(
            zip_path=zip_final,
            metadata_path=meta_final,
            archive_bytes=archive_bytes,
            source_bytes=bytes_total,
            file_count=files_total,
            elapsed_seconds=total_elapsed,
            compression_name=compression_name,
            compression_level=level,
            zip_method_id=zip_method_id,
            fallback_used=fallback_used,
            phase_seconds=phase_seconds,
        )

    except BaseException:
        _cleanup(zip_tmp, meta_tmp)
        if meta_finalized and meta_final is not None and not (zip_final and zip_final.exists()):
            _cleanup(meta_final)
        raise
    finally:
        if staging_dir is not None:
            shutil.rmtree(staging_dir, ignore_errors=True)

def _supported_read_methods():
    methods = set(_ALWAYS_SUPPORTED_READ_METHODS)
    if hasattr(zipfile, "ZIP_ZSTANDARD") and _detect_zstandard():
        methods.add(zipfile.ZIP_ZSTANDARD)
    return methods


def _validate_member_name(name: str) -> str:
    norm = name.replace("\\", "/")
    if norm.startswith("/") or Path(norm).is_absolute():
        raise BackupError(f"Archive contains an absolute path: {name}")
    parts = norm.split("/")
    if any(part == ".." for part in parts):
        raise BackupError(f"Archive contains a path traversal entry: {name}")
    if len(parts[0]) >= 2 and parts[0][1] == ":":
        raise BackupError(f"Archive contains a drive-qualified path: {name}")
    if norm.startswith("\\\\") or name.startswith("\\\\"):
        raise BackupError(f"Archive contains a UNC path: {name}")
    return norm


def restore_backup(zip_path: Path, target_dir: Path, progress_callback: Optional[Callable[[str], None]] = None) -> None:

    zip_path = Path(zip_path)
    target_dir = Path(target_dir)

    if not zip_path.exists():
        raise BackupError(f"Backup archive not found: {zip_path.name}")

    if progress_callback:
        progress_callback("Validating archive")

    supported = _supported_read_methods()
    parent = target_dir.parent
    tmp_extract = None
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            seen = set()
            for info in zf.infolist():
                if info.compress_type not in supported:
                    raise BackupError(
                        f"Archive uses a compression method not supported by this "
                        f"build (method id {info.compress_type})."
                    )
                norm = _validate_member_name(info.filename)
                if norm in seen:
                    raise BackupError(f"Archive contains a duplicate entry: {info.filename}")
                seen.add(norm)

            if progress_callback:
                progress_callback("Verifying archive")
            bad_member = zf.testzip()
            if bad_member is not None:
                raise BackupError(f"Archive failed integrity check at: {bad_member}")

            parent.mkdir(parents=True, exist_ok=True)
            tmp_extract = parent / f".{target_dir.name}.restore-tmp-{uuid4().hex[:8]}"
            if tmp_extract.exists():
                shutil.rmtree(tmp_extract)
            tmp_extract.mkdir(parents=True)

            if progress_callback:
                progress_callback("Extracting")
            try:
                zf.extractall(tmp_extract)
            except Exception as e:
                shutil.rmtree(tmp_extract, ignore_errors=True)
                raise BackupError(f"Failed to extract backup archive: {e}") from e
    except zipfile.BadZipFile as e:
        raise BackupError(f"Backup archive is corrupt or unreadable: {e}") from e

    if progress_callback:
        progress_callback("Finalizing")
    rollback_dir = parent / f".{target_dir.name}.rollback-{uuid4().hex[:8]}"
    moved_current = False
    try:
        if target_dir.exists():
            target_dir.rename(rollback_dir)
            moved_current = True
        tmp_extract.rename(target_dir)
    except Exception as e:
        if moved_current and rollback_dir.exists() and not target_dir.exists():
            rollback_dir.rename(target_dir)
        shutil.rmtree(tmp_extract, ignore_errors=True)
        raise BackupError(f"Failed to restore world (rolled back): {e}") from e

    if moved_current:
        shutil.rmtree(rollback_dir, ignore_errors=True)
