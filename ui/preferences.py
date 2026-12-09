"""本机界面偏好，同时供窗口和面板使用。"""
from PySide6.QtCore import QSettings


def settings() -> QSettings:
    return QSettings(QSettings.defaultFormat(), QSettings.Scope.UserScope,
                     "Bambu Smart Tuner", "Bambu Smart Tuner")
