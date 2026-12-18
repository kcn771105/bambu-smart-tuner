"""Qt window cleanup for tests that share a QApplication without app.exec()."""
from PySide6.QtCore import QCoreApplication, QEvent


def dispose_window(window):
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)
