from __future__ import annotations

import os
import sys

# Force AVFoundation backend on macOS — the FFmpeg backend segfaults on
# H.264 video files with this version of PySide6/Qt multimedia.
os.environ.setdefault("QT_MEDIA_BACKEND", "darwin")

from PySide6.QtWidgets import QApplication

from mv_editor.gui.main_window import MainWindow


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("MV Editor")
    app.setOrganizationName("mv-editor")

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
