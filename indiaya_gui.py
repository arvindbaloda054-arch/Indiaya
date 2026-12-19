"""Indiaya / Vani Desktop GUI Application.

A clean Windows desktop GUI with chat box, voice mic button,
settings menu, and status indicator. Connects to the existing
Chikki Python brain in the background.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QTextEdit, QLineEdit, QFrame, QDialog,
    QGridLayout, QCheckBox, QComboBox, QSpinBox, QGroupBox,
    QMessageBox, QDialogButtonBox, QSystemTrayIcon
)
from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtGui import QFont

from chikki.core import ChikkiCore
from chikki.config import APP_VERSION
from chikki.config import Config
from chikki.logger import get_logger
from chikki.updater import UpdateChecker, is_newer, parse_version


STYLESHEET = """
    QWidget#centralWidget {
        background: #0a0a1a;
        color: #e0e0e8;
    }
    QLabel#titleLabel {
        color: #00d4ff;
        font-size: 20pt;
        font-weight: bold;
    }
    QLabel#statusLabel {
        color: #00ff88;
        font-size: 12pt;
    }
    QPushButton#micButton {
        background: #1a1a2a;
        border: 2px solid #00d4ff;
        border-radius: 30px;
        color: #00d4ff;
        font-size: 16pt;
        font-weight: bold;
        min-width: 64px;
        min-height: 64px;
    }
    QPushButton#micButton.recording {
        background: #ff4444;
        border: 2px solid #ff0000;
        color: #ffffff;
    }
    QPushButton#sendButton {
        background: #00d4ff;
        color: #0a0a1a;
        border: none;
        border-radius: 8px;
        font-weight: bold;
        padding: 4px 16px;
    }
    QPushButton#sendButton:disabled {
        background: #333344;
        color: #666677;
    }
    QPushButton#settingsBtn {
        background: transparent;
        color: #aaaaaa;
        border: none;
        font-size: 14pt;
    }
    QPushButton#settingsBtn:hover {
        color: #ffffff;
    }
    QLineEdit#commandLine {
        background: #1a1a2a;
        border: 1px solid #333344;
        border-radius: 6px;
        padding: 6px;
        color: #e0e0e8;
        font-size: 13pt;
    }
    QLineEdit#commandLine:focus {
        border: 1px solid #00d4ff;
    }
    QTextEdit#chatBox {
        background: #0f0f20;
        border: none;
        border-radius: 8px;
        color: #e0e0e8;
        font-size: 13pt;
        line-height: 1.5;
    }
    QGroupBox {
        border: 1px solid #333344;
        border-radius: 6px;
        margin-top: 12px;
        color: #ffffff;
        font-weight: bold;
    }
    QGroupBox::title {
        subcontrol-origin: margin;
        left: 8px;
        padding: 0 4px 0 4px;
    }
    QProgressBar {
        border: 1px solid #333344;
        border-radius: 4px;
        text-align: center;
        color: #e0e0e8;
    }
    QProgressBar::chunk {
        background: #00d4ff;
        width: 10px;
    }
    QComboBox {
        background: #1a1a2a;
        border: 1px solid #333344;
        border-radius: 6px;
        padding: 4px;
        color: #e0e0e8;
    }
    QComboBox QAbstractItemView {
        background: #0f0f20;
        color: #e0e0e8;
    }
"""


class IndiayaApp(QMainWindow):
    """Futuristic Indiaya / Vani desktop assistant GUI."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Indiaya Ultra — {APP_VERSION}")
        self.setMinimumSize(1024, 640)
        self.resize(1200, 800)

        self.setStyleSheet(STYLESHEET)
        self.setWindowFlags(Qt.Window)

        # --- Top bar: title + status + settings ---
        self.topBar = QWidget()
        self.topBar.setFixedHeight(50)
        self.topBar.setStyleSheet("background: #121224; border-bottom: 1px solid #333344;")
        self.topLayout = QHBoxLayout(self.topBar)
        self.topLayout.setContentsMargins(12, 8, 12, 8)
        self.topLayout.setSpacing(12)

        self.titleLabel = QLabel("Indiaya Ultra")
        self.titleLabel.setObjectName("titleLabel")
        self.titleLabel.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)

        self.statusLabel = QLabel("STATUS: OFFLINE")
        self.statusLabel.setObjectName("statusLabel")
        self.statusLabel.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.settingsBtn = QPushButton("⚙")
        self.settingsBtn.setObjectName("settingsBtn")
        self.settingsBtn.setFixedSize(32, 32)
        self.settingsBtn.clicked.connect(self.openSettings)

        self.topLayout.addWidget(self.titleLabel)
        self.topLayout.addStretch()
        self.topLayout.addWidget(self.statusLabel)
        self.topLayout.addWidget(self.settingsBtn)

        # --- Chat area ---
        self.chatBox = QTextEdit()
        self.chatBox.setObjectName("chatBox")
        self.chatBox.setReadOnly(True)

        # --- Input area ---
        self.inputFrame = QWidget()
        self.inputFrame.setFixedHeight(80)
        self.inputFrame.setStyleSheet("background: #141426; border-top: 1px solid #333344;")
        self.inputLayout = QHBoxLayout(self.inputFrame)
        self.inputLayout.setContentsMargins(12, 8, 12, 8)
        self.inputLayout.setSpacing(8)

        self.commandLine = QLineEdit()
        self.commandLine.setObjectName("commandLine")
        self.commandLine.setPlaceholderText("Type a command or speak…")
        self.commandLine.returnPressed.connect(self.onSendText)

        self.micButton = QPushButton("🎤")
        self.micButton.setObjectName("micButton")
        self.micButton.setCheckable(True)
        self.micButton.clicked.connect(self.onMicToggle)

        self.sendButton = QPushButton("→")
        self.sendButton.setObjectName("sendButton")
        self.sendButton.setFixedSize(40, 40)
        self.sendButton.clicked.connect(self.onSendText)

        self.inputLayout.addWidget(self.commandLine, 1)
        self.inputLayout.addWidget(self.micButton)
        self.inputLayout.addWidget(self.sendButton)

        # --- Main layout ---
        self.mainLayout = QVBoxLayout(self)
        self.mainLayout.setContentsMargins(0, 0, 0, 0)
        self.mainLayout.setSpacing(0)
        self.mainLayout.addWidget(self.topBar)
        self.mainLayout.addWidget(self.chatBox, 1)
        self.mainLayout.addWidget(self.inputFrame)

        # --- Core init ---
        self.core = None
        self.listening = False

        self.initCore()
        self.showMessage(f"Indiaya {APP_VERSION} — ready, Boss.")

    # ------------------------------------------------------------------
    def initCore(self):
        try:
            self.core = ChikkiCore(config=None, logger=get_logger(Config()), start_background=False)
            self.statusLabel.setText("STATUS: ONLINE")
            self.appendChat("b", "Systems online, Boss. How can I help?")
        except Exception as exc:
            self.statusLabel.setText("STATUS: ERROR")
            QMessageBox.critical(self, "Chikki Error", f"Failed to init core:\n{exc}")

    # ------------------------------------------------------------------
    def showMessage(self, msg: str):
        self.appendChat("b", msg)

    # ------------------------------------------------------------------
    def appendChat(self, speaker: str, text: str):
        ts = datetime.now().strftime("%H:%M:%S")
        color = "#00d4ff" if speaker == "b" else "#ffffff"
        label = "Indiaya" if speaker == "b" else "You"
        self.chatBox.append(f"<font color='#888888'>[{ts}]</font> "
                            f"<b style='color:{color}'>{label}:</b> {text}")

    # ------------------------------------------------------------------
    def onMicToggle(self, checked: bool):
        self.listening = checked
        self.micButton.setChecked(checked)
        if checked:
            self.micButton.setProperty("class", "recording")
        else:
            self.micButton.setProperty("class", "")
        QApplication.style().unpolish(self.micButton)
        QApplication.style().polish(self.micButton)

    # ------------------------------------------------------------------
    def onSendText(self):
        text = self.commandLine.text().strip()
        if not text:
            return
        self.appendChat("y", text)
        self.commandLine.clear()
        self.processCommand(text)

    # ------------------------------------------------------------------
    def processCommand(self, text: str):
        if not self.core:
            self.appendChat("b", "Core not initialized, Boss.")
            return

        low = text.lower().strip()

        if low in ("hello", "hi", "hey", "namaste", "salaam"):
            self.appendChat("b", "Systems online, Boss. How can I help?")
            return

        if any(kw in low for kw in ("shut down", "power off", "exit", "quit", "stop")):
            self.appendChat("b", "Powering down core systems, Boss. Goodbye.")
            try:
                self.core.request_shutdown()
            except Exception:
                pass
            QApplication.quit()
            return

        if "female voice" in low:
            self.core.set_voice("female")
            self.appendChat("b", "Voice switched to female, Boss.")
            return
        if "male voice" in low:
            self.core.set_voice("male")
            self.appendChat("b", "Voice switched to male, Boss.")
            return

        if low.startswith("mode "):
            mode_name = low.split(" ", 1)[1].upper()
            if self.core.set_mode(mode_name):
                self.appendChat("b", f"{mode_name} mode active, Boss.")
            else:
                self.appendChat("b", f"Unknown mode '{mode_name}', Boss.")
            return

        if "status" in low or "report" in low:
            try:
                report = self.core.status_report()
                self.appendChat("b", report)
            except Exception as e:
                self.appendChat("b", f"Could not get status: {e}")
            return

        if "remember" in low:
            rest = low.replace("remember", "", 1).strip()
            if rest:
                try:
                    self.core.remember_fact(rest)
                    self.appendChat("b", f"Remembered, Boss: {rest}")
                except Exception as e:
                    self.appendChat("b", f"Could not remember: {e}")
            return

        # Try generic core routing
        try:
            res = self.core._route(text) if hasattr(self.core, '_route') else None
            if res:
                reply = res.get("reply", "")
                if reply:
                    self.appendChat("b", reply)
                else:
                    self.appendChat("b", "Command received, Boss.")
            else:
                self.appendChat("b", f"I heard: {text}, Boss.")
        except Exception as e:
            self.appendChat("b", f"Command failed: {e}, Boss.")

    # ------------------------------------------------------------------
    def openSettings(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Settings")
        dlg.resize(400, 300)
        layout = QVBoxLayout(dlg)

        grpVoice = QGroupBox("Voice")
        vlay = QVBoxLayout(grpVoice)

        self.voiceGender = QComboBox()
        self.voiceGender.addItems(["Female", "Male"])
        cur_gender = "Female"
        if self.core and self.core.audio:
            cur_gender = "Female" if getattr(self.core.audio, 'gender', 'male') == 'female' else "Male"
        self.voiceGender.setCurrentText(cur_gender)
        vlay.addWidget(QLabel("Gender:"))
        vlay.addWidget(self.voiceGender)

        self.voiceRate = QSpinBox()
        self.voiceRate.setRange(0, 300)
        if self.core and self.core.audio:
            self.voiceRate.setValue(int(getattr(self.core.audio, 'rate', 1.0) * 100))
        else:
            self.voiceRate.setValue(100)
        vlay.addWidget(QLabel("Speech Rate (%):"))
        vlay.addWidget(self.voiceRate)

        layout.addWidget(grpVoice)

        grpUpdate = QGroupBox("Updates")
        uplay = QVBoxLayout(grpUpdate)
        self.updateCheck = QCheckBox("Check for updates on startup")
        self.updateCheck.setChecked(True)
        if self.core:
            self.updateCheck.setChecked(bool(self.core.config.get("update_check", True)))
        uplay.addWidget(self.updateCheck)
        layout.addWidget(grpUpdate)

        layout.addStretch()
        btnBox = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btnBox.accepted.connect(dlg.accept)
        btnBox.rejected.connect(dlg.reject)
        layout.addWidget(btnBox)

        if dlg.exec_() == QDialog.Accepted:
            if self.core:
                gender = "female" if self.voiceGender.currentText() == "Female" else "male"
                self.core.set_voice(gender)
                rate = self.voiceRate.value() / 100.0
                try:
                    self.core.set_voice_rate(rate)
                except Exception:
                    pass
                self.core.config.set("update_check", self.updateCheck.isChecked())
                self.core.config.set("auto_update", self.updateCheck.isChecked())

    # ------------------------------------------------------------------
    def closeEvent(self, event):
        event.accept()


def check_for_updates(current_version: str, repo: str = "arvindbaloda054-arch/Indiaya"):
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/releases/latest",
            headers={"User-Agent": "Indiaya-Updater"},
        )
        resp = urllib.request.urlopen(req, timeout=10)
        data = json.loads(resp.read().decode())
        latest_tag = data.get("tag_name", "").replace("v", "")
        body = data.get("body", "")
        if not latest_tag:
            return
        if is_newer(latest_tag, current_version):
            print(f"[UPDATE] New version available: {latest_tag} (current: {current_version})")
            print(body[:200])
    except Exception as e:
        print(f"[UPDATE] Check failed: {e}")


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Indiaya")
    app.setApplicationVersion(APP_VERSION)

    check_for_updates(APP_VERSION, "arvindbaloda054-arch/Indiaya")

    window = IndiayaApp()
    window.show()

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
