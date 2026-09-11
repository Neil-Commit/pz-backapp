
# Project Zomboid Backup Tool

<img width="1920" height="1080" alt="image" src="https://github.com/user-attachments/assets/7969bee9-fab0-4b61-8a03-4bfc05123c49" />

A simple, reliable backup tool for Project Zomboid saves, designed for speed and peace of mind.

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

### Running from source
```
pip install -r requirements.txt   # PySide6, etc. (pin exact versions in your environment)
python app.py
```

### Automated tests
Focused correctness tests live in `tests/test_backup.py` (`pytest tests/test_backup.py`). They use
small temporary fixtures only -- no large generated fixtures are committed to the repo.

## Disclaimer

This is a personal utility tool provided "AS IS". While designed to assist with save management, the developer (NealNeil) is not responsible for any data loss. Always double-check your backups!

---

