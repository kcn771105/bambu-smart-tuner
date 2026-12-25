"""Qt window cleanup for tests that share a QApplication without app.exec()."""
from PySide6.QtCore import QCoreApplication, QEvent, QSettings

# 界面语言的偏好存在本机注册表/HOME 里；测试不该继承「上次有人切成了英文」，
# 否则断言中文文案的用例会莫名其妙失败。需要英文的用例自己 patch 偏好。
QSettings(QSettings.defaultFormat(), QSettings.Scope.UserScope,
          "Bambu Smart Tuner", "Bambu Smart Tuner").setValue("ui/language", "zh")


def dispose_window(window):
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)
