from PySide6.QtCore import QThread, Signal

from core.backup import create_backup, BackupError


class BackupWorker(QThread):

    progress = Signal(object)
    source_copied = Signal()
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, source_dir, dest_dir, slot, label=""):
        super().__init__()
        self.source_dir = source_dir
        self.dest_dir = dest_dir
        self.slot = slot
        self.label = label

    def run(self):
        try:
            result = create_backup(
                self.source_dir,
                self.dest_dir,
                self.slot,
                self.label,
                progress_callback=self.progress.emit,
                on_source_copied=self.source_copied.emit,
            )
            self.succeeded.emit(result)
        except BackupError as e:
            self.failed.emit(str(e))
        except Exception as e:
            self.failed.emit(f"Unexpected error: {e}")
