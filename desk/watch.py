"""Observe only the open library. No worker thread and no file contents in notifications."""
import os

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication, QDialog

from check_context import Refused
from desk import files11

if os.name == "nt":
    from ctypes import WinDLL
    from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR

    kernel = WinDLL("kernel32")
    first = kernel.FindFirstChangeNotificationW
    first.argtypes, first.restype = [LPCWSTR, BOOL, DWORD], HANDLE
    advance = kernel.FindNextChangeNotification
    advance.argtypes, advance.restype = [HANDLE], BOOL
    release = kernel.FindCloseChangeNotification
    release.argtypes, release.restype = [HANDLE], BOOL
    wait = kernel.WaitForSingleObject
    wait.argtypes, wait.restype = [HANDLE, DWORD], DWORD


class LibraryWatch(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.root = self.identity = self.handle = None
        self.poll = QTimer(self)
        self.poll.setInterval(250)
        self.poll.timeout.connect(self.check)
        self.settle = QTimer(self)
        self.settle.setSingleShot(True)
        self.settle.timeout.connect(self.deliver)

    def start(self, root):
        self.stop()
        self.root = root
        self.ticks = 0
        self.attach()
        self.poll.start()

    def detach(self):
        if self.handle:
            release(self.handle)
            self.handle = None

    def stop(self):
        self.poll.stop()
        self.settle.stop()
        self.detach()
        self.root = self.identity = None

    def attach(self):
        # A new library may not exist until its first import. Never watch its parent.
        try:
            info = files11._folder(self.root, self.root)
            identity = info.st_dev, info.st_ino
        except (OSError, Refused, ValueError):
            identity = None
        changed = self.identity != identity
        if changed:
            self.detach()
            self.identity = identity
        if identity and not self.handle and os.name == "nt":
            # File and directory names, attributes, size and last write, recursively.
            handle = first(str(self.root), True, 0x1F)
            if handle and handle != HANDLE(-1).value:
                self.handle = handle
        return changed

    def check(self):
        self.ticks += 1
        dirty = False
        if self.handle:
            # The zero timeout probes only the kernel event, without scanning the disk.
            status = wait(self.handle, 0)
            if status != 258:  # WAIT_TIMEOUT
                dirty = True
                if status != 0 or not advance(self.handle):
                    self.detach()
        if self.ticks % 8 == 0:
            # Reattach if the root itself was renamed or recreated. Fall back to
            # incremental scans only on filesystems without native notifications.
            fallback = self.identity and not self.handle
            dirty = self.attach() or fallback or dirty
        if dirty:
            self.settle.start(400)

    def deliver(self):
        w = self.parent()
        if (QApplication.activeModalWidget() or QApplication.activePopupWidget()
                or any(d.isVisible() for d in w.findChildren(QDialog)) or w.timer.isActive()):
            self.settle.start(400)
        elif self.root and w.shelf.root == self.root and not w.demo:
            w.refresh(automatic=True)
