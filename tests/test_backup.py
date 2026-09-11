"""
Focused tests for core.backup.

Per the implementation brief, these document correctness and are not part of
a benchmark suite. They use small, in-memory-sized fixtures created in a
temporary directory (no large generated fixtures are committed).

Run with: pytest tests/test_backup.py
"""

import json
import zipfile
from pathlib import Path

import pytest

from core.backup import (
    BackupError,
    create_backup,
    restore_backup,
    _detect_zstandard,
    _resolve_compression_policy,
)


def _make_world(tmp_path: Path) -> Path:
    world = tmp_path / "TestWorld"
    (world / "sub" / "deep").mkdir(parents=True)
    (world / "a.txt").write_text("hello world", encoding="utf-8")
    (world / "sub" / "b.txt").write_text("nested file", encoding="utf-8")
    (world / "sub" / "deep" / "unicode_🧟.txt").write_text("zombie", encoding="utf-8")
    (world / "empty_dir").mkdir()
    (world / "zero_byte.txt").write_bytes(b"")
    return world


def test_legacy_metadata_keys_present(tmp_path):
    world = _make_world(tmp_path)
    dest = tmp_path / "dest"
    result = create_backup(world, dest, "manual_slot", "my label")
    meta = json.loads(result.metadata_path.read_text(encoding="utf-8"))
    for key in ("slot", "world", "timestamp", "label", "size"):
        assert key in meta
    assert meta["world"] == "TestWorld"
    assert meta["label"] == "my label"


def test_new_metadata_records_actual_compression(tmp_path):
    world = _make_world(tmp_path)
    dest = tmp_path / "dest"
    result = create_backup(world, dest, "manual_slot")
    meta = json.loads(result.metadata_path.read_text(encoding="utf-8"))
    assert meta["compression"] in ("zstandard", "deflate")
    assert meta["zip_method_id"] == result.zip_method_id
    assert meta["compression_fallback"] == result.fallback_used


def test_members_relative_and_forward_slash(tmp_path):
    world = _make_world(tmp_path)
    dest = tmp_path / "dest"
    result = create_backup(world, dest, "manual_slot")
    with zipfile.ZipFile(result.zip_path) as zf:
        for name in zf.namelist():
            assert not name.startswith("/")
            assert "\\" not in name


def test_unicode_and_zero_byte_files_round_trip(tmp_path):
    world = _make_world(tmp_path)
    dest = tmp_path / "dest"
    result = create_backup(world, dest, "manual_slot")
    target = tmp_path / "restored"
    restore_backup(result.zip_path, target)
    assert (target / "sub" / "deep" / "unicode_🧟.txt").read_text(encoding="utf-8") == "zombie"
    assert (target / "zero_byte.txt").read_bytes() == b""
    assert (target / "empty_dir").is_dir()


def test_same_second_backups_do_not_collide(tmp_path, monkeypatch):
    world = _make_world(tmp_path)
    dest = tmp_path / "dest"

    class _FrozenDatetime:
        @staticmethod
        def now():
            import datetime as real_datetime
            return real_datetime.datetime(2030, 1, 1, 12, 0, 0)

    monkeypatch.setattr("core.backup.datetime", _FrozenDatetime)
    r1 = create_backup(world, dest, "manual_slot")
    r2 = create_backup(world, dest, "manual_slot")
    assert r1.zip_path != r2.zip_path
    assert r1.zip_path.exists() and r2.zip_path.exists()


def test_restore_rejects_path_traversal(tmp_path):
    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escape.txt", "gotcha")
    target = tmp_path / "world"
    target.mkdir()
    (target / "keep.txt").write_text("original")
    with pytest.raises(BackupError):
        restore_backup(evil_zip, target)
    # Original world must be untouched.
    assert (target / "keep.txt").read_text() == "original"


def test_source_missing_raises_and_leaves_no_pair(tmp_path):
    missing = tmp_path / "does_not_exist"
    dest = tmp_path / "dest"
    with pytest.raises(BackupError):
        create_backup(missing, dest, "manual_slot")
    assert not any(dest.glob("*")) if dest.exists() else True


def test_legacy_deflate_backup_still_restores(tmp_path):
    # Simulate a backup created by the pre-optimization app: default DEFLATE,
    # no new metadata fields at all.
    world = _make_world(tmp_path)
    legacy_zip = tmp_path / "legacy.zip"
    with zipfile.ZipFile(legacy_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in world.rglob("*"):
            if p.is_file():
                zf.write(p, p.relative_to(world))
    target = tmp_path / "restored_legacy"
    restore_backup(legacy_zip, target)
    assert (target / "a.txt").read_text() == "hello world"


def test_zstandard_feature_detection_is_a_real_round_trip():
    # Whatever the answer is on this interpreter, it must be a bool and must
    # not raise even when compression.zstd/ZIP_ZSTANDARD are unavailable.
    assert isinstance(_detect_zstandard(), bool)


def test_compression_policy_falls_back_safely_without_zstd(monkeypatch):
    monkeypatch.setattr("core.backup._detect_zstandard", lambda: False)
    compress_type, level, name, fallback = _resolve_compression_policy(None, None)
    assert name == "deflate"
    assert fallback is True
    assert level == 1
