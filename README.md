<div align="center">

<h2>PROJECT ZOMBOID BACKUP TOOL<br><sub>Quick, reliable backups for your saves</sub></h3>

![Project Zomboid](https://img.shields.io/badge/Project_Zomboid-42.20.4-8B0000?style=for-the-badge)
![Python](https://img.shields.io/badge/Python-3.14+-0038A8?style=for-the-badge)
![PySide6](https://img.shields.io/badge/GUI-PySide6-FFB300?style=for-the-badge)

**By NealNeil**

</div>

---

I built this to back up my saves while playing the unstable version of Project Zomboid. It is intentionally simple, and I've used it in my daily gameplay for over 9 months. Tested and working on **42.20.4 (stable)**.

<img width="1920" height="1080" alt="App screenshot" src="https://github.com/user-attachments/assets/7969bee9-fab0-4b61-8a03-4bfc05123c49" />

## Features

- Back up your current save
- Add notes to each backup, so you know where you left off
- Restore any previous backup
- Open the backup folder from the app

> [!WARNING]
> **Close the game completely** before using this tool.

## Run from source

Requires **Python 3.14+** and PySide6.

```bash
pip install -r requirements.txt
python app.py
```

To build an executable, use **PyInstaller 6.15.0 or newer**.

To run the tests:

```bash
pytest tests/test_backup.py
```

## Compression

- New backups use **Zstandard** inside ZIP when your Python build passes a real write/read check.
- Otherwise the app falls back to **DEFLATE level 1** and records `compression_fallback: true` in the backup's JSON file.
- Older DEFLATE backups can always be listed and restored.

## Disclaimer

This is a personal tool provided "AS IS". The developer is not responsible for any data loss, so always double-check your backups.
