from PySide6.QtCore import QThread, Signal

from core.backup import restore_backup, BackupError


class RestoreWorker(QThread):

    progress = Signal(str)
    succeeded = Signal()
    failed = Signal(str)

    def __init__(self, zip_path, target_dir):
        super().__init__()
        self.zip_path = zip_path
        self.target_dir = target_dir

    def run(self):
        try:
            restore_backup(self.zip_path, self.target_dir, progress_callback=self.progress.emit)
            self.succeeded.emit()
        except BackupError as e:
            self.failed.emit(str(e))
        except Exception as e:
            self.failed.emit(f"Unexpected error: {e}")
