# Project Zomboid Backup Tool

A simple, reliable backup tool for Project Zomboid saves, designed for speed and peace of mind.
Overview

## Overview

This app was built to solve a personal problem: backing up saves while playing on the unstable version of Project Zomboid. It’s intentionally simple and focused, no unnecessary features, just quick and reliable backups.

## Features

* Backup your current save
* Add notes to each backup (so you know where you left off)
* Open the backup folder directly from the app
* Restore any previously saved backup

## Warning

Make sure you are **NOT currently playing** your save when using this program.
For best results, only run the app when the game is completely closed.

## Status

* Version: Tested and working on **Project Zomboid 42.20.4 (stable)**.
* Reliability: Actively used in personal daily gameplay for over 9 months.

## Build & Development

### Requirements
* Python 3.14+ (required for native `zipfile.ZIP_ZSTANDARD` / `compression.zstd`)
* PySide6 (pinned version verified against your interpreter)
* PyInstaller >= 6.15.0 (first release with Python 3.14 support), for building the executable

### Compression policy
* New backups use **Zstandard-in-ZIP** (ZIP method id 93) when the running Python build genuinely
  supports it (constant present, `compression.zstd` importable, and a real write/read round trip
  succeeds -- not just a `hasattr` check).
* If Zstandard isn't available, the app automatically falls back to **DEFLATE, level 1**
  (`compression_fallback: true` in the backup's JSON sidecar).
* Older DEFLATE backups made by earlier versions of this app always remain listable and restorable,
  regardless of which mode is active on the machine doing the restoring.
* Zstandard ZIP members (method 93) are standards-based but not universally supported by older
  extraction tools or older Python `zipfile` versions. This app is the guaranteed restore path;
  if you need a backup to open in another tool, prefer the DEFLATE fallback or a tool that
  understands ZIP method 93.

### Running from source
```
pip install -r requirements.txt   # PySide6, etc. (pin exact versions in your environment)
python app.py
```

### Building the Windows executable
```
pyinstaller app.spec
```
`app.spec` is the canonical, reproducible windowed build definition (icon + `console=False`
preserved). Build on Windows -- PyInstaller does not cross-compile. After a clean build:

1. Inspect `build/app/warn-app.txt` for anything related to `compression.zstd`; only add a
   hidden import/hook if the warnings show it was actually missed.
2. Run the packaged `.exe` and perform a manual create+restore smoke test against a small test
   world, confirming the created backup's JSON sidecar reports `"compression": "zstandard"`
   (or the honest `"deflate"` / `"compression_fallback": true` if Zstandard isn't available in
   that build).
3. Restore an existing legacy DEFLATE backup with the packaged `.exe` and confirm it succeeds.

### Automated tests
Focused correctness tests live in `tests/test_backup.py` (`pytest tests/test_backup.py`). They use
small temporary fixtures only -- no large generated fixtures are committed to the repo.

## Disclaimer

This is a personal utility tool provided "AS IS". While designed to assist with save management, the developer (NealNeil) is not responsible for any data loss. Always double-check your backups!

---

