from PySide6.QtWidgets import (
    QMainWindow, QPushButton, QVBoxLayout, QHBoxLayout, QWidget, QFrame,
    QLabel, QMessageBox, QComboBox, QProgressBar, QInputDialog,
    QCheckBox, QGridLayout
)
from PySide6.QtGui import QIcon, QFontMetrics
from PySide6.QtCore import Qt
from pathlib import Path
import os
import json

from core.paths import get_all_worlds
from gui.worker import BackupWorker
from gui.restore_worker import RestoreWorker


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PZ Save Manager by NealNeil")
        self.resize(450, 250)

        icon_path = Path(__file__).parent.parent / "icon.ico"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        else:
            print(f"Warning: icon not found at {icon_path}")

        QMessageBox.warning(
            self,
            "Caution",
            "This software is provided 'AS IS', without warranty of any kind, express or implied.\n\n"
            "While designed to assist with Project Zomboid save management, it is currently in "
            "development. Users should be aware that save corruption is possible.\n\n"
            "The developer Neal shall not be held liable for any damages or data loss "
            "resulting from the use of this software."
        )


        self.worlds = get_all_worlds()
        self.manual_dir = Path("backups/manual")
        self.manual_dir.mkdir(parents=True, exist_ok=True)
        self.backup_worker = None
        self.restore_worker = None

        self.world_select = QComboBox()
        for w in self.worlds:
            self.world_select.addItem(f"{w['mode']} - {w['name']}")
        self.world_select.currentIndexChanged.connect(self.refresh_backup_list)

        self.save_btn = QPushButton("Create Manual Save")
        self.save_btn.clicked.connect(self.manual_save)

        self.backup_dropdown = QComboBox()

        self.restore_btn = QPushButton("Restore Selected Backup")
        self.restore_btn.clicked.connect(self.restore_selected)

        self.line = QFrame()
        self.line.setFrameShape(QFrame.HLine)
        self.line.setFrameShadow(QFrame.Sunken)

        self.open_folder_btn = QPushButton("Open Backup Folder")
        self.open_folder_btn.clicked.connect(self.open_backup_folder)

        self.backups_size_label = QLabel("Backups: - GB")
        self.backups_size_label.setToolTip(
            "Total size of the backups folder. Use this to spot when it's time "
            "to delete some older/unneeded backups."
        )
        size_font = self.backups_size_label.font()
        size_font.setPointSize(max(size_font.pointSize() - 1, 7))
        self.backups_size_label.setFont(size_font)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()

        self.dev_details_check = QCheckBox("Developer Details")
        self.dev_details_check.setChecked(False)
        self.dev_details_check.toggled.connect(self._on_dev_details_toggled)

        self.dev_panel = QWidget()
        dev_layout = QGridLayout(self.dev_panel)
        dev_layout.setContentsMargins(4, 2, 4, 2)
        dev_layout.setHorizontalSpacing(8)
        dev_layout.setVerticalSpacing(2)

        self._dev_value_labels = {}
        dev_rows = [
            ("phase", "Phase:"),
            ("file", "File:"),
            ("files", "Files:"),
            ("bytes", "Bytes:"),
            ("percent", "Percent:"),
            ("throughput", "Throughput:"),
            ("elapsed", "Elapsed:"),
            ("eta", "ETA:"),
            ("compression", "Compression:"),
            ("archive", "Archive size:"),
            ("ratio", "Ratio:"),
        ]
        for row, (key, caption) in enumerate(dev_rows):
            caption_label = QLabel(caption)
            value_label = QLabel("-")
            value_label.setObjectName(f"dev_{key}_value")
            f = caption_label.font()
            f.setPointSize(max(f.pointSize() - 1, 7))
            caption_label.setFont(f)
            value_label.setFont(f)
            dev_layout.addWidget(caption_label, row, 0)
            dev_layout.addWidget(value_label, row, 1)
            self._dev_value_labels[key] = value_label

        self.dev_panel.setVisible(False)
        self._last_progress = None

        layout = QVBoxLayout()
        layout.addWidget(QLabel("Step 1: Select World"))
        layout.addWidget(self.world_select)
        layout.addWidget(self.save_btn)
        layout.addSpacing(10)
        layout.addWidget(QLabel("Step 2: Select Backup to Restore"))
        layout.addWidget(self.backup_dropdown)
        layout.addWidget(self.restore_btn)
        layout.addWidget(self.progress)
        layout.addWidget(self.dev_details_check)
        layout.addWidget(self.dev_panel)
        layout.addSpacing(10)
        layout.addWidget(self.line)
        layout.addSpacing(5)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.open_folder_btn)
        folder_row.addWidget(self.backups_size_label)
        layout.addLayout(folder_row)
        layout.addStretch(1)

        container = QWidget()
        container.setLayout(layout)
        self.setCentralWidget(container)

        self.refresh_backup_list()
        self._refresh_backups_size()

    def refresh_backup_list(self):
        self.backup_dropdown.clear()
        index = self.world_select.currentIndex()
        if index < 0:
            return
        world = self.worlds[index]

        for zip_file in sorted(self.manual_dir.glob("*.zip"), reverse=True):
            meta_file = zip_file.with_suffix(".json")
            if meta_file.exists():
                with open(meta_file) as f:
                    meta = json.load(f)
                    if meta.get("world") == world["name"]:
                        label = meta.get("label", "")
                        timestamp = meta.get("timestamp", "")
                        display_text = f"{label} ({timestamp})" if label else f"{zip_file.name} ({timestamp})"
                        self.backup_dropdown.addItem(display_text, zip_file)

    def _compute_folder_size_bytes(self, folder: Path) -> int:
        total = 0
        try:
            for root, _dirs, files in os.walk(folder):
                for name in files:
                    try:
                        total += os.path.getsize(os.path.join(root, name))
                    except OSError:
                        pass
        except OSError:
            pass
        return total

    def _refresh_backups_size(self):
        size_bytes = self._compute_folder_size_bytes(self.manual_dir)
        gb = size_bytes / (1024 ** 3)
        self.backups_size_label.setText(f"Backups: {gb:.2f} GB")

    def _on_dev_details_toggled(self, checked):
        self.dev_panel.setVisible(checked)

    def _set_dev_row(self, key, text):
        label = self._dev_value_labels.get(key)
        if label is None:
            return
        if key == "file" and text:
            metrics = QFontMetrics(label.font())
            text = metrics.elidedText(text, Qt.ElideMiddle, 220)
        label.setText(text)

    def _reset_dev_panel(self):
        for key in self._dev_value_labels:
            self._dev_value_labels[key].setText("-")

    def _update_dev_panel(self, progress):
        """progress: core.backup.BackupProgress"""
        self._last_progress = progress
        self._set_dev_row("phase", progress.phase)
        self._set_dev_row("file", progress.current_relative_path or "-")
        self._set_dev_row("files", f"{progress.files_done} / {progress.files_total}" if progress.files_total else str(progress.files_done))
        if progress.bytes_total:
            self._set_dev_row("bytes", f"{progress.bytes_done:,} / {progress.bytes_total:,} B")
            pct = min(100.0, 100.0 * progress.bytes_done / progress.bytes_total)
            self._set_dev_row("percent", f"{pct:.1f}%")
        else:
            self._set_dev_row("bytes", f"{progress.bytes_done:,} B")
            self._set_dev_row("percent", "-")
        rate_tracked = progress.phase in ("Copying", "Compressing")
        self._set_dev_row("throughput", f"{progress.throughput_mib_s:.2f} MiB/s" if rate_tracked else "-")
        self._set_dev_row("elapsed", f"{progress.elapsed_seconds:.1f}s")
        self._set_dev_row("eta", f"{progress.eta_seconds:.1f}s" if progress.eta_seconds is not None else "-")
        level_txt = f" (level {progress.compression_level})" if progress.compression_level is not None else ""
        fallback_txt = " [fallback: DEFLATE]" if progress.fallback_used else ""
        self._set_dev_row("compression", f"{progress.compression_name}{level_txt}{fallback_txt}")
        if progress.archive_bytes:
            self._set_dev_row("archive", f"{progress.archive_bytes:,} B")
            if progress.bytes_total:
                ratio = progress.bytes_total / progress.archive_bytes if progress.archive_bytes else 0
                self._set_dev_row("ratio", f"{ratio:.2f}x")
        else:
            self._set_dev_row("archive", "-")
            self._set_dev_row("ratio", "-")

    def _on_backup_progress(self, progress):
        if progress.phase == "Scanning" or not progress.bytes_total:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 1000)
            if progress.bytes_total:
                value = int(1000 * min(1.0, progress.bytes_done / progress.bytes_total))
            elif progress.files_total:
                value = int(1000 * min(1.0, progress.files_done / progress.files_total))
            else:
                value = 0
            self.progress.setValue(value)

        phase_labels = {
            "Scanning": "Scanning...",
            "Copying": "Copying save...",
            "Compressing": "Compressing (do not close)...",
            "Verifying": "Verifying (do not close)...",
            "Writing metadata": "Finishing up (do not close)...",
            "Finalizing": "Finishing up (do not close)...",
        }
        self.save_btn.setText(phase_labels.get(progress.phase, "Working..."))

        self._update_dev_panel(progress)

    def _on_backup_source_copied(self):
        QMessageBox.information(
            self,
            "Safe to Resume",
            "Your save has been copied. You can resume playing Project Zomboid now.\n\n"
            "This backup will keep compressing in the background"
            "Do not terminate the program till it finishes compressing and verifying the backup."
        )


    def restore_selected(self):
        if self.backup_worker is not None or self.restore_worker is not None:
            QMessageBox.information(self, "Busy", "Another backup/restore operation is already in progress.")
            return

        zip_path = self.backup_dropdown.currentData()
        if not zip_path:
            QMessageBox.warning(self, "No Selection", "Please select a backup from the list.")
            return

        index = self.world_select.currentIndex()
        world = self.worlds[index]

        confirm = QMessageBox.question(
            self,
            "Confirm Restore",
            f"Restore '{zip_path.name}'?\n\nThis will overwrite your current save!",
            QMessageBox.Yes | QMessageBox.No
        )
        if confirm != QMessageBox.Yes:
            return

        self.save_btn.setEnabled(False)
        self.restore_btn.setEnabled(False)
        self.progress.setRange(0, 0)
        self.progress.show()

        self.restore_worker = RestoreWorker(zip_path, world["path"])
        self.restore_worker.progress.connect(lambda phase: self._set_dev_row("phase", phase))
        self.restore_worker.succeeded.connect(self.on_restore_done)
        self.restore_worker.failed.connect(self.on_restore_error)
        self.restore_worker.finished.connect(self._cleanup_restore_worker)
        self.restore_worker.start()

    def on_restore_done(self):
        QMessageBox.information(self, "Success", "Backup restored successfully!")

    def on_restore_error(self, msg):
        QMessageBox.critical(self, "Error", f"Failed to restore: {msg}")

    def _cleanup_restore_worker(self):
        self.progress.hide()
        self.save_btn.setEnabled(True)
        self.restore_btn.setEnabled(True)
        self.restore_worker = None


    def manual_save(self):
        if self.backup_worker is not None or self.restore_worker is not None:
            QMessageBox.information(self, "Busy", "Another backup/restore operation is already in progress.")
            return

        index = self.world_select.currentIndex()
        world = self.worlds[index]

        label, ok = QInputDialog.getText(self, "Save Name", "Give this backup a name:")
        if not ok:
            return

        self._reset_dev_panel()
        self.progress.setRange(0, 0)
        self.progress.show()
        self.save_btn.setEnabled(False)
        self.restore_btn.setEnabled(False)

        self.backup_worker = BackupWorker(world["path"], self.manual_dir, "manual_slot", label=label)
        self.backup_worker.progress.connect(self._on_backup_progress)
        self.backup_worker.source_copied.connect(self._on_backup_source_copied)
        self.backup_worker.succeeded.connect(self.on_backup_done)
        self.backup_worker.failed.connect(self.on_backup_error)
        self.backup_worker.finished.connect(self._cleanup_backup_worker)
        self.backup_worker.start()

    def on_backup_done(self, result):
        QMessageBox.information(self, "Success", "Save created!")
        self.refresh_backup_list()
        self._refresh_backups_size()

    def on_backup_error(self, msg):
        QMessageBox.critical(self, "Error", msg)

    def _cleanup_backup_worker(self):
        self.progress.hide()
        self.save_btn.setText("Create Manual Save")
        self.save_btn.setEnabled(True)
        self.restore_btn.setEnabled(True)
        self.backup_worker = None

    def open_backup_folder(self):
        os.startfile(self.manual_dir.resolve())
        self._refresh_backups_size()
