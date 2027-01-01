"""ADB Studio. Python 3.11+ and PySide6. Bundle the platform's Android
platform-tools in tools/ beside this file (include adb.exe and its DLLs on
Windows). Frozen builds use sys._MEIPASS. Build separately on each OS.
Requires Android shell stat, realpath, sha256sum and mv -nT. Unsupported
operations fail closed. Session command history stays in memory.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import posixpath
import re
import shlex
import shutil
import stat
import subprocess
import sys
import threading
import time
import uuid
from collections import OrderedDict, deque
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from html import escape
from pathlib import Path
from typing import ClassVar

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QEvent,
    QEventLoop,
    QItemSelectionModel,
    QLockFile,
    QMimeData,
    QObject,
    QPoint,
    QPropertyAnimation,
    QRectF,
    QRunnable,
    QSettings,
    QSize,
    QStandardPaths,
    Qt,
    QThread,
    QThreadPool,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QDrag,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QIcon,
    QImageReader,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QSplitterHandle,
    QStackedWidget,
    QStyleFactory,
    QTabBar,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

if getattr(sys, "frozen", False):
    PROJECT_ROOT = Path(sys._MEIPASS)
else:
    PROJECT_ROOT = Path(__file__).resolve().parent

LOCAL_ADB_PATH = PROJECT_ROOT / "tools" / ("adb.exe" if os.name == "nt" else "adb")

ISOLATED_ADB_ENV = {
    **os.environ,
    "PATH": os.environ.get("PATH", ""),
    "ADB_SERVER_SOCKET": "tcp:localhost:5037",
}

ISOLATED_ADB_ENV.pop("ADB_SERVER_PORT", None)
ISOLATED_ADB_ENV.pop("ANDROID_ADB_SERVER_PORT", None)

DRAG_MIME = "application/x-adb-studio-items"
REMOTE_BATCH = 150
CACHE_LIMIT = 48
# ---------------------------------------------------------------------------
# Material (Google) dark theme
#   background        #131314     surface container   #1E1F20
#   surface high      #282A2C     outline variant     #2D2F31
#   on-surface        #E3E3E3     on-surface variant  #C4C7C5
#   primary           #A8C7FA     on-primary          #062E6F
# ---------------------------------------------------------------------------
MATERIAL_DARK_QSS = """
QMainWindow, QWidget#Root {
    background-color: #131314;
}
QWidget {
    font-family: "Google Sans", "Google Sans Text", "Inter", "SF Pro Text", "Segoe UI", sans-serif;
    font-size: 13px;
    color: #E3E3E3;
}
QToolTip {
    background-color: #303134;
    color: #E3E3E3;
    border: none;
    padding: 6px 10px;
}
QMessageBox {
    background-color: #1E1F20;
}

/* ---------- Typography ---------- */
QLabel#AppTitle {
    font-size: 23px;
    font-weight: 500;
    color: #E3E3E3;
}
QLabel#PaneTitle {
    font-size: 17px;
    font-weight: 500;
    color: #E3E3E3;
}
QLabel#MutedLabel {
    font-size: 12px;
    color: #A5A8AB;
}
QLabel#DialogTitle {
    font-size: 22px;
    font-weight: 500;
    color: #E3E3E3;
}
QLabel#DialogBody {
    font-size: 14px;
    color: #C4C7C5;
}
QLabel#FileName {
    font-size: 15px;
    font-weight: 500;
    color: #E3E3E3;
}
QLabel#Overline {
    font-size: 11px;
    font-weight: 500;
    color: #A5A8AB;
}
QLabel#RouteName {
    font-size: 14px;
    font-weight: 500;
    color: #E3E3E3;
}
QLabel#MonoPath {
    font-family: "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace;
    font-size: 11.5px;
    color: #C4C7C5;
}
QLabel#ItemsLabel {
    font-size: 13px;
    color: #C4C7C5;
}
QLabel#ResultLabel {
    font-size: 12px;
    color: #C4C7C5;
}
QLabel#ResultLabel[state="error"] {
    color: #F2B8B5;
}

/* ---------- Surfaces ---------- */
QFrame#PaneCard {
    background-color: #1B1C1E;
    border: 1px solid #303134;
    border-radius: 20px;
}
QFrame#Chip {
    background-color: #1E1F20;
    border: none;
    border-radius: 16px;
}
QLabel#Dot {
    background-color: #5F6368;
    border-radius: 4px;
}
QLabel#Dot[state="ok"] {
    background-color: #81C995;
}
QLabel#Dot[state="error"] {
    background-color: #F28B82;
}
QFrame#ModalBackdrop {
    background-color: rgba(0, 0, 0, 0.62);
}
QFrame#DialogCard {
    background-color: #282A2C;
    border: none;
    border-radius: 28px;
}
QFrame#RouteBox {
    background-color: #1E1F20;
    border: none;
    border-radius: 16px;
}
QFrame#Divider {
    background-color: #36393B;
    max-height: 1px;
    min-height: 1px;
    border: none;
}

/* ---------- Inputs ---------- */
QLineEdit {
    background-color: #131314;
    color: #C4C7C5;
    border: 1px solid #2D2F31;
    border-radius: 18px;
    padding: 7px 14px;
    selection-background-color: #0842A0;
    selection-color: #D3E3FD;
}
QLineEdit:focus {
    border: 1px solid #A8C7FA;
    color: #E3E3E3;
}

/* ---------- Buttons ---------- */
QPushButton {
    background-color: #282A2C;
    color: #E3E3E3;
    border: none;
    border-radius: 18px;
    padding: 8px 18px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #333537;
}
QPushButton:pressed {
    background-color: #3C3F41;
}
QPushButton:disabled {
    background-color: #202123;
    color: #5F6368;
}
QPushButton#IconBtn {
    padding: 0px;
    border-radius: 18px;
    background-color: transparent;
}
QPushButton#IconBtn:hover {
    background-color: #2D2F31;
}
QPushButton#IconBtn:pressed {
    background-color: #3C3F41;
}
QPushButton#PrimaryBtn {
    background-color: #A8C7FA;
    color: #062E6F;
}
QPushButton#PrimaryBtn:hover {
    background-color: #BAD2FB;
}
QPushButton#PrimaryBtn:pressed {
    background-color: #92B6F0;
}
QPushButton#TextBtn {
    background-color: transparent;
    color: #A8C7FA;
    padding: 8px 16px;
}
QPushButton#TextBtn:hover {
    background-color: rgba(168, 199, 250, 0.10);
}
QPushButton#TextBtn:pressed {
    background-color: rgba(168, 199, 250, 0.18);
}
QPushButton#DangerTextBtn {
    background-color: transparent;
    color: #F2B8B5;
    padding: 8px 16px;
}
QPushButton#DangerTextBtn:hover {
    background-color: rgba(242, 184, 181, 0.10);
}
QPushButton#DangerTextBtn:disabled {
    color: #5F6368;
    background-color: transparent;
}

/* ---------- File grid ---------- */
QListWidget#IconGrid {
    background-color: transparent;
    border: 2px solid transparent;
    border-radius: 14px;
    outline: none;
    padding: 4px;
}
QListWidget#IconGrid[dragOver="true"] {
    background-color: rgba(168, 199, 250, 0.07);
    border: 2px solid #A8C7FA;
}
QListWidget#IconGrid::item {
    color: #C4C7C5;
    border-radius: 12px;
    padding: 3px;
}
QListWidget#IconGrid::item:hover {
    background-color: rgba(227, 227, 227, 0.06);
}
QListWidget#IconGrid::item:selected,
QListWidget#IconGrid::item:selected:active,
QListWidget#IconGrid::item:selected:!active {
    background-color: rgba(168, 199, 250, 0.20);
    color: #D3E3FD;
}
QScrollBar:vertical {
    background-color: transparent;
    width: 10px;
    margin: 4px 2px 4px 2px;
}
QScrollBar::handle:vertical {
    background-color: #444746;
    border-radius: 3px;
    min-height: 32px;
}
QScrollBar::handle:vertical:hover {
    background-color: #5F6368;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background-color: transparent;
    height: 0px;
}

/* ---------- Progress ---------- */
QProgressBar {
    background-color: #2D2F31;
    border: none;
    border-radius: 2px;
    min-height: 4px;
    max-height: 4px;
}
QProgressBar::chunk {
    background-color: #A8C7FA;
    border-radius: 2px;
}
QProgressBar#BigProgress {
    border-radius: 3px;
    min-height: 6px;
    max-height: 6px;
}
QProgressBar#BigProgress::chunk {
    border-radius: 3px;
}
QPushButton#SortBtn {
    background-color: #252629;
    border: 1px solid #3C4043;
    border-radius: 14px;
    padding: 6px 12px;
    font-size: 12px;
}
QPushButton#SortBtn:hover { background-color: #34363A; }
QMenu { background-color: #28292C; border: 1px solid #414347; border-radius: 10px; padding: 6px; }
QMenu::item { padding: 9px 22px 9px 12px; border-radius: 6px; }
QMenu::item:selected { background-color: #3B4350; }
QMenu::item:disabled { color: #777A7D; }
QDialog, QInputDialog { background-color: #1E1F20; }
QPlainTextEdit { background-color: #131314; border: 1px solid #414347; border-radius: 12px; padding: 12px; }
QPushButton:focus { border: 1px solid #A8C7FA; }
QSplitter::handle {
    background-color: transparent;
    width: 14px;
}
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def fmt_duration(seconds):
    if seconds is None:
        return "—"
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def fmt_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024**2:
        return f"{size_bytes / 1024:.1f} KB"
    if size_bytes < 1024**3:
        return f"{size_bytes / (1024**2):.1f} MB"
    return f"{size_bytes / (1024**3):.2f} GB"


def plain_permissions(mode):
    folder = stat.S_ISDIR(mode)
    third = "open folder" if folder else "run"

    def who(bits):
        parts = [n for n, flag in (("read", 4), ("write", 2), (third, 1)) if bits & flag]
        return ", ".join(parts) if parts else "no access"

    return (
        f"Owner: {who((mode >> 6) & 7)}\n"
        f"Group: {who((mode >> 3) & 7)}\n"
        f"Everyone else: {who(mode & 7)}"
    )


def file_tooltip(name, is_dir, size, modified):
    if is_dir:
        # Directory entry size is not the recursive content size.
        size_text = "Not shown for folders"
    else:
        size_text = fmt_size(size)
    date_text = modified.strftime("%d %b %Y, %H:%M") if modified else "Unavailable"
    kind = (
        "Folder"
        if is_dir
        else (
            Path(name).suffix.lstrip(".").upper() + " file"
            if Path(name).suffix
            else "File"
        )
    )
    return (
        f"<b>{escape(name)}</b><br><br>"
        f"Type: {escape(kind)}<br>Size: {escape(size_text)}<br>"
        f"Modified: {escape(date_text)}"
    )


def restore_focus(widget):
    """Give focus back after a menu/dialog closes (Qt would otherwise pass it
    to the next widget in the tab chain, e.g. the other pane's address bar)."""
    try:
        if widget is not None and widget.isVisible() and widget.isEnabled():
            widget.setFocus(Qt.OtherFocusReason)
    except RuntimeError:  # widget was deleted
        pass


def repolish(widget: QWidget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def hidpi_pixmap(width: int, height: int, dpr: float = 2.0) -> QPixmap:
    pm = QPixmap(int(width * dpr), int(height * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    return pm


TOKEN = uuid.uuid4().hex
q = shlex.quote
LOG = deque(maxlen=700)


def log(message):
    LOG.append(time.strftime("%H:%M:%S  ") + str(message)[:3000])


def validate(name, windows=None):
    if (
        not isinstance(name, str)
        or name in ("", ".", "..")
        or "/" in name
        or "\x00" in name
    ):
        raise ValueError("Invalid file name")
    if windows is None:
        windows = os.name == "nt"
    if windows and (
        re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        or name.endswith((" ", "."))
        or re.fullmatch(
            r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]",
            name.split(".")[0].rstrip(),
            re.IGNORECASE,
        )
    ):
        raise ValueError(f"Unsupported Windows name {name!r}")
    return name


def natural(s):
    return tuple(
        (1, int(x)) if x.isdecimal() else (0, x)
        for x in re.split(r"(\d+)", s.casefold())
    )


def parse_drop_mime(mime):
    try:
        if mime.hasFormat(DRAG_MIME):
            data = json.loads(bytes(mime.data(DRAG_MIME)))
            if not isinstance(data, list) or not data:
                return []
            for item in data:
                if not isinstance(item, dict) or item.get("token") != TOKEN:
                    return []
                role = item["source_role"]
                path = item["path"]
                module = posixpath if role == "remote" else os.path
                if (
                    role not in ("local", "remote")
                    or not isinstance(path, str)
                    or not module.isabs(path)
                    or module.basename(path) != validate(item["name"], False)
                    or type(item["size"]) is not int
                    or item["size"] < 0
                    or type(item["is_dir"]) is not bool
                ):
                    return []
            return data
        return [
            {
                "source_role": "external_local",
                "name": p.name,
                "path": str(p),
                "size": 0,
                "is_dir": False,
            }
            for u in mime.urls()
            if u.isLocalFile()
            for p in [Path(u.toLocalFile())]
            if p.is_absolute() and p.name
        ]
    except (KeyError, ValueError, TypeError, RecursionError):
        return []


class Cancelled(Exception):
    pass


def check(stop):
    if stop and stop.is_set():
        raise Cancelled("Cancelled")


def devices(output):
    return {
        p[0]: p[1]
        for line in output.splitlines()
        if len(p := line.split()) >= 2
        and p[1] in ("device", "offline", "unauthorized", "recovery", "sideload")
    }


class Bridge:
    def __init__(self, binary, serial=""):
        self.binary = str(binary)
        self.serial = serial

    def run(self, args, timeout=25, stop=None, poll=None, quiet=False):
        if args[0] != "devices" and not self.serial:
            raise ValueError("Select an Android device")
        cmd = (
            [self.binary]
            + ([] if args[0] == "devices" else ["-s", self.serial])
            + list(args)
        )
        if not quiet:
            log("$ " + shlex.join(cmd))
        check(stop)
        with subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            env=ISOLATED_ADB_ENV,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as proc:
            last = time.monotonic()
            previous = -1
            next_poll = 0.0
            try:
                while True:
                    try:
                        out, err = proc.communicate(timeout=0.4)
                        break
                    except subprocess.TimeoutExpired:
                        check(stop)
                        # Progress polling spawns extra adb processes, so throttle it.
                        if poll and time.monotonic() >= next_poll:
                            size = poll()
                            next_poll = time.monotonic() + 0.8
                            if size != previous:
                                previous = size
                                last = time.monotonic()
                        if time.monotonic() - last > timeout:
                            raise TimeoutError("ADB stopped responding")
            except BaseException as exc:
                proc.kill()
                proc.communicate()
                log(exc)
                raise
        if err:
            log(err.decode(errors="replace"))
        if proc.returncode:
            reason = (err or out).decode(errors="replace")[
                -1200:
            ] or f"ADB failed ({proc.returncode})"
            log(reason)
            raise OSError(reason)
        return out.decode("utf8")

    def shell(self, cmd, **kw):
        return self.run(["shell", "-T", cmd], **kw)

    def roots(self):
        root = self.shell("realpath /storage/emulated/0 || realpath /sdcard").rstrip(
            "\r\n"
        )
        if not re.fullmatch("/storage/emulated/[0-9]+|/sdcard", root):
            raise ValueError("Unknown storage root")
        roots = {root: "Internal storage"}
        try:
            for line in self.shell("sm list-volumes public").splitlines():
                a = line.split()
                if (
                    len(a) >= 3
                    and a[1] == "mounted"
                    and re.fullmatch("[A-Za-z0-9-]+", a[2])
                    and a[2] != "null"
                ):
                    roots["/storage/" + a[2]] = "SD card · " + a[2]
        except OSError as exc:
            log(exc)
        return roots


@dataclass(frozen=True)
class Info:
    mode: int
    size: int
    modified: int
    dev: int
    ino: int
    uid: int
    gid: int
    change: int

    @property
    def folder(self):
        return stat.S_ISDIR(self.mode)

    def identity(self):
        return (self.dev, self.ino, self.mode, self.size, self.modified, self.change)

    def meta(self, path, fs):
        try:
            dt = datetime.fromtimestamp(self.modified / 1e9)
        except (OverflowError, OSError, ValueError):
            dt = None
        return {
            "name": fs.path.basename(path),
            "path": path,
            "role": fs.role,
            "is_dir": self.folder,
            "modified": dt,
            "size": 0 if self.folder else self.size,
            "permissions": plain_permissions(self.mode),
            "owner": self.uid,
            "group": self.gid,
            "serial": fs.serial,
            "identity": self.identity(),
        }


def local_info(s):
    mode = s.st_mode
    if getattr(s, "st_file_attributes", 0) & 0x400:
        mode = stat.S_IFLNK
    return Info(
        mode,
        s.st_size,
        s.st_mtime_ns,
        s.st_dev,
        s.st_ino,
        s.st_uid,
        s.st_gid,
        s.st_ctime_ns,
    )


def parse_row(row):
    mode, size, modified, dev, ino, uid, gid, c = row.split()
    return Info(
        int(mode, 16),
        int(size),
        int(modified) * 10**9,
        int(dev),
        int(ino),
        int(uid),
        int(gid),
        int(c) * 10**9,
    )


def records(raw):
    if not raw:
        return {}
    parts = raw.split("\0")
    if parts.pop() != "" or len(parts) % 2:
        raise ValueError("Incomplete Android listing")
    result = {}
    for name, row in zip(parts[::2], parts[1::2]):
        validate(name, False)
        if name in result:
            raise ValueError("Duplicate directory entry")
        result[name] = parse_row(row)
    return result


def listing_records(raw):
    """Parse batched listings: NUL-terminated names, one extra NUL, then one
    stat line per name. Several batches may follow each other."""
    result = {}
    pos = 0
    while pos < len(raw):
        end = raw.find("\0\0", pos)
        if end < 0:
            raise ValueError("Incomplete Android listing")
        names = raw[pos:end].split("\0")
        pos = end + 2
        for name in names:
            newline = raw.find("\n", pos)
            if newline < 0:
                raise ValueError("Incomplete Android listing")
            row = raw[pos:newline]
            pos = newline + 1
            validate(name, False)
            if name in result:
                raise ValueError("Duplicate directory entry")
            result[name] = parse_row(row)
    return result


STAT = "stat -c '%f %s %Y %d %i %u %g %Z' "


class Store:
    """Paths are absolute. Remote operations are bound to a single device."""

    def __init__(self, adb=None, roots=()):
        self.adb = adb
        self.roots = tuple(roots)
        self.serial = adb.serial if adb else ""
        self.path = posixpath if adb else os.path
        self.role = "remote" if adb else "local"

    def child(self, parent, name):
        return self.path.join(parent, validate(name, False if self.adb else None))

    def directory(self, p):
        if not self.adb:
            if not p:
                raise ValueError("Enter a directory path")
            return str(Path(p).expanduser().resolve(strict=True))
        if not p.startswith("/") or ".." in p.split("/") or "\0" in p:
            raise ValueError("Invalid Android path")
        p = posixpath.normpath(p)
        if not any(p == r or p.startswith(r + "/") for r in self.roots):
            raise ValueError("Outside approved Android storage")
        if self.adb.shell(f"test -d {q(p)} && realpath {q(p)}") != p + "\n":
            raise ValueError("Storage changed or linked directory")
        return p

    def guard(self, p):
        parent, name = self.path.split(p)
        if (
            not self.path.isabs(p)
            or self.child(parent, name) != p
            or self.directory(parent) != parent
        ):
            raise ValueError("Path changed or linked parent")
        if self.adb:
            if p in self.roots:
                raise ValueError("Storage root protected")
        elif os.path.ismount(p) or Path(p) == Path.home().resolve():
            raise ValueError("Home and mounted volumes are protected")

    def info(self, p):
        if not self.adb:
            try:
                return local_info(os.lstat(p))
            except FileNotFoundError:
                return None
        row = self.adb.shell(
            f"if test -e {q(p)} || test -L {q(p)}; then {STAT}{q(p)}; fi"
        )
        return records("item\0" + row + "\0")["item"] if row else None

    def listing(self, p):
        if not self.adb:
            with os.scandir(p) as it:
                # Windows DirEntry.stat may omit device and file identifiers.
                return {
                    e.name: local_info(
                        os.lstat(e.path)
                        if os.name == "nt"
                        else e.stat(follow_symlinks=False)
                    )
                    for e in it
                }
        # NUL delimiters preserve spaces, arrows, newlines and literal quotes.
        # Entries are stat'ed in batches of 150: one process per batch instead
        # of one per file, which is very slow on Android.
        cmd = f"""cd {q(p)} && test -r . && test -x . || exit 1
flush() {{
    test $# -gt 0 || return 0
    for f; do printf '%s\\000' "${{f#./}}"; done
    printf '\\000'
    {STAT}"$@"
}}
n=0
set --
for f in ./* ./.[!.]* ./..?*; do
    test -e "$f" || test -L "$f" || continue
    set -- "$@" "$f"
    n=$((n + 1))
    if test "$n" -ge 150; then
        flush "$@" || exit 1
        set --
        n=0
    fi
done
flush "$@" || exit 1"""
        return listing_records(self.adb.shell(cmd, timeout=180))

    def index(self, p, mode, hidden):
        """Remote only: names in display order without stat'ing anything."""
        raw = self.adb.shell(
            f"""cd {q(p)} && test -r . && test -x . || exit 1
for f in ./* ./.[!.]* ./..?*; do
    test -e "$f" || test -L "$f" || continue
    if test -L "$f"; then k=l; elif test -d "$f"; then k=d; else k=f; fi
    printf '%s\\000%s\\000' "$k" "${{f#./}}"
done""",
            timeout=180,
        )
        parts = raw.split("\0")
        if parts.pop() != "" or len(parts) % 2:
            raise ValueError("Incomplete Android listing")
        kinds = {}
        for kind, name in zip(parts[::2], parts[1::2]):
            validate(name, False)
            if kind not in ("l", "d", "f") or name in kinds:
                raise ValueError("Invalid or duplicate directory entry")
            kinds[name] = kind == "d"
        names = [n for n in kinds if hidden or not n.startswith(".")]
        known = None
        if mode.startswith("date"):
            newest_first = None
            try:
                lines = self.adb.shell("cd " + q(p) + " && ls -1At", timeout=180).split("\n")
                if lines and lines[-1] == "":
                    lines.pop()
                if len(lines) == len(kinds) and set(lines) == set(kinds):
                    newest_first = lines
            except (OSError, ValueError):
                pass
            if newest_first is None:  # unusual ls or odd names: slow exact path
                known = self.listing(p)
                kinds = {n: i.folder for n, i in known.items()}
                names = [n for n in kinds if hidden or not n.startswith(".")]
                ordered = [n for n in names if n in known]
                ordered.sort(key=natural)
                ordered.sort(key=lambda n: known[n].modified, reverse=mode.endswith("desc"))
            else:
                keep = set(names)
                ordered = [n for n in newest_first if n in keep]
                if mode.endswith("asc"):
                    ordered.reverse()
        else:
            ordered = sorted(names, key=natural, reverse=mode == "name_desc")
        ordered = [n for n in ordered if kinds[n]] + [n for n in ordered if not kinds[n]]
        return ordered, known, sum(kinds[n] for n in ordered)

    def stat_many(self, p, names, directory_id=None):
        """Remote only: stat just these entries, validating the folder in each batch."""
        guard_open = guard_close = ""
        if directory_id is not None:
            expected = q(f"{directory_id[0]}:{directory_id[1]}")
            expected_path = q(p + "\nx")
            guard_open = (
                f'test "$(realpath {q(p)} && printf x)" = {expected_path} && '
                f'test "$(stat -c %d:%i .)" = {expected} || exit 1'
            )
            guard_close = (
                f'test "$(realpath {q(p)} && printf x)" = {expected_path} && '
                f'test "$(stat -c %d:%i {q(p)})" = {expected} || exit 1'
            )
        chunks, cur, size = [], [], 0
        for name in names:
            token = q("./" + validate(name, False))
            if cur and (len(cur) >= REMOTE_BATCH or size + len(token) > 30000):
                chunks.append(cur)
                cur, size = [], 0
            cur.append(token)
            size += len(token) + 1
        if cur:
            chunks.append(cur)
        result = {}
        for chunk in chunks:
            words = " ".join(chunk)
            raw = self.adb.shell(
                f"""cd {q(p)} && test -r . && test -x . || exit 1
{guard_open}
set --
for f in {words}; do
    test -e "$f" || test -L "$f" || continue
    set -- "$@" "$f"
done
if test $# -gt 0; then
    for f; do printf '%s\\000' "${{f#./}}"; done
    printf '\\000'
    {STAT}"$@" || exit 1
fi
{guard_close}""",
                timeout=180,
            )
            result.update(listing_records(raw))
        if set(result) != set(names):
            raise ValueError("Folder contents changed. Refresh and try again.")
        return result

    def require(self, p, identity=None):
        self.guard(p)
        i = self.info(p)
        if not i or (identity and tuple(identity) != i.identity()):
            raise ValueError("Item changed. Refresh and try again: " + p)
        if not i.folder and not stat.S_ISREG(i.mode):
            raise ValueError("Links and special files are unsupported: " + p)
        return i

    def mkdir(self, p):
        self.guard(p)
        if self.adb:
            self.adb.shell("mkdir " + q(p))
        else:
            os.mkdir(p, 0o700)

    def move(self, a, b):
        self.guard(a)
        self.guard(b)
        if self.adb:
            x, y = q(a), q(b)
            self.adb.shell(
                f"test ! -e {y} && test ! -L {y} && mv -nT {x} {y} && test ! -e {x} && test -e {y}"
            )
        else:
            exclusive(a, b)

    def free(self, p):
        if self.adb:
            return (
                int(self.adb.shell("df -k " + q(p)).splitlines()[-1].split()[3]) * 1024
            )
        return shutil.disk_usage(p).free

    def digest(self, p, stop):
        check(stop)
        if self.adb:
            out = self.adb.shell(
                "sha256sum < " + q(p), timeout=1800, stop=stop
            ).split()[0]
            if not re.fullmatch("[0-9a-f]{64}", out):
                raise OSError("Invalid Android checksum")
            return out
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for block in iter(lambda: f.read(1024 * 1024), b""):
                check(stop)
                h.update(block)
        return h.hexdigest()

    def erase(self, p, i, trash=False):
        self.require(p, i.identity())
        if self.adb:
            self.adb.shell(("rmdir " if i.folder else "rm ") + q(p))
        elif trash:
            from PySide6.QtCore import QFile

            if not QFile(p).moveToTrash():
                raise OSError("System Trash unavailable. Item retained.")
        elif i.folder:
            os.rmdir(p)
        else:
            os.unlink(p)


def exclusive(source, target):
    # Exclusive rename: never replace an existing destination, even in a race.
    if sys.platform == "win32":
        os.rename(source, target)
        return
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        fn = libc.renamex_np
        args = (os.fsencode(source), os.fsencode(target), 4)  # RENAME_EXCL
    elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        fn = libc.renameat2
        args = (-100, os.fsencode(source), -100, os.fsencode(target), 1)
    else:
        raise RuntimeError("Exclusive rename is unavailable on this platform")
    fn.restype = ctypes.c_int
    if fn(*args) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(target))


def walk(fs, root, identity=None, stop=None):
    """Produce a stable, parent-first manifest without following links."""
    first = fs.require(root, identity)
    stack = [((), first)]
    entries = {}
    while stack:
        check(stop)
        rel, i = stack.pop()
        p = fs.path.join(root, *rel)
        if i.dev != first.dev or not (i.folder or stat.S_ISREG(i.mode)):
            raise ValueError("Nested mount, link or special file: " + p)
        entries[rel] = i
        if i.folder:
            if not fs.adb and rel and os.path.ismount(p):
                raise ValueError("Nested volume: " + p)
            # Sub-folders on Android were already verified as real directories
            # by the listing's lstat mode, so skip one adb round trip each.
            if (not fs.adb or not rel) and fs.directory(p) != p:
                raise ValueError("Linked folder: " + p)
            stack.extend((rel + (name,), info) for name, info in fs.listing(p).items())
    return entries


def delete(fs, items, permanent=False):
    errors = []
    for m in items:
        p = m["path"]
        try:
            tree = walk(fs, p, m["identity"])
            if not permanent and not fs.adb:
                fs.erase(p, tree[()], True)
                continue
            for rel, i in reversed(tree.items()):
                child = fs.path.join(p, *rel)
                now = fs.require(child)
                if (now.dev, now.ino) != (i.dev, i.ino):
                    raise ValueError("Folder changed")
                fs.erase(child, now if i.folder else i)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            errors.append(f"{p}: {exc}")
    if errors:
        raise OSError("Some items may have been removed.\n" + "\n".join(errors))
    return f"Removed {len(items)} item(s)"


def rename(fs, src, dst, identity):
    fs.require(src, identity)
    target = fs.info(dst)
    if not target:
        fs.move(src, dst)
        return
    if src.casefold() != dst.casefold() or target.identity() != tuple(identity):
        raise FileExistsError(dst)
    # A temporary exclusive sibling works on case-insensitive volumes.
    tmp = fs.child(fs.path.dirname(src), "Rename-" + uuid.uuid4().hex)
    fs.move(src, tmp)
    try:
        fs.move(tmp, dst)
    except Exception as error:
        try:
            fs.move(tmp, src)
        except (OSError, ValueError, subprocess.SubprocessError) as rollback:
            raise OSError(
                f"Rename interrupted. Check {tmp} and {dst}. {rollback}"
            ) from error
        raise


def alternate(fs, p, folder=False, tag=""):
    stem, ext = (p, "") if folder else fs.path.splitext(p)
    for n in range(2, 10002):
        candidate = f"{stem} ({tag}{n}){ext}"
        if not fs.info(candidate):
            return candidate
    raise FileExistsError("No available name")


def state_dir():
    return (
        Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
        / "pending-v1"
    )


class Stage:
    """Only clean a journaled directory on the original device and volume."""

    def __init__(self, fs, dest, tree, journal):
        self.fs = fs
        token = uuid.uuid4().hex
        self.record = Path(journal) / (token + ".json")
        self.root = fs.child(dest, ".adb-studio-" + token + ".part")
        self.payload = fs.child(self.root, "data")
        self.data = {
            "root": self.root,
            "serial": fs.serial,
            "owned": None,
            "allowed": [["data", *rel] for rel in tree],
        }

    def save(self):
        self.record.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = self.record.with_suffix(".tmp")
        with tmp.open("w", encoding="utf8") as f:
            json.dump(self.data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.record)

    def create(self):
        self.save()
        self.fs.mkdir(self.root)
        i = self.fs.require(self.root)
        self.data["owned"] = [i.dev, i.ino]
        try:
            self.save()
        except Exception:
            # No payload is written until the ownership record is durable.
            self.fs.erase(self.root, i)
            self.record.unlink(missing_ok=True)
            raise

    def clean(self):
        cleanup(self.fs, self.record, self.data)


def cleanup(fs, record, d):
    root = d["root"]
    if (
        fs.serial != d["serial"]
        or not re.fullmatch("[a-f0-9]{32}", record.stem)
        or fs.path.basename(root) != ".adb-studio-" + record.stem + ".part"
    ):
        raise ValueError("Unrecognized recovery record")
    fs.guard(root)
    i = fs.info(root)
    if i:
        if not i.folder or [i.dev, i.ino] != d["owned"]:
            raise ValueError("Staging folder identity changed: " + root)
        tree = walk(fs, root, i.identity())
        allowed = {tuple(r) for r in d["allowed"]}
        if not set(tree).issubset(allowed | {()}):
            raise ValueError("Unexpected files in " + root)
        for rel, entry in reversed(tree.items()):
            p = fs.path.join(root, *rel)
            now = fs.require(p)
            if (now.dev, now.ino) != (entry.dev, entry.ino):
                raise ValueError("Staging content changed")
            if (
                os.name == "nt"
                and not fs.adb
                and not entry.folder
                and not entry.mode & stat.S_IWRITE
            ):
                # Only change the read-only flag on a verified private staging file.
                if os.lstat(p).st_nlink != 1:
                    raise ValueError("Linked staging file")
                os.chmod(p, stat.S_IWRITE)
                entry = fs.require(p)
            fs.erase(p, now if entry.folder else entry)
    record.unlink(missing_ok=True)


def recover(fs, journal):
    errors = []
    for record in Path(journal).glob("*.json"):
        try:
            data = json.loads(record.read_text(encoding="utf8"))
            if data["serial"] == fs.serial:
                cleanup(fs, record, data)
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            subprocess.SubprocessError,
        ) as exc:
            errors.append(str(exc))
            log(f"Recovery pending {record}: {exc}")
    return errors


@dataclass
class Job:
    source: Store
    target: Store
    path: str
    destination: str
    identity: tuple | None = None
    destination_id: tuple | None = None


class Engine:
    def __init__(
        self, journal, stop=None, event=lambda *a: None, ask=lambda *a: "skip"
    ):
        self.journal = journal
        self.stop = stop or threading.Event()
        self.event = event
        self.ask = ask
        self.total = self.done = self.skipped = 0
        self.last = 0
        self.started = time.monotonic()
        self.samples = deque(maxlen=35)

    def progress(self, n=0, force=False):
        now = time.monotonic()
        if not force and now - self.last < 0.15:
            return
        self.last = now
        amount = self.done + n
        if self.samples and self.samples[-1][1] > amount:
            self.samples.clear()
        self.samples.append((now, amount))
        t, prior = self.samples[0]
        speed = (amount - prior) / (now - t) if now - t > 0.4 else 0
        self.event("progress", amount, self.total, now - self.started, speed)

    def transfer(self, a, b, src, dst, i):
        check(self.stop)
        a.require(src, i.identity())
        if b.info(dst):
            raise FileExistsError(dst)
        local_hash = None
        if i.folder:
            b.mkdir(dst)
            return

        def poll():
            item = b.info(dst)
            n = item.size if item else 0
            self.progress(min(i.size, n))
            return n

        if not a.adb and not b.adb:
            local_hash = hashlib.sha256()
            with open(src, "rb") as inp, open(dst, "xb") as out:
                while chunk := inp.read(1024 * 1024):
                    check(self.stop)
                    out.write(chunk)
                    local_hash.update(chunk)
                    self.progress(out.tell())
                out.flush()
                os.fsync(out.fileno())
            shutil.copystat(src, dst, follow_symlinks=False)
        elif a.adb and b.adb:
            if a.serial != b.serial:
                raise ValueError("Device changed")
            a.adb.shell(
                f"cp -n {q(src)} {q(dst)}", stop=self.stop, timeout=180, poll=poll
            )
        else:
            (a.adb or b.adb).run(
                ["pull" if a.adb else "push", src, dst],
                stop=self.stop,
                timeout=180,
                poll=poll,
            )
        check(self.stop)
        expected = local_hash.hexdigest() if local_hash else a.digest(src, self.stop)
        if b.require(dst).size != i.size or expected != b.digest(dst, self.stop):
            raise OSError("Size or SHA-256 verification failed: " + src)
        a.require(src, i.identity())
        self.done += i.size
        self.progress()

    def execute(self, job, tree, index):
        a, b, src, dest = job.source, job.target, job.path, job.destination
        if b.directory(dest) != dest:
            raise ValueError("Destination changed")
        parent_info = b.info(dest)
        if (
            not parent_info
            or not parent_info.folder
            or (
                job.destination_id
                and job.destination_id != (parent_info.dev, parent_info.ino)
            )
        ):
            raise ValueError("Destination changed. Refresh first.")
        target = b.child(dest, a.path.basename(src))
        same = a.role == b.role
        if same and tree[()].folder:
            try:
                inside = a.path.commonpath([src, dest]) == src
            except ValueError:
                inside = False
            if inside:
                raise ValueError("Cannot copy a directory inside itself")
            parent = dest
            while True:
                item = b.info(parent)
                if item and (item.dev, item.ino) == (tree[()].dev, tree[()].ino):
                    raise ValueError("Recursive destination")
                if b.path.dirname(parent) == parent:
                    break
                parent = b.path.dirname(parent)
                if b.adb and not any(
                    parent == r or parent.startswith(r + "/") for r in b.roots
                ):
                    break
        existing = b.info(target)
        if existing:
            identical = same and (existing.dev, existing.ino) == (
                tree[()].dev,
                tree[()].ino,
            )
            if same and existing.folder:
                parent = a.path.dirname(src)
                while parent and (
                    not a.adb
                    or any(parent == r or parent.startswith(r + "/") for r in a.roots)
                ):
                    item = a.info(parent)
                    if item and (item.dev, item.ino) == (existing.dev, existing.ino):
                        identical = True
                        break
                    if a.path.dirname(parent) == parent:
                        break
                    parent = a.path.dirname(parent)
            if existing.folder and tree[()].folder and not identical:
                # Merge matching folders, keeping destination-only files intact.
                b.require(target, existing.identity())
                children = {}
                for rel, info in tree.items():
                    if rel:
                        children.setdefault(rel[0], {})[rel[1:]] = info
                before = self.skipped
                copied = False
                for name, subtree in children.items():
                    check(self.stop)
                    child = Job(
                        a, b, a.child(src, name), target, subtree[()].identity(),
                        (existing.dev, existing.ino),
                    )
                    status = self.execute(child, subtree, index)
                    if status != "Skipped":
                        copied = True
                skipped = self.skipped - before
                if walk(a, src, job.identity, self.stop) != tree:
                    raise OSError("Source changed during transfer")
                if skipped and not copied:
                    return "Skipped"
                return f"Completed · skipped {skipped}" if skipped else "Completed"
            action = self.ask(target, existing.folder, identical)
            if action == "skip":
                self.skipped += 1
                return "Skipped"
            if action == "both":
                target = alternate(b, target, tree[()].folder)
                existing = None
            elif action != "overwrite" or identical:
                raise Cancelled("Cancelled")
            else:
                b.require(target, existing.identity())
        for rel in tree:
            for name in rel:
                validate(name, False if b.adb else None)
        if b.free(dest) < sum(x.size for x in tree.values() if not x.folder):
            raise OSError("Insufficient free space")
        check(self.stop)
        stage = Stage(b, dest, tree, self.journal)
        stage.create()
        try:
            for rel, i in tree.items():
                path = a.path.join(src, *rel)
                output = b.path.join(stage.payload, *rel)
                key = (index, rel)
                self.event("row", key, path, "Active")
                self.event("file", path, b.path.join(target, *rel), a.role, b.role)
                self.transfer(a, b, path, output, i)
                self.event("row", key, path, "Staged")
            if walk(a, src, job.identity, self.stop) != tree:
                raise OSError("Source changed during transfer")
            staged = walk(b, stage.payload, stop=self.stop)
            if set(staged) != set(tree) or any(
                x.folder != staged[r].folder
                or (not x.folder and x.size != staged[r].size)
                for r, x in tree.items()
            ):
                raise OSError("Staged directory differs from source")
            check(self.stop)
            # Preserve the previous version outside temporary storage. Recovery
            # never deletes user originals, even if the program stops here.
            backup = None
            if existing:
                backup = alternate(b, target, existing.folder, "previous ")
                b.require(target, existing.identity())
                b.move(target, backup)
                log("Previous version saved at " + backup)
            try:
                b.move(stage.payload, target)
            except Exception:
                if backup and not b.info(target):
                    b.move(backup, target)
                raise
            return (
                "Completed"
                if not backup
                else "Completed · previous version at " + backup
            )
        finally:
            try:
                stage.clean()
            except Exception as exc:  # noqa: BLE001 - report errors at worker and job boundaries
                log(exc)
                self.event("warning", f"Cleanup pending at {stage.root}: {exc}")

    def run(self, jobs):
        pending = []
        for idx, job in enumerate(jobs):
            check(self.stop)
            try:
                tree = walk(job.source, job.path, job.identity, self.stop)
                self.total += sum(i.size for i in tree.values() if not i.folder)
                pending.append((idx, job, tree))
                self.event("plan", idx, job.path, tuple(tree), job.source.role)
            except Cancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - report errors at worker and job boundaries
                self.event("row", (idx, ()), job.path, "Failed · " + str(exc))
        self.started = time.monotonic()
        self.progress(force=True)
        for idx, job, tree in pending:
            check(self.stop)
            start = self.done
            try:
                status = self.execute(job, tree, idx)
            except Cancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - report errors at worker and job boundaries
                status = "Failed · " + str(exc)
                log(status)
            # A merged folder can have both committed and skipped files.
            planned = sum(i.size for i in tree.values() if not i.folder)
            self.total -= planned - (self.done - start)
            self.event("result", idx, status)
            self.progress(force=True)


class TransferWorker(QObject):
    event = Signal(object)
    finished = Signal()

    def __init__(self, jobs, journal):
        super().__init__()
        self.jobs = jobs
        self.journal = journal
        self.stop = threading.Event()
        self.reply = threading.Event()
        self.policy = None

    def cancel(self):
        self.stop.set()

    def ask(self, path, folder, identical):
        if self.policy and not (identical and self.policy == "overwrite"):
            return self.policy
        self.reply.clear()
        self.event.emit(("conflict", path, folder, identical))
        while not self.reply.wait(0.1):
            check(self.stop)
        check(self.stop)
        return self.choice

    @Slot()
    def run(self):
        try:
            Engine(
                self.journal, self.stop, lambda *a: self.event.emit(a), self.ask
            ).run(self.jobs)
        except Cancelled:
            self.stop.set()
        except Exception as exc:  # noqa: BLE001 - report errors at worker and job boundaries
            self.event.emit(("warning", str(exc)))
        finally:
            self.finished.emit()


class ElidedLabel(QLabel):
    """Single-line label that elides the middle of long text (paths)."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setTextFormat(Qt.PlainText)
        self.setText(text)

    def setText(self, text: str):
        self._full = text
        self.setToolTip(escape(text))
        self._apply()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply()

    def _apply(self):
        width = max(20, self.contentsRect().width())
        elided = self.fontMetrics().elidedText(self._full, Qt.ElideMiddle, width)
        QLabel.setText(self, elided)


# ---------------------------------------------------------------------------
# Toggle switches
# ---------------------------------------------------------------------------
def mix_color(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
    )


class ToggleSwitch(QAbstractButton):
    """Material-style on/off switch with an animated knob."""

    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self._knob = 1.0 if checked else 0.0
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(52, 32)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, on):
        self._anim.stop()
        self._anim.setStartValue(self._knob)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def _get_knob(self):
        return self._knob

    def _set_knob(self, value):
        self._knob = value
        self.update()

    knob = Property(float, _get_knob, _set_knob)

    def sizeHint(self):
        return QSize(52, 32)

    def paintEvent(self, event):
        t = self._knob
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.4)
        accent = QColor("#A8C7FA")
        track = QRectF(2, 4, 48, 24)
        p.setPen(QPen(mix_color(QColor("#8E918F"), accent, t), 2))
        p.setBrush(mix_color(QColor("#131314"), accent, t))
        p.drawRoundedRect(track.adjusted(1, 1, -1, -1), 11, 11)
        radius = 8 + 2 * t
        cx = 14 + 24 * t
        p.setPen(Qt.NoPen)
        p.setBrush(mix_color(QColor("#8E918F"), QColor("#062E6F"), t))
        p.drawEllipse(QRectF(cx - radius, 16 - radius, radius * 2, radius * 2))
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(accent, 1.5))
            p.drawRoundedRect(QRectF(0.75, 2.75, 50.5, 26.5), 13, 13)
        p.end()


class LabeledToggle(QWidget):
    """A ToggleSwitch with a text label; behaves like a checkbox."""

    toggled = Signal(bool)

    def __init__(self, text, checked=False, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(14)
        self.switch = ToggleSwitch(checked)
        self.label = QLabel(text)
        self.label.setObjectName("DialogBody")
        self.label.setTextFormat(Qt.PlainText)
        self.label.setWordWrap(True)
        self.label.setCursor(Qt.PointingHandCursor)
        self.label.mousePressEvent = lambda event: self.switch.toggle()
        lay.addWidget(self.switch)
        lay.addWidget(self.label, 1)
        self.switch.toggled.connect(self.toggled)

    def isChecked(self):
        return self.switch.isChecked()

    def setChecked(self, on):
        self.switch.setChecked(on)


# ---------------------------------------------------------------------------
# Notifications (toasts)
# ---------------------------------------------------------------------------
# (id, title, description) - shown in Settings, and used as the `category`
# argument of MainWindow.notify().
NOTIFICATION_CATEGORIES = (
    ("transfers", "Transfers", "Transfers that complete, fail or are cancelled."),
    (
        "busy",
        "Device busy",
        "When an action is blocked because a transfer or operation is still running.",
    ),
    ("files", "File actions", "Copy, rename, new folder and delete results."),
    ("device", "Device connection", "When an Android device connects or disconnects."),
    ("folders", "Folder errors", "When a folder cannot be opened or listed."),
    ("cleanup", "Cleanup", "Results of interrupted transfer cleanup."),
)

TOAST_COLORS = {
    "success": "#81C995",
    "error": "#F28B82",
    "warning": "#FDD663",
    "info": "#A8C7FA",
}
TOAST_SECONDS = {"success": 4, "info": 4, "warning": 6, "error": 8}


class Toast(QFrame):
    """Small pop-up message that closes itself and has a close button."""

    closed = Signal(object)
    WIDTH = 380

    def __init__(self, parent, kind, message):
        super().__init__(parent)
        self.kind = kind if kind in TOAST_COLORS else "info"
        self.message = message
        self._done = False
        self.setObjectName("Toast")
        self.setProperty("kind", self.kind)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(self.WIDTH)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 8, 12)
        lay.setSpacing(12)
        icon = QLabel()
        icon.setPixmap(make_action_icon(self.kind, TOAST_COLORS[self.kind]).pixmap(20, 20))
        icon.setFixedSize(22, 22)
        text = QLabel(message)
        text.setObjectName("ToastText")
        text.setTextFormat(Qt.PlainText)
        text.setWordWrap(True)
        close = QPushButton(make_action_icon("close", "#C4C7C5"), "")
        close.setObjectName("ToastClose")
        close.setIconSize(QSize(16, 16))
        close.setFixedSize(28, 28)
        close.setToolTip("Dismiss")
        close.setCursor(Qt.PointingHandCursor)
        close.setFocusPolicy(Qt.TabFocus)
        close.clicked.connect(self.dismiss)
        lay.addWidget(icon, 0, Qt.AlignTop)
        lay.addWidget(text, 1, Qt.AlignVCenter)
        lay.addWidget(close, 0, Qt.AlignTop)
        self.setFixedHeight(max(54, lay.totalHeightForWidth(self.WIDTH)))
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.dismiss)
        self.restart()

    def restart(self, seconds=None):
        self.timer.start(int((seconds or TOAST_SECONDS[self.kind]) * 1000))

    def dismiss(self, *_):
        if self._done:
            return
        self._done = True
        self.timer.stop()
        self.hide()
        self.closed.emit(self)
        self.deleteLater()

    def enterEvent(self, event):
        self.timer.stop()  # keep it while the mouse is over it
        super().enterEvent(event)

    def leaveEvent(self, event):
        if not self._done:
            self.restart(1.5)
        super().leaveEvent(event)


def tab_focus_buttons(widget):
    """Buttons take keyboard focus only via Tab, so a mouse click does not
    leave a permanent focus outline on them."""
    for button in widget.findChildren(QPushButton):
        button.setFocusPolicy(Qt.TabFocus)


# ---------------------------------------------------------------------------
# Icons
# ---------------------------------------------------------------------------
class IconFactory:
    def __init__(self):
        self._cache: dict[str, QIcon] = {}

    @staticmethod
    def _classify(name: str, is_dir: bool) -> str:
        if is_dir:
            return "folder"
        ext = Path(name).suffix.lower()
        if ext in {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v"}:
            return "video"
        if ext in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".heic"}:
            return "image"
        if ext in {".pdf", ".doc", ".docx", ".txt", ".md", ".pptx", ".xlsx", ".csv"}:
            return "doc"
        if ext in {".zip", ".rar", ".7z", ".tar", ".gz", ".dmg", ".iso", ".apk"}:
            return "archive"
        if ext in {
            ".py",
            ".js",
            ".ts",
            ".tsx",
            ".jsx",
            ".json",
            ".html",
            ".css",
            ".c",
            ".cpp",
            ".java",
            ".sh",
            ".ipynb",
            ".twbx",
            ".pbix",
        }:
            return "code"
        return "file"

    def get_icon(self, name: str, is_dir: bool) -> QIcon:
        kind = self._classify(name, is_dir)
        if kind in self._cache:
            return self._cache[kind]

        pixmap = hidpi_pixmap(64, 64)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing, True)

        if kind == "folder":
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#667B99"))
            painter.drawRoundedRect(QRectF(8, 13, 24, 12), 4, 4)
            painter.setBrush(QColor("#8AB4F8"))
            painter.drawRoundedRect(QRectF(7, 19, 50, 34), 6, 6)
        else:
            accent_map = {
                "video": QColor("#C58AF9"),
                "image": QColor("#81C995"),
                "doc": QColor("#F28B82"),
                "archive": QColor("#FDD663"),
                "code": QColor("#A8BBD7"),
                "file": QColor("#9AA0A6"),
            }
            accent = accent_map.get(kind, QColor("#9AA0A6"))

            painter.setPen(QPen(QColor("#3C4043"), 1.5))
            painter.setBrush(QColor("#2A2D31"))
            painter.drawRoundedRect(QRectF(13, 8, 38, 48), 6, 6)

            painter.setPen(Qt.NoPen)
            painter.setBrush(accent)
            painter.drawRoundedRect(QRectF(17, 13, 30, 6), 3, 3)

            painter.setPen(QPen(accent, 2.0, Qt.SolidLine, Qt.RoundCap))
            if kind == "video":
                painter.drawLine(26, 31, 40, 38)
                painter.drawLine(26, 45, 40, 38)
                painter.drawLine(26, 31, 26, 45)
            elif kind == "image":
                painter.drawEllipse(QRectF(21, 29, 7, 7))
                painter.drawLine(20, 46, 31, 36)
                painter.drawLine(31, 36, 43, 46)
            elif kind == "code":
                painter.drawLine(25, 32, 20, 38)
                painter.drawLine(20, 38, 25, 44)
                painter.drawLine(39, 32, 44, 38)
                painter.drawLine(44, 38, 39, 44)
            elif kind == "archive":
                painter.drawLine(32, 26, 32, 47)
                painter.drawLine(27, 33, 37, 33)
                painter.drawLine(27, 40, 37, 40)
            else:
                painter.drawLine(21, 31, 42, 31)
                painter.drawLine(21, 38, 42, 38)
                painter.drawLine(21, 45, 35, 45)

        painter.end()
        icon = QIcon(pixmap)
        self._cache[kind] = icon
        return icon


def make_action_icon(kind: str, color_hex: str = "#C4C7C5") -> QIcon:
    pm = hidpi_pixmap(18, 18)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(QPen(QColor(color_hex), 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)

    if kind == "forward":
        p.drawLine(4, 9, 14, 9)
        p.drawLine(9, 4, 14, 9)
        p.drawLine(9, 14, 14, 9)
    elif kind == "parent":
        p.drawLine(9, 15, 9, 3)
        p.drawLine(4, 8, 9, 3)
        p.drawLine(14, 8, 9, 3)
    elif kind == "terminal":
        p.drawLine(2, 4, 7, 9)
        p.drawLine(7, 9, 2, 14)
        p.drawLine(9, 14, 16, 14)
    elif kind == "refresh":
        p.drawArc(QRectF(3, 3, 12, 12), 40 * 16, 270 * 16)
        p.drawLine(14, 4, 15, 8)
        p.drawLine(15, 8, 11, 8)
    elif kind == "copy":
        p.drawRoundedRect(QRectF(6, 6, 9, 9), 2, 2)
        p.drawRoundedRect(QRectF(3, 3, 9, 9), 2, 2)
    elif kind == "paste":
        p.drawRoundedRect(QRectF(4, 4, 10, 12), 2, 2)
        p.drawLine(6, 2, 12, 2)
    elif kind == "up":
        p.drawLine(14, 9, 4, 9)
        p.drawLine(9, 4, 4, 9)
        p.drawLine(9, 14, 4, 9)
    elif kind == "search":
        p.drawEllipse(QRectF(3, 3, 9, 9))
        p.drawLine(11, 11, 15, 15)
    elif kind == "down":
        p.drawLine(4, 6, 9, 11)
        p.drawLine(9, 11, 14, 6)
    elif kind == "phone":
        p.drawRoundedRect(QRectF(5, 2, 8, 14), 2, 2)
        p.drawPoint(9, 13)
    elif kind == "storage":
        p.drawRoundedRect(QRectF(3, 4, 12, 10), 2, 2)
        p.drawLine(5, 10, 13, 10)
        p.drawPoint(12, 12)
    elif kind == "warning":
        p.drawLine(9, 2, 2, 15)
        p.drawLine(2, 15, 16, 15)
        p.drawLine(16, 15, 9, 2)
        p.drawLine(9, 6, 9, 10)
        p.drawPoint(9, 13)
    elif kind == "rename":
        p.drawLine(4, 14, 13, 5)
        p.drawLine(11, 3, 15, 7)
        p.drawLine(3, 15, 7, 14)
    elif kind == "delete":
        p.drawLine(3, 5, 15, 5)
        p.drawLine(7, 3, 11, 3)
        p.drawRoundedRect(QRectF(5, 6, 8, 10), 1, 1)
        p.drawLine(9, 8, 9, 13)
    elif kind == "info":
        p.drawEllipse(QRectF(2, 2, 14, 14))
        p.drawPoint(9, 5)
        p.drawLine(9, 8, 9, 12)
    elif kind == "select":
        p.drawRoundedRect(QRectF(3, 3, 12, 12), 2, 2)
        p.drawLine(6, 9, 8, 11)
        p.drawLine(8, 11, 13, 6)
    elif kind == "home":
        p.drawLine(3, 9, 9, 3)
        p.drawLine(9, 3, 15, 9)
        p.drawRect(QRectF(5, 9, 8, 6))
    elif kind == "close":
        p.drawLine(4, 4, 14, 14)
        p.drawLine(14, 4, 4, 14)
    elif kind == "success":
        p.drawEllipse(QRectF(2, 2, 14, 14))
        p.drawLine(5, 9, 8, 12)
        p.drawLine(8, 12, 13, 6)
    elif kind == "error":
        p.drawEllipse(QRectF(2, 2, 14, 14))
        p.drawLine(6, 6, 12, 12)
        p.drawLine(12, 6, 6, 12)
    elif kind == "newfolder":
        p.drawRoundedRect(QRectF(2, 4, 14, 10), 2, 2)
        p.drawLine(9, 7, 9, 11)
        p.drawLine(7, 9, 11, 9)
    elif kind == "settings":
        p.translate(9, 9)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color_hex))
        gear = QPainterPath()
        for _ in range(6):
            tooth = QPainterPath()
            tooth.moveTo(-3.4, -5.9)
            tooth.lineTo(-2.3, -6.4)
            tooth.lineTo(-1.9, -8.7)
            tooth.lineTo(1.9, -8.7)
            tooth.lineTo(2.3, -6.4)
            tooth.lineTo(3.4, -5.9)
            gear.connectPath(p.transform().map(tooth))
            p.rotate(60)
        gear.closeSubpath()
        gear.addEllipse(QRectF(6, 6, 6, 6))
        p.resetTransform()
        p.drawPath(gear)

    p.end()
    return QIcon(pm)


# ---------------------------------------------------------------------------
# ADB


class _Backdrop(QFrame):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._focus_before = None
        self.setObjectName("ModalBackdrop")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.hide()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(32, 32, 32, 32)
        outer.setAlignment(Qt.AlignCenter)

        self.card = QFrame()
        self.card.setObjectName("DialogCard")
        self.card.setFixedWidth(520)
        self.card_layout = QVBoxLayout(self.card)
        self.card_layout.setContentsMargins(28, 26, 28, 20)
        self.card_layout.setSpacing(14)
        self.card.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Maximum)
        outer.addWidget(self.card, 0, Qt.AlignCenter)

    def present(self):
        if not self.isVisible():
            self._focus_before = QApplication.focusWidget()
        parent = self.parentWidget()
        if parent:
            self.setGeometry(parent.rect())
        tab_focus_buttons(self)
        self.show()
        self.raise_()
        self.setFocus()
        host = self.window()
        if hasattr(host, "raise_toasts"):
            host.raise_toasts()  # keep notifications above dialogs

    def hideEvent(self, event):
        super().hideEvent(event)
        widget, self._focus_before = self._focus_before, None
        restore_focus(widget)

    @staticmethod
    def make_route_row(caption: str) -> tuple[QVBoxLayout, QLabel, ElidedLabel]:
        col = QVBoxLayout()
        col.setSpacing(2)
        cap = QLabel(caption)
        cap.setObjectName("Overline")
        name = QLabel("—")
        name.setObjectName("RouteName")
        path = ElidedLabel("—")
        path.setObjectName("MonoPath")
        col.addWidget(cap)
        col.addWidget(name)
        col.addWidget(path)
        return col, name, path


class InlineDialog(_Backdrop):
    def __init__(self, parent, title, message="", width=520):
        super().__init__(parent)
        self.card.setFixedWidth(min(width, max(320, parent.width() - 64)))
        self.result = False
        self.loop = QEventLoop(self)
        if title:
            heading = QLabel(title)
            heading.setObjectName("DialogTitle")
            self.card_layout.addWidget(heading)
        if message:
            label = QLabel(message)
            label.setObjectName("DialogBody")
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            self.card_layout.addWidget(label)

    def buttons(self, action="Close", cancel=False, danger=False):
        row = QHBoxLayout()
        row.addStretch()
        if cancel:
            btn = QPushButton("Cancel")
            btn.setObjectName("TextBtn")
            btn.clicked.connect(lambda: self.finish(False))
            row.addWidget(btn)
        btn = QPushButton(action)
        btn.setObjectName("DangerBtn" if danger else "PrimaryBtn")
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(lambda: self.finish(True))
        row.addWidget(btn)
        self.card_layout.addLayout(row)

    def finish(self, accepted=False):
        self.result = accepted
        self.hide()
        self.loop.quit()

    def run(self, focus=None):
        self.present()
        if focus is not None:
            focus.setFocus()
        self.loop.exec()
        self.deleteLater()
        return self.result

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.finish(False)
        else:
            super().keyPressEvent(event)


class FloatingMenu(QFrame):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("MenuLayer")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setGeometry(parent.rect())
        self.card = QFrame(self)
        self.card.setObjectName("FloatingMenu")
        self.layout_ = QVBoxLayout(self.card)
        self.layout_.setContentsMargins(7, 7, 7, 7)
        self.layout_.setSpacing(3)
        self.loop = QEventLoop(self)
        self.chosen = None
        self.setFocusPolicy(Qt.StrongFocus)
        self.hide()

    def addAction(self, label):
        button = QPushButton(label)
        button.setObjectName("MenuDanger" if label == "Delete" else "MenuItem")
        kind = {
            "Copy": "copy",
            "Paste": "paste",
            "Rename": "rename",
            "Delete": "delete",
            "Details": "info",
            "Select all": "select",
        }.get(label, "down")
        button.setIcon(
            make_action_icon(kind, "#F2B8B5" if label == "Delete" else "#C4C7C5")
        )
        button.setIconSize(QSize(18, 18))
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(lambda: self.finish(button))
        self.layout_.addWidget(button)
        return button

    def addChoice(self, label, active, kind=None):
        button = QPushButton()
        button.setObjectName("MenuItem")
        button.setAccessibleName(label + (" (selected)" if active else ""))
        button.setCursor(Qt.PointingHandCursor)
        row = QHBoxLayout(button)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(10)
        if kind:
            icon = QLabel()
            icon.setPixmap(make_action_icon(kind).pixmap(18, 18))
            icon.setAttribute(Qt.WA_TransparentForMouseEvents)
            row.addWidget(icon)
        text = QLabel(label)
        text.setTextFormat(Qt.PlainText)
        text.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(text, 1)
        check = QLabel("✓" if active else "")
        check.setObjectName("MenuCheck")
        check.setFixedWidth(20)
        check.setAlignment(Qt.AlignCenter)
        check.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(check)
        button.setMinimumHeight(42)
        button.clicked.connect(lambda: self.finish(button))
        self.layout_.addWidget(button)
        return button

    def addSeparator(self):
        line = QFrame()
        line.setObjectName("Divider")
        self.layout_.addWidget(line)

    def exec(self, global_point):
        before = QApplication.focusWidget()
        self.card.setMinimumWidth(270)
        self.card.adjustSize()
        point = self.mapFromGlobal(global_point)
        self.card.move(
            max(4, min(point.x(), self.width() - self.card.width() - 4)),
            max(4, min(point.y(), self.height() - self.card.height() - 4)),
        )
        tab_focus_buttons(self.card)
        self.show()
        self.raise_()
        self.setFocus()
        self.loop.exec()
        self.deleteLater()
        restore_focus(before)
        return self.chosen

    def finish(self, chosen=None):
        self.chosen = chosen
        self.hide()
        self.loop.quit()

    def mousePressEvent(self, event):
        if not self.card.geometry().contains(event.position().toPoint()):
            self.finish()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.finish()
        else:
            super().keyPressEvent(event)


class TransferConfirmOverlay(_Backdrop):
    confirmed = Signal()
    declined = Signal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        lay = self.card_layout

        self.lbl_title = QLabel("Transfer files?")
        self.lbl_title.setObjectName("DialogTitle")
        lay.addWidget(self.lbl_title)

        self.lbl_body = QLabel()
        self.lbl_body.setObjectName("DialogBody")
        self.lbl_body.setTextFormat(Qt.RichText)
        self.lbl_body.setWordWrap(True)
        lay.addWidget(self.lbl_body)

        route = QFrame()
        route.setObjectName("RouteBox")
        route_lay = QVBoxLayout(route)
        route_lay.setContentsMargins(18, 18, 18, 16)
        route_lay.setSpacing(12)

        from_col, self.lbl_from_name, self.lbl_from_path = self.make_route_row("FROM")
        to_col, self.lbl_to_name, self.lbl_to_path = self.make_route_row("TO")
        divider = QFrame()
        divider.setObjectName("Divider")

        route_lay.addLayout(from_col)
        route_lay.addWidget(divider)
        route_lay.addLayout(to_col)
        lay.addWidget(route)

        self.lbl_items_hdr = QLabel("Items")
        self.lbl_items_hdr.setObjectName("Overline")
        self.lbl_items = QLabel()
        self.lbl_items.setObjectName("ItemsLabel")
        self.lbl_items.setTextFormat(Qt.PlainText)
        self.lbl_items.setWordWrap(True)
        lay.addWidget(self.lbl_items_hdr)
        lay.addWidget(self.lbl_items)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 8, 0, 0)
        btn_row.addStretch()
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setObjectName("TextBtn")
        self.btn_ok = QPushButton("OK")
        self.btn_ok.setObjectName("PrimaryBtn")
        self.btn_ok.setMinimumWidth(88)
        for b in (self.btn_cancel, self.btn_ok):
            b.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.clicked.connect(self._decline)
        self.btn_ok.clicked.connect(self._confirm)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_ok)
        lay.addLayout(btn_row)

    def ask(
        self,
        from_label: str,
        to_label: str,
        from_path: str,
        to_path: str,
        names: list[str],
    ):
        self.lbl_body.setText(
            f"Transfer these items from <b>{escape(from_label)}</b> to <b>{escape(to_label)}</b>?"
        )
        self.lbl_from_name.setText(from_label)
        self.lbl_from_path.setText(from_path)
        self.lbl_to_name.setText(to_label)
        self.lbl_to_path.setText(to_path)

        shown = names[:6]
        text = "\n".join(f"•  {n}" for n in shown)
        if len(names) > len(shown):
            text += f"\n+ {len(names) - len(shown)} more"
        self.lbl_items_hdr.setText(f"ITEMS  ·  {len(names)}")
        self.lbl_items.setText(text)
        self.present()

    def _confirm(self):
        self.hide()
        self.confirmed.emit()

    def _decline(self):
        self.hide()
        self.declined.emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._confirm()
        elif event.key() == Qt.Key_Escape:
            self._decline()
        else:
            super().keyPressEvent(event)


class TransferProgressOverlay(_Backdrop):
    cancel_requested = Signal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        lay = self.card_layout

        self.lbl_title = QLabel("Transferring…")
        self.lbl_title.setObjectName("DialogTitle")
        title_row = QHBoxLayout()
        title_row.addWidget(self.lbl_title, 1)
        self.btn_minimize = QPushButton("−")
        self.btn_minimize.setObjectName("IconBtn")
        self.btn_minimize.setFixedSize(36, 36)
        self.btn_minimize.setToolTip("Minimize to transfer bar")
        self.btn_minimize.clicked.connect(self.hide)
        title_row.addWidget(self.btn_minimize)
        lay.addLayout(title_row)

        self.tabs = QTabBar()
        self.tabs.addTab("Overview")
        self.tabs.addTab("Queue")
        lay.addWidget(self.tabs)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack)
        overview = QWidget()
        self.stack.addWidget(overview)
        self.queue = QTreeWidget()
        self.queue.setHeaderLabels(["File or folder", "Status"])
        self.queue.setRootIsDecorated(False)
        self.queue.setUniformRowHeights(True)
        self.queue.setColumnWidth(0, 325)
        self.stack.addWidget(self.queue)
        self.tabs.currentChanged.connect(self.stack.setCurrentIndex)
        lay = QVBoxLayout(overview)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.lbl_header = QLabel("")
        self.lbl_header.setObjectName("MutedLabel")
        lay.addWidget(self.lbl_header)

        self.lbl_file = ElidedLabel("—")
        self.lbl_file.setObjectName("FileName")
        lay.addWidget(self.lbl_file)

        self.card.setFixedWidth(620)
        route = QFrame()
        route.setObjectName("RouteBox")
        route_lay = QHBoxLayout(route)
        route_lay.setContentsMargins(16, 16, 16, 16)
        route_lay.setSpacing(16)
        for side in ("from", "to"):
            if side == "to":
                arrow = QLabel("→")
                arrow.setObjectName("RouteArrow")
                route_lay.addWidget(arrow, 0, Qt.AlignCenter)
            col = QVBoxLayout()
            cap = QLabel(side.upper())
            cap.setObjectName("Overline")
            device = QLabel("—")
            device.setObjectName("RouteName")
            path = ElidedLabel("—")
            path.setObjectName("MonoPath")
            setattr(self, f"lbl_{side}_device", device)
            setattr(self, f"lbl_{side}_path", path)
            for widget in (cap, device, path):
                col.addWidget(widget)
            route_lay.addLayout(col, 1)
        lay.addWidget(route)

        metrics = QFrame()
        metrics.setObjectName("RouteBox")
        metrics_layout = QVBoxLayout(metrics)
        metrics_layout.setContentsMargins(20, 18, 20, 18)
        metrics_layout.setSpacing(14)
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(18)
        self.metric_values = []
        for i, caption in enumerate(
            ("Transfer progress", "Transfer speed", "Elapsed time", "Remaining time")
        ):
            col = QVBoxLayout()
            col.setSpacing(5)
            label = QLabel(caption)
            label.setObjectName("MetricCaption")
            value = QLabel("—")
            value.setObjectName("MetricPrimary" if i == 0 else "MetricValue")
            col.addWidget(label)
            col.addWidget(value)
            grid.addLayout(col, i // 2, i % 2)
            self.metric_values.append(value)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        metrics_layout.addLayout(grid)
        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("BigProgress")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setRange(0, 100)
        metrics_layout.addWidget(self.progress_bar)
        self.lbl_bytes = QLabel("Waiting for transfer…")
        self.lbl_bytes.setObjectName("MetricCaption")
        metrics_layout.addWidget(self.lbl_bytes)
        lay.addWidget(metrics)
        self.lbl_status = QLabel("Preparing…")
        self.lbl_status.setObjectName("MutedLabel")
        self.lbl_status.setWordWrap(True)
        lay.addWidget(self.lbl_status)

        self.lbl_result = QLabel("")
        self.lbl_result.setObjectName("ResultLabel")
        self.lbl_result.setWordWrap(True)
        self.lbl_result.setTextFormat(Qt.PlainText)
        self.lbl_result.hide()
        lay.addWidget(self.lbl_result)
        lay = self.card_layout

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 8, 0, 0)
        btn_row.addStretch()
        self.btn_cancel = QPushButton("Cancel transfer")
        self.btn_cancel.setObjectName("DangerTextBtn")
        self.btn_done = QPushButton("Done")
        self.btn_done.setObjectName("PrimaryBtn")
        self.btn_done.setMinimumWidth(88)
        for b in (self.btn_cancel, self.btn_done):
            b.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.clicked.connect(self._on_cancel)
        self.btn_done.clicked.connect(self.hide)
        self.btn_settings = QPushButton(
            make_action_icon("settings", "#E3E3E3"), " Settings"
        )
        self.btn_settings.setObjectName("TextBtn")
        self.btn_settings.setCursor(Qt.PointingHandCursor)
        btn_row.insertWidget(0, self.btn_settings)
        btn_row.addWidget(self.btn_cancel)
        self.retry = QPushButton("Retry failed")
        self.retry.setObjectName("OutlinedBtn")
        self.retry.hide()
        btn_row.addWidget(self.retry)
        btn_row.addWidget(self.btn_done)
        lay.addLayout(btn_row)

    def begin(self):
        self.lbl_title.setText("Transferring…")
        self.lbl_header.setText("")
        self.lbl_from_device.setText("—")
        self.lbl_to_device.setText("—")
        self.reset_metrics()
        self.lbl_file.setText("—")
        self.lbl_from_path.setText("—")
        self.lbl_to_path.setText("—")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.lbl_status.setText("Preparing…")
        self.lbl_result.hide()
        self.lbl_result.setProperty("state", "")
        repolish(self.lbl_result)
        self.btn_settings.show()
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.show()
        self.btn_done.hide()
        self.present()

    def set_job(self, label: str, header: str, src: str, dst: str):
        self.lbl_header.setText(header)
        pushing = header.startswith("Computer")
        self.lbl_from_device.setText("This Computer" if pushing else "Android")
        self.lbl_to_device.setText("Android" if pushing else "This Computer")
        self.reset_metrics()
        self.lbl_file.setText(label)
        self.lbl_from_path.setText(src)
        self.lbl_to_path.setText(dst)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.lbl_status.setText("Transferring current item")

    def reset_metrics(self):
        for widget, value in zip(self.metric_values, ("0%", "—", "00:00", "—")):
            widget.setText(value)
        self.lbl_bytes.setText("Waiting for transfer…")

    def update_progress(self, pct: int, speed: float, data):
        done, total, elapsed, eta = data
        for widget, value in zip(
            self.metric_values,
            (
                f"{pct}%" if pct >= 0 else "—",
                f"{speed:.1f} MB/s",
                fmt_duration(elapsed),
                fmt_duration(eta),
            ),
        ):
            widget.setText(value)
        self.lbl_bytes.setText(
            f"{fmt_size(done)} of {fmt_size(total)} transferred"
            if total > 0
            else f"{fmt_size(done)} transferred"
        )
        if pct < 0:
            self.progress_bar.setRange(0, 0)  # indeterminate
        else:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(pct)

    def finish(
        self, title: str, summary: str, details: str, has_errors: bool, ok_all: bool
    ):
        self.lbl_title.setText(title)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100 if ok_all else self.progress_bar.value())
        if ok_all:
            self.metric_values[0].setText("100%")
            self.metric_values[3].setText("00:00")
        self.lbl_status.setText(summary)
        if details:
            self.lbl_result.setText(details)
            self.lbl_result.setProperty("state", "error" if has_errors else "")
            repolish(self.lbl_result)
            self.lbl_result.show()
        self.btn_settings.hide()
        self.btn_cancel.hide()
        self.btn_done.show()
        self.btn_done.setFocus()

    def _on_cancel(self):
        self.btn_cancel.setEnabled(False)
        self.lbl_status.setText("Cancelling and cleaning up…")
        self.cancel_requested.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.hide()
            return
        if self.btn_done.isVisible() and event.key() in (
            Qt.Key_Return,
            Qt.Key_Enter,
            Qt.Key_Escape,
        ):
            self.hide()
        else:
            super().keyPressEvent(event)


# ---------------------------------------------------------------------------
# File grid with bidirectional drag & drop
# ---------------------------------------------------------------------------
class IconGridPane(QListWidget):
    files_dropped = Signal(list, str)  # items, destination role
    activated = Signal(str)
    need_all = Signal()  # request that every page of the listing be loaded

    # Which drag sources this pane accepts
    _VALID_SOURCES: ClassVar = {
        "remote": {"local", "external_local"},
        "local": {"remote"},
    }

    def __init__(self, pane_role: str, parent=None):
        super().__init__(parent)
        self.pane_role = pane_role
        self._drag_ok = False
        self.loading = False
        self.select_pending = False
        self.total_rows = 0  # rows in the folder, loaded or not
        self.sort_mode = "date_desc"
        self.setObjectName("IconGrid")
        self.setFrameShape(QFrame.NoFrame)
        self.setViewMode(QListView.IconMode)
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)

        self.setIconSize(QSize(68, 68))
        self.setGridSize(QSize(112, 104))
        self.setSpacing(4)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.ElideRight)
        self.setUniformItemSizes(False)

        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setDropIndicatorShown(False)

        self.spinner = QTimer(self)
        self.spinner.setInterval(32)
        self.spinner.timeout.connect(self.viewport().update)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.spinner.isActive():
            return
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.viewport().rect().center())
        ring = QRectF(-15, -15, 30, 30)
        p.setPen(QPen(QColor("#394457"), 3))
        p.drawEllipse(ring)
        p.setPen(QPen(QColor("#A8C7FA"), 3, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(ring, -int(time.monotonic() * 360 % 360) * 16, 105 * 16)
        p.end()

    def set_loading(self, on, animate=True):
        # Keep the list enabled so Qt does not move focus to another pane.
        self.loading = on
        self.viewport().setEnabled(not on)
        if on and animate:
            self.spinner.start()
        else:
            self.spinner.stop()
        self.viewport().update()

    def select_visible(self):
        for i in range(self.count()):
            item = self.item(i)
            item.setSelected(not item.isHidden() and bool(item.data(Qt.UserRole)))

    def keyPressEvent(self, event):
        if self.loading:
            event.accept()
            return
        super().keyPressEvent(event)

    def apply_filter(self, query=None):
        query = self.search_edit.text().strip().casefold()
        total = visible = 0
        for i in range(self.count()):
            item = self.item(i)
            meta = item.data(Qt.UserRole)
            if not meta:
                continue
            total += 1
            match = query in meta["name"].casefold()
            if not match:
                item.setSelected(False)
            item.setHidden(not match)
            visible += int(match)
        total = max(total, self.total_rows)
        self.count_label.setText(
            f"{visible} of {total} items" if query else f"{total} items"
        )

    def selectAll(self):
        # Select-all must cover pages that have not been shown yet.
        if not self.loading:
            self.need_all.emit()

    def apply_sort(self, mode=None):
        if mode is not None:
            self.sort_mode = mode
        items = [self.item(i) for i in range(self.count())]
        if any(not item.data(Qt.UserRole) for item in items):
            return
        selected = {item.data(Qt.UserRole)["path"] for item in self.selectedItems()}
        current = self.currentItem()
        current_path = current.data(Qt.UserRole)["path"] if current else None
        scroll = self.verticalScrollBar().value()
        by_date = self.sort_mode.startswith("date")
        reverse = self.sort_mode.endswith("desc")

        def key(item):
            meta = item.data(Qt.UserRole)
            return natural(meta["name"])

        ordered = []
        for is_dir in (True, False):
            group = [
                item for item in items if item.data(Qt.UserRole)["is_dir"] == is_dir
            ]
            group.sort(key=key, reverse=reverse if not by_date else False)
            if by_date:
                known = [
                    item
                    for item in group
                    if item.data(Qt.UserRole).get("modified") is not None
                ]
                unknown = [
                    item
                    for item in group
                    if item.data(Qt.UserRole).get("modified") is None
                ]
                known.sort(
                    key=lambda item: item.data(Qt.UserRole)["modified"], reverse=reverse
                )
                group = known + unknown
            ordered.extend(group)
        self.setUpdatesEnabled(False)
        try:
            while self.count():
                self.takeItem(0)
            for item in ordered:
                self.addItem(item)
                if item.data(Qt.UserRole)["path"] == current_path:
                    self.setCurrentItem(item, QItemSelectionModel.NoUpdate)
            for item in ordered:
                item.setSelected(item.data(Qt.UserRole)["path"] in selected)
            self.verticalScrollBar().setValue(scroll)
        finally:
            self.setUpdatesEnabled(True)
        self.apply_filter()

    # -- focus tracking ----------------------------------------------------
    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.activated.emit(self.pane_role)

    def mousePressEvent(self, event):
        self.activated.emit(self.pane_role)
        super().mousePressEvent(event)

    # -- drag source -------------------------------------------------------
    def startDrag(self, supportedActions):
        if self.loading or self.select_pending:
            return
        metas = [i.data(Qt.UserRole) for i in self.selectedItems() if not i.isHidden()]
        metas = [m for m in metas if m]
        if not metas:
            return

        payload = [
            {
                "source_role": self.pane_role,
                "serial": m.get("serial"),
                "identity": m.get("identity"),
                "token": TOKEN,
                "name": m["name"],
                "path": m["path"],
                "is_dir": bool(m["is_dir"]),
                "size": int(m["size"]),
            }
            for m in metas
        ]

        mime = QMimeData()
        mime.setData(DRAG_MIME, json.dumps(payload).encode("utf-8"))
        if self.pane_role == "local":
            mime.setUrls([QUrl.fromLocalFile(m["path"]) for m in metas])

        drag = QDrag(self)
        drag.setMimeData(mime)
        first_item = self.selectedItems()[0]
        drag.setPixmap(first_item.icon().pixmap(QSize(48, 48)))
        drag.setHotSpot(QPoint(24, 24))
        drag.exec(Qt.CopyAction, Qt.CopyAction)

    # -- drop target -------------------------------------------------------
    def _set_highlight(self, on: bool):
        if self.property("dragOver") == on:
            return
        self.setProperty("dragOver", on)
        repolish(self)

    def _can_accept(self, mime: QMimeData) -> bool:
        if self.loading or self.select_pending:
            return False
        items = parse_drop_mime(mime)
        if not items:
            return False
        valid = self._VALID_SOURCES[self.pane_role]
        return all(i["source_role"] in valid for i in items)

    def dragEnterEvent(self, event: QDragEnterEvent):
        self._drag_ok = self._can_accept(event.mimeData())
        if self._drag_ok:
            self._set_highlight(True)
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent):
        if self._drag_ok:
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._drag_ok = False
        self._set_highlight(False)
        event.accept()

    def dropEvent(self, event: QDropEvent):
        self._set_highlight(False)
        items = parse_drop_mime(event.mimeData())
        valid = self._VALID_SOURCES[self.pane_role]
        if self.loading or self.select_pending or not items or not all(i["source_role"] in valid for i in items):
            event.ignore()
            return
        event.setDropAction(Qt.CopyAction)
        event.accept()
        self._drag_ok = False
        self.files_dropped.emit(items, self.pane_role)


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
class ResizeHandle(QSplitterHandle):
    def paintEvent(self, event):
        if self.underMouse():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#A8C7FA"))
            painter.drawRoundedRect(
                QRectF(self.width() / 2 - 1.5, self.height() / 2 - 22, 3, 44), 1.5, 1.5
            )

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()


class PaneSplitter(QSplitter):
    def createHandle(self):
        return ResizeHandle(self.orientation(), self)


class ClickableTransferBar(QFrame):
    clicked = Signal()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)


class OperationSignals(QObject):
    finished = Signal(str, object, str)


class OperationTask(QRunnable):
    def __init__(self, work, key):
        self.key = key
        super().__init__()
        self.work = work
        self.signals = OperationSignals()

    def run(self):
        try:
            result = self.work()
        except Exception as exc:  # noqa: BLE001 - report errors at worker and job boundaries
            self.signals.finished.emit(self.key, None, str(exc) or type(exc).__name__)
        else:
            self.signals.finished.emit(self.key, result, "")


IMAGE_TYPES = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".gif",
    ".bmp",
    ".tif",
    ".tiff",
    ".heic",
    ".avif",
}


def thumbnail(path):
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode):
            return None
        return cached_thumbnail(path, info.st_mtime_ns, info.st_size, info.st_ino)
    except OSError:
        return None


@lru_cache(maxsize=192)
def cached_thumbnail(path, mtime, size_bytes, inode):
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    if not size.isValid() or size.width() * size.height() > 50000000:
        return None
    reader.setScaledSize(size.scaled(136, 136, Qt.KeepAspectRatio))
    image = reader.read()
    return None if image.isNull() else image


def cached_details(meta, role):
    name = meta["name"]
    is_dir = meta["is_dir"]
    modified = meta.get("modified")
    rows = [
        ("Name", name),
        ("Location", meta["path"]),
        ("Device", "This Computer" if role == "local" else "Android"),
        (
            "Type",
            "Folder"
            if is_dir
            else (
                Path(name).suffix.lstrip(".").upper() + " file"
                if Path(name).suffix
                else "File"
            ),
        ),
    ]
    if not is_dir:
        size = meta.get("size")
        rows.append(
            (
                "Size",
                f"{fmt_size(size)} ({size:,} bytes)"
                if size is not None
                else "Unavailable",
            )
        )
    rows.append(
        (
            "Modified",
            modified.strftime("%d %b %Y, %H:%M") if modified else "Unavailable",
        )
    )
    for key, label in (
        ("permissions", "Permissions"),
        ("owner", "Owner"),
        ("group", "Group"),
    ):
        if meta.get(key) is not None:
            rows.append((label, str(meta[key])))
    return rows


def remote_folder_id(fs, path):
    if fs.directory(path) != path:
        raise ValueError("Folder path changed")
    info = fs.info(path)
    if not info or not info.folder:
        raise OSError("Directory disappeared")
    return info.dev, info.ino


def remote_scan(fs, p, mode, hidden, count, previous=None):
    path = fs.directory(p)
    info = fs.info(path)
    if not info or not info.folder:
        raise OSError("Directory disappeared")
    directory_id = info.dev, info.ino
    order, known, folders = fs.index(path, mode, hidden)
    first = order if known is not None else order[:count]
    infos = known if known is not None else fs.stat_many(path, first, directory_id)
    rows = [infos[n].meta(fs.child(path, n), fs) for n in first if n in infos]
    if previous is not None:
        # Refresh the first page, then reload the previously fetched prefix
        # only if the folder changed. This keeps scroll/selection recoverable.
        first_names = set(first)
        same = (
            previous["dir_id"] == directory_id
            and previous["order"] == order
            and previous["folders"] == folders
            and [(m["name"], m["identity"], m["owner"], m["group"])
                 for m in previous["rows"] if m["name"] in first_names]
            == [(m["name"], m["identity"], m["owner"], m["group"]) for m in rows]
        )
        if same:
            if remote_folder_id(fs, path) != directory_id:
                raise ValueError("Folder changed during refresh")
            return {"unchanged": True}
        if known is None:
            end = min(len(order), max(count, previous["next"]))
            extra = order[len(first):end]
            infos.update(fs.stat_many(path, extra, directory_id))
            first = order[:end]
            rows = [infos[n].meta(fs.child(path, n), fs) for n in first if n in infos]
    if remote_folder_id(fs, path) != directory_id:
        raise ValueError("Folder changed during listing")
    return {
        "path": path, "order": order, "rows": rows, "next": len(first),
        "dir_id": directory_id, "folders": folders,
        "busy": False, "want_all": False, "select": False,
    }


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.toasts = []
        self._filling = False  # blocks re-entrant paging while items are added
        self.rows_cache = {}  # role -> loaded rows in display order
        self.remote_cache = OrderedDict()
        self.remote_cache_epoch = 0
        self.remote_listing = None
        self.offsets = {}  # role -> how many of those rows are shown
        self.setWindowTitle("ADB Studio")
        self.resize(1240, 780)

        self.icons = IconFactory()

        self.device_connected = False
        self.device_serial = ""
        self.sdcard_root = "/storage/emulated/0"
        self.storage_roots = {self.sdcard_root: "Internal storage"}

        self.local_cwd = str(Path.home())
        self.remote_cwd = self.sdcard_root
        self.clipboard_items: list[dict] = []
        self._active_role = "local"

        self._busy = False
        self._thread: QThread | None = None
        self._worker: TransferWorker | None = None
        self._pending_jobs: list[Job] = []
        self._cancel_requested = False

        self._build_ui()
        self.setup_extras()
        self._load_local_dir(self.local_cwd)
        self._refresh_device_and_remote()

    # ------------------------------------------------------------------ UI
    def _icon_button(self, kind: str, tooltip: str) -> QPushButton:
        btn = QPushButton(make_action_icon(kind), "")
        btn.setObjectName("IconBtn")
        btn.setIconSize(QSize(18, 18))
        btn.setFixedSize(36, 36)
        btn.setToolTip(tooltip)
        btn.setCursor(Qt.PointingHandCursor)
        return btn

    def _make_pane(self, title: str, role: str):
        card = QFrame()
        card.setObjectName("PaneCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 18, 18, 16)
        lay.setSpacing(10)

        header = QHBoxLayout()
        title_lbl = QLabel(title)
        title_lbl.setObjectName("PaneTitle")
        count_lbl = QLabel("")
        count_lbl.setObjectName("MutedLabel")
        header.addWidget(title_lbl)
        header.addStretch()
        header.addWidget(count_lbl)
        sort_btn = QPushButton("Date ↓")
        sort_btn.setObjectName("SortBtn")
        sort_btn.setAttribute(Qt.WA_MacShowFocusRect, False)
        sort_btn.setCursor(Qt.PointingHandCursor)
        sort_btn.setToolTip("Sort this panel")
        header.addWidget(sort_btn)

        nav = QHBoxLayout()
        nav.setSpacing(6)
        btn_up = self._icon_button("parent", "Parent folder")
        path_edit = QLineEdit()
        path_edit.setObjectName("PathField")
        path_edit.setFocusPolicy(Qt.ClickFocus)
        path_edit.setAttribute(Qt.WA_MacShowFocusRect, False)
        nav.addWidget(btn_up)
        nav.addWidget(path_edit, stretch=1)

        grid = IconGridPane(role)
        grid.back = self._icon_button("up", "Back")
        grid.forward = self._icon_button("forward", "Forward")
        for idx, btn in enumerate([grid.back, grid.forward]):
            btn.setEnabled(False)
            nav.insertWidget(idx, btn)
            btn.clicked.connect(
                lambda checked=False, d=(-1 if idx == 0 else 1): self.navigate(role, d)
            )
        add = QPushButton("New folder")
        add.setObjectName("SortBtn")
        add.setIcon(make_action_icon("newfolder"))
        add.setIconSize(QSize(16, 16))
        add.setCursor(Qt.PointingHandCursor)
        add.setToolTip("Create a new folder here")
        add.clicked.connect(lambda: self._rename_item(role))
        header.insertWidget(header.count() - 1, add)
        search = QLineEdit()
        search.setObjectName("SearchField")
        search.setFocusPolicy(Qt.ClickFocus)
        search.setPlaceholderText("Search this folder")
        search.setClearButtonEnabled(True)
        search.addAction(make_action_icon("search"), QLineEdit.LeadingPosition)
        grid.search_edit = search
        search.textEdited.connect(lambda _: self._set_active_role(role))
        path_edit.textEdited.connect(lambda _: self._set_active_role(role))
        grid.count_label = count_lbl
        debounce = QTimer(grid)
        debounce.setSingleShot(True)
        debounce.timeout.connect(lambda r=role, g=grid: self._search(r, g))
        grid.need_all.connect(lambda r=role: self._load_all(r, select=True))
        bar = grid.verticalScrollBar()
        bar.valueChanged.connect(lambda _v, r=role: self._more(r))
        bar.rangeChanged.connect(lambda _a, _b, r=role: self._more(r))
        search.textChanged.connect(lambda: debounce.start(110))
        sort_options = (
            ("name_asc", "Name · A to Z", "Name ↑"),
            ("name_desc", "Name · Z to A", "Name ↓"),
            ("date_asc", "Date · Oldest first", "Date ↑"),
            ("date_desc", "Date · Newest first", "Date ↓"),
        )

        def show_sort():
            if grid.loading:
                return
            menu = FloatingMenu(self.centralWidget())
            choices = {}
            for mode, label, short in sort_options:
                button = menu.addChoice(label, mode == grid.sort_mode)
                choices[button] = (mode, short)
            chosen = menu.exec(sort_btn.mapToGlobal(QPoint(0, sort_btn.height() + 4)))
            if chosen in choices:
                mode, short = choices[chosen]
                grid.sort_mode = mode
                self._resort(role, grid)
                sort_btn.setText(short)

        sort_btn.clicked.connect(show_sort)
        grid.activated.connect(self._set_active_role)
        grid.files_dropped.connect(self._on_files_dropped)
        grid.setContextMenuPolicy(Qt.CustomContextMenu)
        grid.customContextMenuRequested.connect(
            lambda point, g=grid: self._context_menu(g, point)
        )

        lay.addLayout(header)
        lay.addLayout(nav)
        lay.addWidget(search)
        lay.addWidget(grid, stretch=1)
        return card, btn_up, path_edit, grid, count_lbl, nav

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("Root")
        shell = QVBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        # Page 0 = file browser, page 1 = Settings (added in setup_extras).
        self.pages = QStackedWidget()
        shell.addWidget(self.pages)
        main_page = QWidget()
        self.pages.addWidget(main_page)
        root_layout = QVBoxLayout(main_page)
        root_layout.setContentsMargins(24, 20, 24, 16)
        root_layout.setSpacing(14)
        self.setCentralWidget(root)

        # --- App bar -------------------------------------------------------
        bar = QHBoxLayout()
        bar.setSpacing(12)

        title = QLabel("ADB Studio")
        title.setObjectName("AppTitle")

        chip = QFrame()
        chip.setObjectName("Chip")
        chip_lay = QHBoxLayout(chip)
        chip_lay.setContentsMargins(12, 6, 14, 6)
        chip_lay.setSpacing(8)
        self.device_dot = QLabel()
        self.device_dot.setObjectName("Dot")
        self.device_dot.setFixedSize(8, 8)
        self.device_status_label = QLabel("Checking…")
        self.device_status_label.setObjectName("MutedLabel")
        chip_lay.addWidget(self.device_dot)
        chip_lay.addWidget(self.device_status_label)

        self.btn_refresh_all = self._icon_button("refresh", "Refresh")
        self.btn_copy = QPushButton(make_action_icon("copy", "#A8C7FA"), "  Copy")
        self.btn_copy.setObjectName("OutlinedBtn")
        self.btn_paste = QPushButton(make_action_icon("paste", "#062E6F"), "  Paste")
        self.btn_paste.setObjectName("PrimaryBtn")
        for b in (self.btn_copy, self.btn_paste):
            b.setIconSize(QSize(18, 18))
            b.setCursor(Qt.PointingHandCursor)

        self.btn_refresh_all.clicked.connect(self._refresh_clicked)
        self.btn_copy.clicked.connect(self._copy_selected)
        self.btn_paste.clicked.connect(self._paste_clipboard)

        bar.addWidget(title)
        bar.addSpacing(6)
        bar.addWidget(chip)
        bar.addStretch()
        self.device_button = QPushButton(make_action_icon("phone", "#A8C7FA"), "  Devices")
        self.device_button.setObjectName("OutlinedBtn")
        self.device_button.setIconSize(QSize(18, 18))
        self.device_button.setCursor(Qt.PointingHandCursor)
        self.device_button.clicked.connect(self.choose_device)
        self.device_button.hide()
        bar.addWidget(self.device_button)
        settings = QPushButton(make_action_icon("settings", "#E3E3E3"), "  Settings")
        settings.setObjectName("OutlinedBtn")
        settings.setIconSize(QSize(18, 18))
        settings.setCursor(Qt.PointingHandCursor)
        settings.clicked.connect(self.preferences)
        bar.addWidget(settings)
        bar.addWidget(self.btn_refresh_all)
        bar.addWidget(self.btn_copy)
        bar.addWidget(self.btn_paste)
        root_layout.addLayout(bar)

        # --- Panes ---------------------------------------------------------
        splitter = PaneSplitter(Qt.Horizontal)
        splitter.setHandleWidth(16)
        splitter.setChildrenCollapsible(False)

        (
            left_card,
            self.btn_local_up,
            self.local_path_edit,
            self.local_list,
            self.local_count,
            _left_nav,
        ) = self._make_pane("This Computer", "local")
        self.local_path_edit.setText(self.local_cwd)
        self.btn_local_up.clicked.connect(self._local_go_up)
        self.local_path_edit.returnPressed.connect(
            lambda: self._load_local_dir(self.local_path_edit.text())
        )
        self.local_list.itemDoubleClicked.connect(self._on_local_double_click)
        splitter.addWidget(left_card)

        (
            right_card,
            self.btn_remote_up,
            self.remote_path_edit,
            self.remote_list,
            self.remote_count,
            right_nav,
        ) = self._make_pane("Android", "remote")
        self.remote_path_edit.setText(self.remote_cwd)
        self.storage_action = self.remote_path_edit.addAction(
            make_action_icon("down"), QLineEdit.TrailingPosition
        )
        self.storage_action.setToolTip("Switch Android storage")
        self.storage_action.setVisible(False)
        self.storage_action.triggered.connect(self._storage_menu)
        self.btn_remote_home = self._icon_button("home", "Internal storage")
        right_nav.insertWidget(3, self.btn_remote_home)
        self.btn_remote_up.clicked.connect(self._remote_go_up)
        self.btn_remote_home.clicked.connect(
            lambda: self._load_remote_dir(self.sdcard_root)
        )
        self.remote_path_edit.returnPressed.connect(
            lambda: self._load_remote_dir(self.remote_path_edit.text())
        )
        self.remote_list.itemDoubleClicked.connect(self._on_remote_double_click)
        splitter.addWidget(right_card)

        splitter.setSizes([600, 600])
        root_layout.addWidget(splitter, stretch=1)

        # --- Status bar ----------------------------------------------------
        status_row = QHBoxLayout()
        status_row.setContentsMargins(4, 0, 4, 0)
        status_row.setSpacing(16)
        self.progress_label = QLabel("Drag files between the two panes to transfer")
        self.progress_label.setObjectName("MutedLabel")
        self.progress_label.setTextFormat(Qt.PlainText)
        self.progress_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedWidth(220)
        status_row.addWidget(self.progress_label, stretch=1)
        terminal = self._icon_button("terminal", "ADB activity")
        terminal.clicked.connect(self.terminal)
        status_row.addWidget(terminal)
        root_layout.addLayout(status_row)
        self.transfer_bar = ClickableTransferBar()
        self.transfer_bar.clicked.connect(self._open_transfer_details)
        self.transfer_bar.setObjectName("TransferBar")
        self.transfer_bar.setAttribute(Qt.WA_StyledBackground, True)
        self.transfer_bar.setFrameShape(QFrame.NoFrame)
        self.transfer_bar.setMinimumHeight(88)
        transfer_layout = QHBoxLayout(self.transfer_bar)
        transfer_layout.setContentsMargins(18, 12, 18, 12)
        transfer_layout.setSpacing(16)
        self.transfer_icon = QLabel("⇄")
        self.transfer_icon.setObjectName("TransferIcon")
        self.transfer_icon.setAlignment(Qt.AlignCenter)
        self.transfer_icon.setFixedSize(42, 42)
        transfer_layout.addWidget(self.transfer_icon)
        info = QVBoxLayout()
        info.setSpacing(4)
        self.transfer_title = ElidedLabel("Preparing transfer…")
        self.transfer_title.setObjectName("TransferTitle")
        self.transfer_status = ElidedLabel("")
        self.transfer_status.setObjectName("TransferSubtitle")
        info.addWidget(self.transfer_title)
        info.addWidget(self.transfer_status)
        transfer_layout.addLayout(info, 1)
        progress_col = QVBoxLayout()
        progress_col.setSpacing(7)
        self.transfer_percent = QLabel("—")
        self.transfer_percent.setObjectName("TransferPercent")
        self.transfer_percent.setAlignment(Qt.AlignRight)
        progress_col.addWidget(self.transfer_percent)
        self.progress_bar.setFixedWidth(150)
        self.progress_bar.setObjectName("FooterProgress")
        progress_col.addWidget(self.progress_bar)
        transfer_layout.addLayout(progress_col)
        self.transfer_chevron = QLabel("›")
        self.transfer_chevron.setObjectName("TransferChevron")
        self.transfer_chevron.setAlignment(Qt.AlignCenter)
        self.transfer_chevron.setFixedSize(32, 32)
        transfer_layout.addWidget(self.transfer_chevron)
        for child in self.transfer_bar.findChildren(QWidget):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.transfer_bar.hide()
        root_layout.addWidget(self.transfer_bar)

        # --- Overlays (must be created last so they sit on top) -----------
        self.confirm_overlay = TransferConfirmOverlay(root)
        self.confirm_overlay.confirmed.connect(self._on_confirmed)
        self.confirm_overlay.declined.connect(self._on_declined)

        self.progress_overlay = TransferProgressOverlay(root)
        self.progress_overlay.cancel_requested.connect(self._cancel_transfer)
        self.progress_overlay.retry.clicked.connect(self.retry_failed)
        self.progress_overlay.btn_settings.clicked.connect(self.preferences)

        if sys.platform == "darwin":
            quit_action = QAction("Quit ADB Studio", self)
            quit_action.setMenuRole(QAction.QuitRole)
            quit_action.setShortcut(QKeySequence.Quit)
            quit_action.triggered.connect(self.close)
            self.menuBar().addMenu("File").addAction(quit_action)

        # --- Shortcuts -----------------------------------------------------
        copy_act = QAction("Copy", self)
        copy_act.setShortcut(QKeySequence.Copy)
        copy_act.triggered.connect(self._copy_selected)
        copy_act.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.local_list.addAction(copy_act)
        self.remote_list.addAction(copy_act)

        paste_act = QAction("Paste", self)
        paste_act.setShortcut(QKeySequence.Paste)
        paste_act.triggered.connect(self._paste_clipboard)
        paste_act.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.local_list.addAction(paste_act)
        self.remote_list.addAction(paste_act)
        self.copy_act, self.paste_act = copy_act, paste_act
        self.local_list.itemSelectionChanged.connect(self._update_actions)
        self.remote_list.itemSelectionChanged.connect(self._update_actions)
        self._update_actions()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        root = self.centralWidget()
        if root is None:
            return
        for overlay in root.findChildren(QFrame, options=Qt.FindDirectChildrenOnly):
            if not isinstance(overlay, (_Backdrop, FloatingMenu)):
                continue
            if overlay is not None and overlay.isVisible():
                overlay.setGeometry(root.rect())
        self._layout_toasts()

    def _update_actions(self):
        copy_ok = bool(
            self._selected_from(self.local_list)
            or self._selected_from(self.remote_list)
        )
        paste_ok = (
            bool(self.clipboard_items)
            and not getattr(self, "recovering", None)
            and not self._busy
            and not getattr(self, "_operation_busy", False)
        )
        self.btn_copy.setEnabled(copy_ok)
        self.btn_paste.setEnabled(paste_ok)
        self.copy_act.setEnabled(copy_ok)
        self.paste_act.setEnabled(paste_ok)

    def _set_active_role(self, role: str):
        self._active_role = role

    def _set_device_chip(self, text: str, state: str):
        if (
            self.device_status_label.text() == text
            and self.device_dot.property("state") == state
        ):
            return
        self.device_status_label.setText(text)
        self.device_dot.setProperty("state", state)
        repolish(self.device_dot)

    def _storage_menu(self):
        if not self.device_connected or self._blocked():
            return
        menu = FloatingMenu(self.centralWidget())
        choices = {}
        for path, label in self.storage_roots.items():
            active = self.remote_cwd == path or self.remote_cwd.startswith(path + "/")
            choices[
                menu.addChoice(
                    label, active, "phone" if path == self.sdcard_root else "storage"
                )
            ] = path
        chosen = menu.exec(
            self.remote_path_edit.mapToGlobal(
                QPoint(0, self.remote_path_edit.height() + 4)
            )
        )
        if chosen in choices:
            self._load_remote_dir(choices[chosen])

    def _context_menu(self, pane, point):
        if self._blocked() or not self._ready(pane) or pane.select_pending:
            return
        role = pane.pane_role
        if role == "remote" and not self.device_connected:
            return
        self._set_active_role(role)
        item = pane.itemAt(point)
        meta = item.data(Qt.UserRole) if item else None
        menu = FloatingMenu(self.centralWidget())
        if meta:
            if not item.isSelected():
                pane.clearSelection()
                pane.setCurrentItem(item)
                item.setSelected(True)
            selected = self._selected_from(pane)
            copy = menu.addAction("Copy")
            rename = menu.addAction("Rename")
            rename.setEnabled(len(selected) == 1)
            delete = menu.addAction("Delete")
            menu.addSeparator()
            details = menu.addAction("Details")
            chosen = menu.exec(pane.viewport().mapToGlobal(point))
            if chosen == copy:
                self.clipboard_items = selected
                self._update_actions()
                self.progress_label.setText(f"Copied {len(selected)} item(s)")
                self.notify("files", "info", f"Copied {len(selected)} item(s) to the clipboard")
            elif chosen == rename:
                self._rename_item(role, meta)
            elif chosen == delete:
                self._delete_items(role, selected)
            elif chosen == details:
                self._show_details(role, meta)
        else:
            new = menu.addAction("New folder")
            paste = menu.addAction("Paste")
            paste.setEnabled(bool(self.clipboard_items))
            select = menu.addAction("Select all")
            menu.addSeparator()
            details = menu.addAction("Details")
            chosen = menu.exec(pane.viewport().mapToGlobal(point))
            if chosen == new:
                self._rename_item(role)
            elif chosen == paste:
                self._paste_into(role)
            elif chosen == select:
                self._load_all(role, select=True)

            elif chosen == details:
                self._show_details(role)

    def _show_details(self, role, meta=None):
        pane = self.local_list if role == "local" else self.remote_list
        current_folder = meta is None
        if current_folder:
            path = self.local_cwd if role == "local" else self.remote_cwd
            meta = {
                "name": posixpath.basename(path.rstrip("/")) or path,
                "path": path,
                "is_dir": True,
            }
        properties = cached_details(meta, role)
        if current_folder:
            entries = list(
                self.rows_cache.get(role)
                or [pane.item(i).data(Qt.UserRole) for i in range(pane.count())]
            )
            entries = [entry for entry in entries if entry]
            properties = [
                (key, value) for key, value in properties if key != "Modified"
            ]
            folders = sum(entry["is_dir"] for entry in entries)
            total = len(entries)
            if role == "remote" and self.remote_listing:
                folders = self.remote_listing["folders"]
                total = len(self.remote_listing["order"])
            properties.extend(
                [
                    ("Files in this folder", str(total - folders)),
                    ("Folders in this folder", str(folders)),
                ]
            )
        dialog = InlineDialog(self.centralWidget(), "", width=590)
        header = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(self.icons.get_icon(meta["name"], meta["is_dir"]).pixmap(48, 48))
        header.addWidget(icon, 0, Qt.AlignTop)
        titles = QVBoxLayout()
        titles.setSpacing(3)
        title = QLabel(meta["name"])
        title.setObjectName("DialogTitle")
        title.setTextFormat(Qt.PlainText)
        title.setWordWrap(True)
        titles.addWidget(title)
        subtitle = QLabel("Folder properties" if meta["is_dir"] else "File properties")
        subtitle.setObjectName("DialogBody")
        titles.addWidget(subtitle)
        header.addLayout(titles, 1)
        dialog.card_layout.addLayout(header)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("DetailsScroll")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("DetailsContent")
        rows = QVBoxLayout(content)
        rows.setContentsMargins(0, 0, 6, 0)
        rows.setSpacing(8)
        rows.setAlignment(Qt.AlignTop)
        for section, group in (
            (
                "GENERAL INFORMATION",
                [
                    (k, v)
                    for k, v in properties
                    if k not in ("Modified", "Permissions", "Owner", "Group")
                ],
            ),
            (
                "TIMESTAMPS & PERMISSIONS",
                [
                    (k, v)
                    for k, v in properties
                    if k in ("Modified", "Permissions", "Owner", "Group")
                ],
            ),
        ):
            if not group:
                continue
            divider = QFrame()
            divider.setObjectName("Divider")
            rows.addWidget(divider)
            caption = QLabel(section)
            caption.setObjectName("Overline")
            rows.addWidget(caption)
            for key, value in group:
                row = QHBoxLayout()
                row.setSpacing(16)
                label = QLabel(key)
                label.setObjectName("PropertyKey")
                label.setFixedWidth(145)
                row.addWidget(label, 0, Qt.AlignTop)
                text = QLabel(value)
                text.setObjectName("PropertyValue")
                text.setTextFormat(Qt.PlainText)
                text.setWordWrap(True)
                text.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                text.setTextInteractionFlags(Qt.TextSelectableByMouse)
                row.addWidget(text, 1)
                rows.addLayout(row)
        scroll.setWidget(content)
        content.resize(max(200, dialog.card.width() - 64), 1)
        rows.activate()
        natural = rows.totalHeightForWidth(max(200, dialog.card.width() - 64))
        if natural < 0:
            natural = rows.sizeHint().height()
        scroll.setFixedHeight(
            min(natural + 8, max(100, self.centralWidget().height() - 235))
        )
        dialog.card_layout.addWidget(scroll)
        dialog.buttons()
        dialog.run()

    # ------------------------------------------------------- notifications
    def notify(self, category, kind, message, seconds=None):
        """Show a toast. kind: success | info | warning | error."""
        s = self.settings
        if not s.value("notif/all", True, type=bool):
            return
        if not s.value("notif/" + category, True, type=bool):
            return
        for toast in self.toasts:
            if toast.kind == kind and toast.message == message:
                toast.restart(seconds)
                return
        while len(self.toasts) >= 4:
            self.toasts[0].dismiss()
        toast = Toast(self.centralWidget(), kind, message)
        if seconds:
            toast.restart(seconds)
        toast.closed.connect(self._toast_closed)
        self.toasts.append(toast)
        toast.show()
        self._layout_toasts()

    def _toast_closed(self, toast):
        if toast in self.toasts:
            self.toasts.remove(toast)
        self._layout_toasts()

    def raise_toasts(self):
        for toast in self.toasts:
            toast.raise_()

    def _layout_toasts(self):
        root = self.centralWidget()
        if root is None or not self.toasts:
            return
        bottom = 56
        if self.transfer_bar.isVisible():
            bottom += self.transfer_bar.height() + 14
        y = root.height() - bottom
        for toast in reversed(self.toasts):
            y -= toast.height()
            toast.move(root.width() - toast.width() - 24, y)
            toast.raise_()
            y -= 10

    def _notice(self, title, message):
        dialog = InlineDialog(self.centralWidget(), title, str(message))
        dialog.buttons()
        dialog.run()

    def _local_go_up(self):
        self._set_active_role("local")
        self._load_local_dir(str(Path(self.local_cwd).parent))

    def _remote_go_up(self):
        self._set_active_role("remote")
        if self.remote_cwd == "/" or self.remote_cwd in self.storage_roots:
            return
        parent = posixpath.dirname(self.remote_cwd.rstrip("/")) or "/"
        self._load_remote_dir(parent)

    def _on_local_double_click(self, item: QListWidgetItem):
        if not self._ready(self.local_list):
            return
        meta = item.data(Qt.UserRole)
        if meta and meta["is_dir"]:
            self._load_local_dir(meta["path"])

    def _on_remote_double_click(self, item: QListWidgetItem):
        if not self._ready(self.remote_list):
            return
        meta = item.data(Qt.UserRole)
        if meta and meta["is_dir"]:
            self._load_remote_dir(meta["path"])

    # ------------------------------------------------------ copy / paste
    @staticmethod
    def _selected_from(pane: IconGridPane) -> list[dict]:
        if pane.loading or pane.select_pending:
            return []
        out = []
        for item in pane.selectedItems():
            meta = item.data(Qt.UserRole)
            if meta and "path" in meta and not item.isHidden():
                out.append(meta)
        return out

    def _copy_selected(self):
        active = getattr(self, self._active_role + "_list")
        if active.loading or active.select_pending:
            self.notify("folders", "warning", "Wait for the folder to finish loading.")
            return
        panes = {"local": self.local_list, "remote": self.remote_list}
        order = [
            self._active_role,
            "remote" if self._active_role == "local" else "local",
        ]
        picked: list[dict] = []
        for role in order:
            picked = self._selected_from(panes[role])
            if picked:
                break

        if not picked:
            self.progress_label.setText("Select a file or folder first")
            self.notify("files", "warning", "Select a file or folder first")
            return

        self.clipboard_items = picked
        self._update_actions()
        origin = "Android" if picked[0]["role"] == "remote" else "Computer"
        self.progress_label.setText(f"Copied {len(picked)} item(s) from {origin}")
        self.notify("files", "info", f"Copied {len(picked)} item(s) from {origin}")

    def setup_extras(self):
        self.setMinimumSize(960, 700)
        self.settings = QSettings("ADB Studio", "ADB Studio")
        self.tasks = {}
        self.directory_ids = {}
        self.failed_jobs = []
        self.generations = {"local": 0, "remote": 0}
        self.history = {r: [[], -1] for r in self.generations}
        self.devices = {}
        self.checking = False
        self.quitting = False
        self._exit_dialog = None
        self._conflict_dialog = None
        self._pending_conflict = None
        self._operation_busy = False
        self.recovering = set()
        self.journal = state_dir()
        self.thumbs = QThreadPool(self)
        self.thumbs.setMaxThreadCount(2)
        self.device_timer = QTimer(self)
        self.device_timer.timeout.connect(self._refresh_device_and_remote)
        self.device_timer.start(4500)
        self.device_status_label.setTextFormat(Qt.PlainText)
        self.device_status_label.setMaximumWidth(235)
        self.transfer_title.setTextFormat(Qt.PlainText)
        self.transfer_status.setTextFormat(Qt.PlainText)
        self.progress_overlay.tabs.setDrawBase(False)
        self.confirm_overlay.lbl_from_name.setTextFormat(Qt.PlainText)
        self.confirm_overlay.lbl_to_name.setTextFormat(Qt.PlainText)
        self.probe_failures = 0
        self._hidden_at_open = False
        self._refresh_on_return = False
        self.pages.addWidget(self._build_settings_page())
        tab_focus_buttons(self)
        self.recovery(Store())

    def async_call(self, work, done, pool=None):
        key = uuid.uuid4().hex
        task = OperationTask(work, key)
        self.tasks[key] = (task, done)
        task.signals.finished.connect(self.receive, Qt.QueuedConnection)
        (pool or QThreadPool.globalInstance()).start(task)

    @Slot(str, object, str)
    def receive(self, key, value, error):
        _task, callback = self.tasks.pop(key)
        if error:
            log(error)
        callback(value, error)

    def store(self, role):
        if role == "local":
            return Store()
        if not self.device_serial:
            raise ValueError("Connect and select an Android device")
        return Store(Bridge(LOCAL_ADB_PATH, self.device_serial), self.storage_roots)

    def recovery(self, fs, manual=False):
        if fs.serial in self.recovering or self._busy:
            return
        self.recovering.add(fs.serial)
        self._update_actions()

        def finish(errors, error):
            self.recovering.discard(fs.serial)
            self._update_actions()
            if error or errors:
                self.progress_label.setText(
                    "Cleanup pending · Open terminal for details"
                )
                self.notify(
                    "cleanup",
                    "warning",
                    "Some leftover transfer files could not be cleaned up yet.",
                )
            elif manual:
                self.notify("cleanup", "success", "Cleanup finished. No leftover files remain.")

        self.async_call(lambda: recover(fs, self.journal), finish)

    def _refresh_device_and_remote(self, force=False):
        if self.quitting:
            return
        if self.checking and force:
            QTimer.singleShot(300, lambda: self._refresh_device_and_remote(True))
            return
        if (
            self.checking
            or self._busy
            or self._operation_busy
            or self.quitting
            or self.pages.currentIndex() != 0
            or self.modal()
        ):
            return
        self.checking = True
        previous = self.device_serial
        known_roots = self.storage_roots

        def probe():
            adb = Bridge(LOCAL_ADB_PATH)
            found = devices(adb.run(["devices"], timeout=10, quiet=True))
            ready = [s for s, v in found.items() if v == "device"]
            serial = (
                previous
                if previous in ready
                else (ready[0] if len(ready) == 1 and not previous else "")
            )
            adb.serial = serial
            # The periodic check only asks `adb devices` (cheap). Storage volumes
            # (`sm list-volumes` is slow on the phone) are queried only when the
            # device changes or on a manual refresh.
            roots = None
            if serial and (force or serial != previous or not known_roots):
                roots = adb.roots()
            return found, serial, roots

        def finish(result, error):
            self.checking = False
            if (
                self._busy
                or self._operation_busy
                or self.modal()
                or previous != self.device_serial
                or self.quitting
            ):
                return
            if error or result is None:
                # Tolerate a brief ADB hiccup instead of wiping the Android pane.
                self.probe_failures += 1
                if self.device_serial and self.probe_failures < 3:
                    return
                found, serial, roots = {}, "", None
            else:
                self.probe_failures = 0
                found, serial, roots = result
            self.devices = found
            self.device_button.setVisible(len(found) > 1)
            if not serial:
                if self.device_serial or self.device_connected:
                    self.disconnect_device()
                    self.notify("device", "warning", "Android device disconnected")
                msg = (
                    "Choose device"
                    if len(found) > 1
                    else next(iter(found.values()), "Not connected")
                )
                self._set_device_chip("ADB unavailable" if error else msg, "error")
                return
            if roots is None:
                roots = self.storage_roots
            changed = previous != serial or self.storage_roots != roots
            if changed:
                self.disconnect_device()
                self.device_connected = True
                self.device_serial = serial
                self.storage_roots = roots
                self.sdcard_root = self.remote_cwd = next(iter(roots))
                self.storage_action.setVisible(len(roots) > 1)
                self._set_device_chip("Connected · " + serial[:24], "ok")
                self.notify("device", "success", "Android device connected · " + serial[:24])
                self.recovery(self.store("remote"))
            if force or changed:
                self.load("remote", self.remote_cwd, cached=False)

        self.async_call(probe, finish)

    def disconnect_device(self):
        self.device_serial = ""
        self.device_connected = False
        self._invalidate_remote_cache()
        self.remote_listing = None
        self.generations["remote"] += 1
        self.history["remote"] = [[], -1]
        self.directory_ids.pop("remote", None)
        self.remote_list.back.setEnabled(False)
        self.remote_list.forward.setEnabled(False)
        self.clipboard_items = [m for m in self.clipboard_items if m["role"] == "local"]
        self.remote_list.set_loading(False)
        self.remote_list.select_pending = False
        self.offsets.pop("remote", None)
        self.rows_cache.pop("remote", None)
        self._filling = True
        try:
            self.remote_list.clear()
        finally:
            self._filling = False
        self.remote_list.total_rows = 0
        self.remote_count.clear()
        self.remote_path_edit.clear()
        self.storage_action.setVisible(False)
        self._update_actions()

    def choose_device(self):
        if self._blocked():
            return
        menu = FloatingMenu(self.centralWidget())
        choices = {}
        for serial, state in self.devices.items():
            button = menu.addAction(serial + " · " + state)
            button.setEnabled(state == "device")
            choices[button] = serial
        chosen = menu.exec(self.device_button.mapToGlobal(QPoint(0, 36)))
        if chosen in choices:
            self.disconnect_device()
            self.device_serial = choices[chosen]
            self.storage_roots = {}
            self._refresh_device_and_remote(True)

    def _refresh_clicked(self, *_):
        self._refresh_all(notify=True)

    def _invalidate_remote_cache(self):
        self.remote_cache_epoch += 1
        self.remote_cache.clear()

    def _refresh_all(self, notify=False):
        if self._blocked(notify):
            return
        self._invalidate_remote_cache()
        self._load_local_dir(self.local_cwd)
        self._refresh_device_and_remote(True)

    def _load_local_dir(self, p):
        self.load("local", p)

    def _load_remote_dir(self, p):
        self.load("remote", p)

    def navigate(self, role, delta):
        paths, index = self.history[role]
        self._set_active_role(role)
        if 0 <= index + delta < len(paths):
            self.load(role, paths[index + delta], index + delta)

    def load(self, role, p, position=None, cached=True):
        if role == "remote" and not self.device_connected:
            return
        fs = self.store(role)
        pane = getattr(self, role + "_list")
        address = getattr(self, role + "_path_edit")
        self.generations[role] += 1
        generation = self.generations[role]
        old = getattr(self, role + "_cwd")
        if fs.adb and not p.startswith("/"):
            p = posixpath.join(self.sdcard_root, p)
        show_hidden = self.settings.value("hidden", False, type=bool)
        mode = pane.sort_mode
        cache_epoch = self.remote_cache_epoch
        key = hit = None
        if fs.adb and ".." not in p.split("/") and "\0" not in p:
            key = (fs.serial, posixpath.normpath(p), show_hidden, mode)
            hit = self.remote_cache.get(key) if cached else None
        pane.select_pending = False
        if hit is not None:
            self.remote_cache.move_to_end(key)
            # Cached snapshots never share transient pagination flags.
            hit = dict(hit, rows=list(hit["rows"]), busy=False,
                       want_all=False, select=False, refreshing=True,
                       cache_key=key, cache_epoch=cache_epoch)
            self._show(role, hit, old, position)
            pane.set_loading(True)
        else:
            pane.set_loading(True)
            pane.clearSelection()
            pane.count_label.setText("Loading…")
            if fs.adb:
                self.remote_listing = None
        count = self.PAGE_SIZE["remote"]
        previous = dict(hit, rows=list(hit["rows"])) if hit is not None else None

        def scan():
            if fs.adb:
                return remote_scan(fs, p, mode, show_hidden, count, previous)
            path = fs.directory(p)
            rows = [
                i.meta(fs.child(path, name), fs)
                for name, i in fs.listing(path).items()
                if not name.startswith(".") or show_hidden
            ]
            info = fs.info(path)
            if not info or not info.folder:
                raise OSError("Directory disappeared")
            return {
                "path": path, "order": None, "dir_id": (info.dev, info.ino),
                "rows": self._sorted_rows(rows, mode),
            }

        def finish(listing, error):
            if generation != self.generations[role]:
                return
            if error:
                if key and cache_epoch == self.remote_cache_epoch:
                    self.remote_cache.pop(key, None)
                if hit is not None:
                    hit["refreshing"] = False
                    hit["failed"] = True
                    hit["want_all"] = hit["select"] = False
                    self.directory_ids.pop(role, None)
                    pane.select_pending = False
                    pane.clearSelection()
                    pane.set_loading(True, animate=False)
                    pane.count_label.setText("Refresh failed")
                    self._update_actions()
                    self.notify("folders", "warning", "Could not refresh folder · " + error[:100])
                    return
                pane.set_loading(False)
                pane.select_pending = False
                address.setText(getattr(self, role + "_cwd"))
                pane.apply_filter()
                if fs.adb:
                    self._filling = True
                    try:
                        pane.clear()
                    finally:
                        self._filling = False
                    self.directory_ids.pop(role, None)
                    self.rows_cache.pop(role, None)
                    self.offsets.pop(role, None)
                    self.remote_listing = None
                    pane.total_rows = 0
                    pane.count_label.setText("Unable to list")
                self._update_actions()
                self.progress_label.setText("Cannot open folder · " + error[:85])
                self.notify("folders", "error", "Cannot open folder · " + error[:120])
                return
            if hit is not None and listing.get("unchanged"):
                hit["refreshing"] = False
                pane.set_loading(False)
                self._remember(hit)
                self._resume_paging(role, generation)
                return
            if fs.adb:
                listing["cache_key"] = (fs.serial, listing["path"], show_hidden, mode)
                listing["cache_epoch"] = cache_epoch
                listing["refreshing"] = False
                self._remember(listing)
            if hit is None:
                self._show(role, listing, old, position)
                return
            # A cached folder changed. Preserve the currently shown selection
            # and scroll, and copy any pending search/select-all request.
            bar = pane.verticalScrollBar()
            scroll = bar.value()
            selected = {
                (item.data(Qt.UserRole)["path"], item.data(Qt.UserRole)["identity"])
                for item in pane.selectedItems() if item.data(Qt.UserRole)
            }
            shown = self.offsets.get(role, 0)
            want_all, select = hit["want_all"], hit["select"]
            self._show(role, listing, getattr(self, role + "_cwd"), None,
                       max(shown, self.PAGE_SIZE[role]), resume=False)
            for i in range(pane.count()):
                item = pane.item(i)
                meta = item.data(Qt.UserRole)
                if (meta and (meta["path"], meta["identity"]) in selected
                        and not item.isHidden()):
                    item.setSelected(True)
            QTimer.singleShot(0, lambda: bar.setValue(scroll)
                              if generation == self.generations[role] else None)
            listing["want_all"] = want_all
            listing["select"] = select
            pane.select_pending = select
            self._resume_paging(role, generation)

        self.async_call(scan, finish)

    def _remember(self, listing):
        key = listing.get("cache_key")
        if not key or listing.get("cache_epoch") != self.remote_cache_epoch:
            return
        snapshot = {
            name: listing[name]
            for name in ("path", "order", "next", "dir_id", "folders")
        }
        snapshot["rows"] = list(listing["rows"])
        self.remote_cache[key] = snapshot
        self.remote_cache.move_to_end(key)
        while len(self.remote_cache) > CACHE_LIMIT:
            self.remote_cache.popitem(last=False)

    def _show(self, role, listing, old, position, limit=None, resume=True):
        pane = getattr(self, role + "_list")
        address = getattr(self, role + "_path_edit")
        path = listing["path"]
        self.directory_ids[role] = listing["dir_id"]
        paths, index = self.history[role]
        if position is not None:
            index = position
        elif index < 0 or paths[index] != path:
            paths[index + 1:] = [path]
            index += 1
        self.history[role][1] = index
        pane.back.setEnabled(index > 0)
        pane.forward.setEnabled(index + 1 < len(paths))
        setattr(self, role + "_cwd", path)
        address.setText(path)
        self._filling = True
        try:
            pane.clear()
        finally:
            self._filling = False
        if path != old:
            pane.search_edit.clear()
        self.rows_cache[role] = listing["rows"]
        self.offsets[role] = 0
        pane.total_rows = (
            len(listing["order"]) if listing["order"] is not None else len(listing["rows"])
        )
        if role == "remote":
            self.remote_listing = listing
        self.fill(role, pane, self.generations[role], limit=limit)
        if resume:
            self._resume_paging(role, self.generations[role])

    def _resume_paging(self, role, generation):
        if generation != self.generations[role]:
            return
        pane = getattr(self, role + "_list")
        if role == "remote" and self.remote_listing and (
            self.remote_listing["want_all"] or pane.search_edit.text().strip()
        ):
            self._load_all(role, select=self.remote_listing["select"])
        elif pane.search_edit.text().strip():
            self._load_all(role)
        else:
            QTimer.singleShot(0, lambda: self._more(role)
                              if generation == self.generations[role] else None)

    @staticmethod
    def _sorted_rows(rows, mode):
        rows = sorted(
            rows, key=lambda m: natural(m["name"]), reverse=mode == "name_desc"
        )
        if mode.startswith("date"):
            rows.sort(
                key=lambda m: m["modified"] or datetime.min,
                reverse=mode.endswith("desc"),
            )
        rows.sort(key=lambda m: not m["is_dir"])
        return rows

    PAGE_SIZE = {"local": 200, "remote": 15}

    @staticmethod
    def _ready(pane):
        return not pane.loading and pane.viewport().isEnabled()

    def _resort(self, role, pane):
        if not self._ready(pane) or role not in self.rows_cache:
            return
        if role == "remote":
            self.load(role, self.remote_cwd, self.history[role][1])
            return
        self.generations[role] += 1
        generation = self.generations[role]
        self._filling = True
        try:
            pane.clear()
        finally:
            self._filling = False
        self.rows_cache[role] = self._sorted_rows(self.rows_cache[role], pane.sort_mode)
        self.offsets[role] = 0
        self.fill(role, pane, generation)
        if pane.search_edit.text().strip():
            self._load_all(role)

    def _more(self, role):
        pane = getattr(self, role + "_list")
        if self._filling or not self._ready(pane):
            return
        bar = pane.verticalScrollBar()
        if bar.maximum() - bar.value() > min(300, pane.viewport().height()):
            return
        rows = self.rows_cache.get(role) or []
        generation = self.generations[role]
        if self.offsets.get(role, 0) < len(rows):
            self.fill(role, pane, generation)
            QTimer.singleShot(0, lambda: self._more(role)
                              if generation == self.generations[role] else None)
        elif role == "remote":
            self._remote_more()

    def _load_all(self, role, select=False):
        pane = getattr(self, role + "_list")
        if not self._ready(pane) or role not in self.rows_cache:
            return
        rows = self.rows_cache.get(role)
        if rows and self.offsets.get(role, 0) < len(rows):
            self.fill(role, pane, self.generations[role], everything=True)
        if role == "remote":
            self._remote_more(everything=True, select=select)
        elif select:
            pane.select_visible()

    def _remote_more(self, everything=False, select=False):
        listing = self.remote_listing
        pane = self.remote_list
        if (not listing or not self.device_connected or not self._ready(pane)
                or self._busy or self._operation_busy):
            return
        # Continue only for the currently active listing.
        if listing.get("cache_epoch") != self.remote_cache_epoch:
            return
        if listing.get("failed"):
            if everything or select:
                self.notify("folders", "warning", "Refresh this folder before loading all items.")
            return
        listing["want_all"] = listing["want_all"] or everything
        listing["select"] = listing["select"] or select
        if listing["select"]:
            pane.select_pending = True
            self._update_actions()
        if listing["busy"] or listing.get("refreshing"):
            return
        start, order = listing["next"], listing["order"]
        if start >= len(order):
            self._remote_done(listing)
            return
        count = REMOTE_BATCH if listing["want_all"] else self.PAGE_SIZE["remote"]
        names = order[start:start + count]
        generation = self.generations["remote"]
        fs = self.store("remote")
        path = listing["path"]
        directory_id = listing["dir_id"]
        listing["busy"] = True
        pane.set_loading(True)

        def work():
            infos = fs.stat_many(path, names, directory_id)
            return [infos[n].meta(fs.child(path, n), fs) for n in names if n in infos]

        def done(rows, error):
            listing["busy"] = False
            if generation != self.generations["remote"] or listing is not self.remote_listing:
                return
            pane.set_loading(False)
            if error:
                was_selecting = listing["select"]
                listing["want_all"] = listing["select"] = False
                listing["failed"] = True
                if was_selecting:
                    pane.clearSelection()
                pane.select_pending = False
                if listing.get("cache_epoch") == self.remote_cache_epoch:
                    self.remote_cache.pop(listing.get("cache_key"), None)
                self._update_actions()
                message = "Select all failed" if was_selecting else "Cannot load more items"
                self.notify("folders", "error", message + " · " + error[:110])
                return
            listing["rows"].extend(rows)
            listing["next"] = start + len(names)
            self._remember(listing)
            self.fill("remote", pane, generation, everything=listing["want_all"])
            if listing["want_all"] and listing["next"] < len(order):
                self._remote_more()
            else:
                self._remote_done(listing)
                QTimer.singleShot(0, lambda: self._more("remote")
                                  if generation == self.generations["remote"] else None)

        self.async_call(work, done)

    def _remote_done(self, listing):
        if listing["next"] >= len(listing["order"]):
            listing["want_all"] = False
            pane = self.remote_list
            if listing["select"]:
                listing["select"] = False
                pane.select_visible()
            pane.select_pending = False
            self._update_actions()

    def _search(self, role, pane):
        if pane.search_edit.text().strip():
            self._load_all(role)
        pane.apply_filter()

    def fill(self, role, pane, generation, everything=False, limit=None):
        """Show the next page (limit/offset) of the cached, sorted listing."""
        if self.generations[role] != generation:
            return
        rows = self.rows_cache.get(role, [])
        start = self.offsets.get(role, 0)
        stop = len(rows) if everything else min(
            len(rows), start + (limit or self.PAGE_SIZE[role])
        )
        self.offsets[role] = stop
        thumbs = []
        # Adding items with repaints on re-lays-out the whole grid each time;
        # suspend updates for the batch.
        pane.setUpdatesEnabled(False)
        self._filling = True
        try:
            for m in rows[start:stop]:
                name = m["name"]
                caption = name if m["is_dir"] else name + "\n" + fmt_size(m["size"])
                item = QListWidgetItem(self.icons.get_icon(name, m["is_dir"]), caption)
                item.setData(Qt.UserRole, m)
                item.setToolTip(
                    file_tooltip(name, m["is_dir"], m["size"], m["modified"])
                )
                pane.addItem(item)
                if (
                    role == "local"
                    and stat.S_ISREG(m["identity"][2])
                    and Path(name).suffix.lower() in IMAGE_TYPES
                ):
                    thumbs.append((m["path"], item))
        finally:
            self._filling = False
            pane.setUpdatesEnabled(True)
        if thumbs:

            def work():
                result = []
                for path, item in thumbs:
                    if self.generations[role] != generation:
                        break
                    image = thumbnail(path)
                    if image is not None:
                        result.append((item, image))
                return result

            def done(result, error):
                if generation == self.generations[role]:
                    for item, image in result or []:
                        item.setIcon(QIcon(QPixmap.fromImage(image)))

            self.async_call(work, done, self.thumbs)
        pane.apply_filter()
        pane.set_loading(False)
        self._update_actions()

    def modal(self):
        root = self.centralWidget()
        for kind in (_Backdrop, FloatingMenu):
            for w in root.findChildren(kind, options=Qt.FindDirectChildrenOnly):
                if w.isVisible() and w is not self.progress_overlay:
                    return True
        return False

    def _blocked(self, notify=True):
        """True when the user cannot start something new right now. When the
        reason is that the device is busy, tell the user with a notification."""
        reason = ""
        if self._busy:
            reason = "Device is busy transferring files. Wait for it to finish or cancel the transfer."
        elif self._operation_busy:
            reason = "Device is busy with another operation. Please wait a moment."
        elif self.recovering:
            reason = "Device is busy cleaning up leftover files. Please wait a moment."
        away = self.quitting or self.pages.currentIndex() != 0 or self.modal()
        if reason and notify and not away:
            self.notify("busy", "warning", reason)
        return bool(reason) or away

    def _operation(self, work):
        if self._blocked():
            return
        self._operation_busy = True
        self.progress_label.setText("Working…")
        self._update_actions()

        def complete(result, error):
            self._invalidate_remote_cache()
            self._operation_busy = False
            self._update_actions()
            self._refresh_all()
            if error:
                self._notice("Operation failed", error[:600])
            else:
                self.progress_label.setText(result)
                self.notify("files", "success", result)
            if self.quitting:
                self.close()

        self.async_call(work, complete)

    def _rename_item(self, role, meta=None):
        if (
            self._blocked()
            or role not in self.directory_ids
            or not self._ready(getattr(self, role + "_list"))
        ):
            return
        fs = self.store(role)
        parent = getattr(self, role + "_cwd")
        parent_id = self.directory_ids[role]
        title = "Rename" if meta else "New folder"
        dialog = InlineDialog(self.centralWidget(), title, parent)
        field = QLineEdit(meta["name"] if meta else "New folder")
        field.setObjectName("PathField")
        dialog.card_layout.addWidget(field)
        dialog.buttons("Rename" if meta else "Create", cancel=True)
        field.returnPressed.connect(lambda: dialog.finish(True))
        field.selectAll()
        if not dialog.run(field):
            return
        name = field.text()

        def work():
            if (
                not name.strip()
                or any(ord(c) < 32 for c in name)
                or (fs.adb and "\\" in name)
            ):
                raise ValueError("Invalid name")
            current = fs.info(parent)
            if not current or (current.dev, current.ino) != parent_id:
                raise ValueError("Parent folder changed")
            dst = fs.child(parent, name)
            if meta:
                fs.require(meta["path"], meta["identity"])
                if dst != meta["path"]:
                    rename(fs, meta["path"], dst, meta["identity"])
                return "Renamed"
            fs.mkdir(dst)
            return "Folder created"

        self._operation(work)

    def _delete_items(self, role, items):
        if not items or self._blocked():
            return
        fs = self.store(role)
        dlg = InlineDialog(
            self.centralWidget(),
            "Delete selected items?",
            f"{len(items)} selected · {fs.serial or 'This computer'}\nFolders include all their contents.",
        )
        listing = QPlainTextEdit()
        listing.setReadOnly(True)
        listing.setMaximumHeight(145)
        listing.setPlainText("\n".join(repr(m["path"]) for m in items))
        dlg.card_layout.addWidget(listing)
        permanent = LabeledToggle("Delete permanently · cannot be undone")
        permanent.setChecked(bool(fs.adb))
        permanent.setEnabled(not fs.adb)
        dlg.card_layout.addWidget(permanent)
        dlg.buttons("Delete" if fs.adb else "Move to Trash", True, True)
        button = dlg.findChildren(QPushButton)[-1]
        permanent.toggled.connect(
            lambda on: button.setText("Delete permanently" if on else "Move to Trash")
        )
        if not dlg.run():
            return
        hard = permanent.isChecked()
        self.clipboard_items = []
        self._operation(lambda: delete(fs, items, hard))

    def _paste_clipboard(self):
        self._paste_into(self._active_role)

    def _paste_into(self, role):
        self._prepare_drop(self.clipboard_items, role)

    def _on_files_dropped(self, items, role):
        QTimer.singleShot(0, lambda: self._prepare_drop(items, role))

    def _prepare_drop(self, items, role):
        if self._blocked() or not items:
            return
        try:
            b = self.store(role)
            if (
                role not in self.directory_ids
                or not self._ready(getattr(self, role + "_list"))
            ):
                raise ValueError("Wait for a valid destination folder")
            jobs = []
            for m in items:
                a = self.store(
                    "remote"
                    if m.get("role", m.get("source_role")) == "remote"
                    else "local"
                )
                if a.adb and a.serial != m.get("serial"):
                    raise ValueError("Device changed")
                jobs.append(
                    Job(
                        a,
                        b,
                        m["path"],
                        getattr(self, role + "_cwd"),
                        m.get("identity"),
                        self.directory_ids[role],
                    )
                )
        except ValueError as exc:
            self._notice("Cannot transfer", exc)
            return
        self._pending_jobs = jobs
        if self.settings.value("confirm", True, type=bool):
            parents = {a.path.dirname(j.path) for j in jobs}
            self.confirm_overlay.ask(
                a.serial or "Computer",
                b.serial or "Computer",
                next(iter(parents)) if len(parents) == 1 else "Multiple locations",
                jobs[0].destination,
                [repr(a.path.basename(j.path)) for j in jobs],
            )
        else:
            self._on_confirmed()

    def retry_failed(self):
        if self._blocked() or not self.failed_jobs:
            return
        if any(
            fs.adb and fs.serial != self.device_serial
            for j in self.failed_jobs
            for fs in (j.source, j.target)
        ):
            self._notice(
                "Device changed",
                "Reconnect the original Android device before retrying.",
            )
            return
        self._pending_jobs = list(self.failed_jobs)
        self._on_confirmed()

    def _on_confirmed(self):
        jobs, self._pending_jobs = self._pending_jobs, []
        if not jobs or self._busy or self._operation_busy:
            return
        self._busy = True
        self._cancel_requested = False
        self._update_actions()
        self.transfer_bar.show()
        self.transfer_bar.setProperty("active", True)
        self.transfer_bar.setCursor(Qt.PointingHandCursor)
        self.transfer_bar.setFocusPolicy(Qt.StrongFocus)
        self.transfer_icon.setText("⇄")
        self.transfer_title.setText("Preparing transfer")
        self.transfer_status.setText("Calculating total bytes…")
        self.transfer_percent.setText("—")
        self.warnings = []
        self.rows = {}
        self.groups = {}
        self.active_jobs = jobs
        self.failed_jobs = []
        self.progress_overlay.retry.hide()
        self.progress_overlay.queue.clear()
        self.progress_overlay.tabs.setCurrentIndex(0)
        self.progress_overlay.begin()
        self.progress_overlay.progress_bar.setRange(0, 0)
        for n, job in enumerate(jobs):
            self.row((n, ()), job.path, "Queued")
        self._thread = QThread(self)
        self._worker = TransferWorker(jobs, self.journal)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.event.connect(self.transfer_event, Qt.QueuedConnection)
        self._worker.finished.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self.completed)
        self._thread.finished.connect(self._thread.deleteLater)
        self._thread.start()

    def _on_declined(self):
        self._pending_jobs = []

    def _open_transfer_details(self):
        if getattr(self, "rows", None) and not self.modal():
            self.progress_overlay.present()

    def row(self, key, path, status):
        if key not in self.rows:
            item = QTreeWidgetItem([path, status])
            item.setToolTip(0, escape(path))
            self.rows[key] = item
            self.groups.setdefault(key[0], []).append(key)
            self.progress_overlay.queue.addTopLevelItem(item)
        item = self.rows[key]
        item.setText(1, status)
        item.setToolTip(1, escape(status))
        item.setForeground(
            1, QColor("#ffb4ab" if status.startswith("Failed") else "#a8c7fa")
        )

    @Slot(object)
    def transfer_event(self, data):
        kind, *args = data
        panel = self.progress_overlay
        if kind == "row":
            # Only top-level items get a queue row; one row per file freezes
            # the window when a folder holds thousands of files.
            if not args[0][1]:
                self.row(*args)
        elif kind == "plan":
            self.row((args[0], ()), args[1], "Queued")
        elif kind == "result":
            index, status = args
            for key in self.groups[index]:
                self.row(
                    key,
                    self.rows[key].text(0),
                    status
                    if not key[1] or not status.startswith("Completed")
                    else "Completed",
                )
        elif kind == "warning":
            self.warnings.append(args[0])
        elif kind == "file":
            src, dst, a, b = args
            names = {"local": "Computer", "remote": "Android"}
            panel.lbl_header.setText(names[a] + " → " + names[b])
            panel.lbl_from_device.setText(names[a])
            panel.lbl_to_device.setText(names[b])
            panel.lbl_from_path.setText(src)
            panel.lbl_to_path.setText(dst)
            panel.lbl_status.setText("Copying and verifying…")
            panel.lbl_file.setText(
                (posixpath if a == "remote" else os.path).basename(src)
            )
        elif kind == "progress":
            done, total, elapsed, speed = args
            self._on_transfer_progress(
                panel.lbl_file.text(),
                int(100 * done / total) if total else -1,
                speed / 1024**2,
                "",
                (done, total, elapsed, (total - done) / speed if speed else None),
            )
        elif kind == "conflict":
            if self._exit_dialog:
                self._pending_conflict = args
            else:
                self.resolve(*args)

    def resolve(self, path, folder, identical):
        worker = self._worker
        if not worker or worker.stop.is_set():
            return
        dlg = InlineDialog(
            self.centralWidget(),
            "Name already in use",
            repr(path)
            + (
                "\nThis is the source itself."
                if identical
                else "\nOverwrite saves the old version beside the new one. It will still use disk space."
            ),
            600,
        )
        self._conflict_dialog = dlg
        apply = QCheckBox("Apply to all remaining conflicts")
        apply.setStyleSheet("QCheckBox { color: #E3E3E3; spacing: 10px; }")
        dlg.card_layout.addWidget(apply)
        buttons = QHBoxLayout()

        def choose(action):
            worker.choice = action
            dlg.finish(True)

        for title, action in [
            ("Cancel", "cancel"),
            ("Skip", "skip"),
            ("Overwrite", "overwrite"),
            ("Keep Both (Numbered)", "both"),
        ]:
            btn = QPushButton(title)
            btn.setObjectName("DangerBtn" if action == "overwrite" else "OutlinedBtn")
            btn.setEnabled(not (identical and action == "overwrite"))
            btn.clicked.connect(lambda checked=False, v=action: choose(v))
            buttons.addWidget(btn)
        dlg.card_layout.addLayout(buttons)
        accepted = dlg.run()
        self._conflict_dialog = None
        if worker.stop.is_set():
            return
        if not accepted or worker.choice == "cancel":
            self._cancel_transfer()
        elif apply.isChecked():
            worker.policy = worker.choice
        worker.reply.set()

    @Slot()
    def completed(self):
        self._invalidate_remote_cache()
        self._busy = False
        self._thread = self._worker = None
        if self._exit_dialog:
            self._exit_dialog.finish(False)
        self.cleanup_btn.setEnabled(not self.recovering)
        self._update_actions()
        counts = {"Completed": 0, "Failed": 0, "Skipped": 0, "Cancelled": 0}
        for key, item in self.rows.items():
            status = item.text(1).split(" · ")[0]
            if status not in counts:
                status = "Cancelled" if self._cancel_requested else "Failed"
                self.row(key, item.text(0), status)
            if not key[1]:
                counts[status] += 1
                if status == "Failed":
                    self.failed_jobs.append(self.active_jobs[key[0]])
        self.progress_overlay.retry.setVisible(bool(self.failed_jobs))
        failed = counts["Failed"] or self.warnings
        title = (
            "Transfer cancelled"
            if self._cancel_requested
            else "Finished with errors"
            if failed
            else "Transfer complete"
        )
        summary = "  ·  ".join(f"{v} {k.lower()}" for k, v in counts.items() if v)
        details = "\n".join(self.warnings)[:180] or (
            "See Queue for details" if failed else ""
        )
        self.transfer_title.setText(title)
        self.transfer_status.setText(summary)
        self.transfer_icon.setText(
            "!" if failed else "✓" if not self._cancel_requested else "–"
        )
        self.transfer_percent.setText("Queue")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0 if failed or self._cancel_requested else 100)
        self.progress_overlay.finish(
            title,
            summary,
            details,
            bool(failed),
            not failed and not self._cancel_requested,
        )
        if self._cancel_requested:
            self.notify("transfers", "warning", "Transfer cancelled · " + summary)
        elif failed:
            self.notify("transfers", "error", "Transfer finished with errors · " + summary)
        else:
            self.notify("transfers", "success", "Transfer complete · " + summary)
        if not self._cancel_requested and self.settings.value("sound", True, type=bool):
            QApplication.beep()
        if self.quitting:
            self.close()
        elif self.pages.currentIndex() == 1:
            self._refresh_on_return = True
        elif self.modal():
            QTimer.singleShot(300, self.refresh_later)
        else:
            self._refresh_all()

    def refresh_later(self):
        if self.quitting or self._busy:
            return
        if self.modal():
            QTimer.singleShot(300, self.refresh_later)
        else:
            self._refresh_all()

    def closeEvent(self, event):
        if self._busy:
            event.ignore()
            if self.quitting or self._exit_dialog:
                return
            dlg = InlineDialog(
                self.centralWidget(),
                "Exit during an active transfer?",
                "ADB Studio will cancel the current transfer before closing. "
                "Files already copied will be kept.",
            )
            self._exit_dialog = dlg
            dlg.buttons("Cancel Transfer && Exit", True, True)
            stay = dlg.findChildren(QPushButton)[0]
            stay.setText("Continue Transfer")
            confirmed = dlg.run(stay)
            self._exit_dialog = None
            pending, self._pending_conflict = self._pending_conflict, None
            if not confirmed:
                if pending and self._busy:
                    QTimer.singleShot(0, lambda: self.resolve(*pending))
                return
            self.quitting = True
            if self._busy:
                self._cancel_transfer()
                if self._conflict_dialog:
                    self._conflict_dialog.finish(False)
            else:
                QTimer.singleShot(0, self.close)
            return
        if self.modal() and not self.quitting:
            event.ignore()
            return
        if self._operation_busy:
            event.ignore()
            self.quitting = True
            self.progress_label.setText("Closing when the current operation finishes…")
            return
        self.device_timer.stop()
        for role in self.generations:
            self.generations[role] += 1
        self.quitting = True
        super().closeEvent(event)

    # ------------------------------------------------------------ settings
    def _setting_row(self, title, description, control):
        row = QFrame()
        row.setObjectName("SettingRow")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(22, 16, 22, 16)
        lay.setSpacing(20)
        text = QVBoxLayout()
        text.setSpacing(3)
        heading = QLabel(title)
        heading.setObjectName("SettingTitle")
        heading.setTextFormat(Qt.PlainText)
        body = QLabel(description)
        body.setObjectName("SettingDesc")
        body.setTextFormat(Qt.PlainText)
        body.setWordWrap(True)
        text.addWidget(heading)
        text.addWidget(body)
        lay.addLayout(text, 1)
        lay.addWidget(control, 0, Qt.AlignVCenter)
        return row

    @staticmethod
    def _setting_section(layout, label, rows):
        caption = QLabel(label)
        caption.setObjectName("SectionLabel")
        layout.addWidget(caption)
        card = QFrame()
        card.setObjectName("SettingsCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        for i, row in enumerate(rows):
            if i:
                divider = QFrame()
                divider.setObjectName("Divider")
                lay.addWidget(divider)
            lay.addWidget(row)
        layout.addWidget(card)

    def _build_settings_page(self):
        page = QWidget()
        page.setObjectName("SettingsPage")
        page.setAttribute(Qt.WA_StyledBackground, True)
        outer = QVBoxLayout(page)
        outer.setContentsMargins(24, 20, 24, 16)
        outer.setSpacing(14)

        bar = QHBoxLayout()
        bar.setSpacing(12)
        back = self._icon_button("up", "Back to files")
        back.clicked.connect(self.close_settings)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        heading = QLabel("Settings")
        heading.setObjectName("AppTitle")
        subtitle = QLabel("Preferences are saved on this computer.")
        subtitle.setObjectName("MutedLabel")
        titles.addWidget(heading)
        titles.addWidget(subtitle)
        done = QPushButton("Back to files")
        done.setObjectName("PrimaryBtn")
        done.setCursor(Qt.PointingHandCursor)
        done.clicked.connect(self.close_settings)
        bar.addWidget(back)
        bar.addLayout(titles)
        bar.addStretch()
        bar.addWidget(done)
        outer.addLayout(bar)

        scroll = QScrollArea()
        scroll.setObjectName("SettingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        holder = QWidget()
        holder.setObjectName("SettingsHolder")
        holder_lay = QHBoxLayout(holder)
        holder_lay.setContentsMargins(0, 0, 0, 0)
        inner = QWidget()
        inner.setObjectName("SettingsInner")
        inner.setMaximumWidth(900)
        holder_lay.addStretch(1)
        holder_lay.addWidget(inner, 100)
        holder_lay.addStretch(1)
        col = QVBoxLayout(inner)
        col.setContentsMargins(0, 0, 12, 24)
        col.setSpacing(8)
        col.setAlignment(Qt.AlignTop)

        def toggle(key, default):
            switch = ToggleSwitch(self.settings.value(key, default, type=bool))
            switch.toggled.connect(lambda on, k=key: self.settings.setValue(k, on))
            return switch

        self._setting_section(
            col,
            "TRANSFERS",
            [
                self._setting_row(
                    "Ask before transferring files",
                    "Show a confirmation with the source and destination before anything is copied.",
                    toggle("confirm", True),
                ),
                self._setting_row(
                    "Play a sound when a transfer finishes",
                    "Plays a short alert when a transfer completes or fails.",
                    toggle("sound", True),
                ),
            ],
        )
        self._setting_section(
            col,
            "BROWSING",
            [
                self._setting_row(
                    "Show hidden files and folders",
                    "Folder transfers always include hidden files, even when they are hidden from view.",
                    toggle("hidden", False),
                ),
            ],
        )
        # --- Notifications: master switch, categories drop down when it is on.
        caption = QLabel("NOTIFICATIONS")
        caption.setObjectName("SectionLabel")
        col.addWidget(caption)
        notif_card = QFrame()
        notif_card.setObjectName("SettingsCard")
        notif_lay = QVBoxLayout(notif_card)
        notif_lay.setContentsMargins(0, 0, 0, 0)
        notif_lay.setSpacing(0)
        master = toggle("notif/all", True)
        notif_lay.addWidget(
            self._setting_row(
                "Show notifications",
                "Pop-up messages for transfers, warnings and errors. Turn off to silence all of them.",
                master,
            )
        )
        categories = QWidget()
        categories.setObjectName("SettingsHolder")
        cat_lay = QVBoxLayout(categories)
        cat_lay.setContentsMargins(0, 0, 0, 0)
        cat_lay.setSpacing(0)
        for cat, title, description in NOTIFICATION_CATEGORIES:
            divider = QFrame()
            divider.setObjectName("Divider")
            cat_lay.addWidget(divider)
            cat_lay.addWidget(
                self._setting_row(title, description, toggle("notif/" + cat, True))
            )
        categories.setVisible(master.isChecked())
        notif_lay.addWidget(categories)
        col.addWidget(notif_card)
        master.toggled.connect(lambda on, box=categories: self._slide(box, on))

        self.cleanup_btn = QPushButton(make_action_icon("refresh", "#A8C7FA"), "  Retry cleanup")
        self.cleanup_btn.setIconSize(QSize(18, 18))
        self.cleanup_btn.setObjectName("OutlinedBtn")
        self.cleanup_btn.setCursor(Qt.PointingHandCursor)
        self.cleanup_btn.clicked.connect(self._retry_cleanup)
        always_on = ToggleSwitch(True)
        always_on.setEnabled(False)
        self._setting_section(
            col,
            "SAFETY AND MAINTENANCE",
            [
                self._setting_row(
                    "Always confirm deletions",
                    "Deleting items always asks first. This cannot be turned off.",
                    always_on,
                ),
                self._setting_row(
                    "Interrupted transfer cleanup",
                    "Remove leftover temporary files from transfers that were stopped unexpectedly.",
                    self.cleanup_btn,
                ),
            ],
        )
        scroll.setWidget(holder)
        outer.addWidget(scroll, 1)

        shortcut = QShortcut(QKeySequence(Qt.Key_Escape), page)
        shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self.close_settings)
        return page

    def _slide(self, box, opening):
        """Drop the notification categories down / roll them up."""
        old = getattr(self, "_slide_anim", None)
        if old is not None:
            old.stop()
        anim = QPropertyAnimation(box, b"maximumHeight", box)
        anim.setDuration(180)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        if opening:
            box.setMaximumHeight(0)
            box.show()
            anim.setStartValue(0)
            anim.setEndValue(max(1, box.sizeHint().height()))
            anim.finished.connect(lambda: box.setMaximumHeight(16777215))
        else:
            anim.setStartValue(box.height())
            anim.setEndValue(0)
            anim.finished.connect(box.hide)
        self._slide_anim = anim
        anim.start()

    def preferences(self, *_):
        if self.modal() or self.quitting or self._operation_busy:
            return
        self.progress_overlay.hide()
        self._hidden_at_open = self.settings.value("hidden", False, type=bool)
        self.cleanup_btn.setText("Retry cleanup")
        self.cleanup_btn.setEnabled(not self._busy and not self.recovering)
        self.pages.setCurrentIndex(1)

    def close_settings(self, *_):
        if self.pages.currentIndex() != 1:
            return
        self.pages.setCurrentIndex(0)
        if (
            self._refresh_on_return
            or self.settings.value("hidden", False, type=bool) != self._hidden_at_open
        ):
            self._refresh_on_return = False
            self._refresh_all()

    def _retry_cleanup(self, *_):
        if self._busy or self._operation_busy:
            return
        self.recovery(Store(), manual=True)
        if self.device_serial:
            self.recovery(self.store("remote"), manual=True)
        self.cleanup_btn.setText("Cleanup started")
        self.cleanup_btn.setEnabled(False)

    def terminal(self):
        if self.modal():
            return
        sheet = InlineDialog(
            self.centralWidget(),
            "›_   ADB activity",
            "Local session only · Commands can contain device IDs and private paths.",
            self.width() - 64,
        )
        sheet.layout().setAlignment(Qt.AlignBottom)
        sheet.card.setMinimumHeight(320)
        output = QPlainTextEdit()
        output.setObjectName("Console")
        output.setReadOnly(True)
        output.setLineWrapMode(QPlainTextEdit.NoWrap)
        sheet.card_layout.addWidget(output)

        shown = [None]

        def update():
            content = "\n".join(LOG.copy())
            if content != shown[0]:
                shown[0] = content
                output.setPlainText(content)
                output.verticalScrollBar().setValue(
                    output.verticalScrollBar().maximum()
                )

        timer = QTimer(sheet)
        timer.timeout.connect(update)
        update()
        timer.start(450)
        clear = QPushButton("Clear log")
        clear.setObjectName("TextBtn")
        clear.clicked.connect(lambda: LOG.clear())
        sheet.card_layout.addWidget(clear)
        sheet.buttons()
        sheet.run()
        timer.stop()

    def _cancel_transfer(self):
        self._cancel_requested = True
        self.notify("transfers", "info", "Cancelling transfer…")
        if self._worker:
            self._worker.cancel()
        self.transfer_status.setText("Cancelling and cleaning up…")
        self.progress_overlay.lbl_status.setText("Cancelling and cleaning up…")
        self.progress_overlay.btn_cancel.setEnabled(False)

    def _on_transfer_progress(
        self, label: str, pct: int, speed: float, text: str, data
    ):
        if pct >= 0:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(pct)
        else:
            self.progress_bar.setRange(0, 0)
        if self._cancel_requested:
            return
        done, total, elapsed, eta = data
        self.transfer_title.setText(label)
        self.transfer_percent.setText(f"{pct}%" if pct >= 0 else "—")
        amount = (
            f"{fmt_size(done)} of {fmt_size(total)}" if total > 0 else fmt_size(done)
        )
        remaining = fmt_duration(eta) if eta is not None else "Calculating…"
        self.transfer_status.setText(
            f"{amount}  ·  {speed:.1f} MB/s  ·  Elapsed {fmt_duration(elapsed)}  ·  Time remaining {remaining}"
        )
        self.progress_overlay.update_progress(pct, speed, data)


MATERIAL_DARK_QSS += """
QPushButton#IconBtn { border: 1px solid #414447; border-radius: 18px; }
QPushButton#OutlinedBtn, QPushButton#SortBtn { border: 1px solid #444746; border-radius: 18px; background-color: transparent; padding: 8px 16px; }
QPushButton#OutlinedBtn:hover, QPushButton#SortBtn:hover { background-color: #303134; }
QPushButton#OutlinedBtn:disabled, QPushButton#PrimaryBtn:disabled { background-color: #242527; color: #747775; border: 1px solid #303134; }
QLineEdit#SearchField { background-color: #282A2C; border-radius: 18px; padding: 8px 12px; }
QLabel#MetricCaption { color: #C4C7C5; font-size: 13px; }
QLabel#MetricValue, QLabel#MetricPrimary { font-size: 27px; font-weight: 600; color: #E3E3E3; }
QLabel#MetricPrimary, QLabel#RouteArrow { color: #A8C7FA; }
QLabel#RouteArrow { font-size: 23px; }
QFrame#TransferBar { background-color: #202124; border: 1px solid #343638; border-radius: 20px; }
QFrame#TransferBar[active="true"] { background-color: #242830; border: 1px solid #53647D; border-radius: 20px; }
QFrame#TransferBar[active="true"]:hover, QFrame#TransferBar[active="true"]:focus { background-color: #303947; border: 1px solid #A8C7FA; border-radius: 20px; }
QLabel#TransferIcon { background-color: #354763; color: #A8C7FA; border-radius: 21px; font-size: 23px; }
QLabel#TransferTitle { font-size: 14px; font-weight: 600; color: #E3E3E3; }
QLabel#TransferSubtitle { font-size: 12px; color: #C4C7C5; }
QLabel#TransferPercent { font-size: 19px; font-weight: 600; color: #A8C7FA; }
QLabel#TransferChevron { background-color: #354763; color: #A8C7FA; border-radius: 16px; font-size: 24px; }
QProgressBar#FooterProgress { min-height: 6px; max-height: 6px; border-radius: 3px; background-color: #444746; }
QProgressBar#FooterProgress::chunk { border-radius: 3px; background-color: #A8C7FA; }
QPushButton#SortBtn { background-color: #252629; border: 1px solid #444746; border-radius: 18px; min-height: 20px; padding: 7px 14px; }
QPushButton#SortBtn::menu-indicator { subcontrol-origin: padding; subcontrol-position: right center; right: 4px; }
QLineEdit#PathField { background-color: #131314; border: 1px solid #383A3D; border-radius: 18px; min-height: 20px; padding: 7px 14px; }
QLineEdit#PathField:focus { border: 1px solid #A8C7FA; }
QPushButton#PrimaryBtn, QPushButton#TextBtn, QPushButton#DangerTextBtn { border-radius: 18px; min-height: 20px; }
QFrame#MenuLayer { background: transparent; border: none; }
QFrame#FloatingMenu { background: #282A2C; border: 1px solid #444746; border-radius: 15px; }
QPushButton#MenuItem, QPushButton#MenuDanger { text-align: left; background: transparent; border: none; border-radius: 9px; padding: 10px 13px; min-height: 20px; }
QPushButton#MenuItem:hover, QPushButton#MenuItem:focus { background: #3B4350; }
QPushButton#MenuDanger { color: #F2B8B5; }
QPushButton#MenuDanger:hover { background: #493033; }
QPushButton#MenuItem:disabled { color: #747775; }
QPushButton#DangerBtn { background: #F2B8B5; color: #601410; border: none; border-radius: 18px; padding: 10px 18px; font-weight: 600; }
QPushButton#DangerBtn:hover { background: #FFDAD6; }
QLabel#PropertyKey { color: #C4C7C5; font-size: 13px; }
QLabel#PropertyValue { color: #E3E3E3; font-size: 13px; }
QLabel#MenuCheck { color: #A8C7FA; font-size: 16px; font-weight: 600; }
QLabel#DeleteWarning { color: #F2B8B5; font-size: 14px; font-weight: 500; }
QLabel#DeleteItems { background: #1E1F20; border-radius: 14px; padding: 14px; }
QScrollArea#DetailsScroll, QWidget#DetailsContent { background: transparent; border: none; }


"""


MATERIAL_DARK_QSS += """
QWidget#SettingsPage {background:#131314;}
QScrollArea#SettingsScroll, QWidget#SettingsHolder, QWidget#SettingsInner {background:transparent;border:none;}
QFrame#SettingsCard {background:#1E1F20;border:1px solid #2D2F31;border-radius:20px;}
QFrame#SettingRow {background:transparent;border:none;}
QLabel#SettingTitle {font-size:15px;font-weight:500;color:#E3E3E3;}
QLabel#SettingDesc {font-size:12.5px;color:#A5A8AB;}
QLabel#SectionLabel {font-size:12px;font-weight:600;color:#A8C7FA;padding:14px 4px 2px 4px;}
QTreeWidget, QPlainTextEdit {background:#17181b;color:#e3e3e3;border:1px solid #35383c;border-radius:10px;padding:8px;}
QTreeWidget::item {height:30px;}
QHeaderView::section {background:#282a2c;color:#c4c7c5;border:0;padding:8px;}
QTabBar::tab {background:#282a2c;color:#c4c7c5;padding:8px 22px;border-radius:14px;}
QTabBar::tab:selected {background:#28436a;color:#c9defe;}
QPlainTextEdit#Console {background:#090e12;color:#a4edbf;font-family:Consolas,Menlo,monospace;font-size:13px;}
"""

# Unified button styles (same height, shape and colours everywhere) and toasts.
MATERIAL_DARK_QSS += """
QPushButton#OutlinedBtn { color:#A8C7FA; background-color:transparent; border:1px solid #444746; border-radius:18px; padding:8px 18px; min-height:20px; font-weight:500; }
QPushButton#OutlinedBtn:hover { background-color:rgba(168,199,250,0.10); border:1px solid #A8C7FA; }
QPushButton#OutlinedBtn:pressed { background-color:rgba(168,199,250,0.18); }
QPushButton#OutlinedBtn:disabled { color:#747775; background-color:transparent; border:1px solid #303134; }
QPushButton#SortBtn { color:#C4C7C5; background-color:transparent; border:1px solid #444746; border-radius:18px; padding:7px 14px; min-height:20px; font-size:12px; font-weight:500; }
QPushButton#SortBtn:hover { background-color:#303134; }
QPushButton#SortBtn:pressed { background-color:#3C3F41; }
QPushButton#DangerBtn { min-height:20px; padding:8px 18px; }
QPushButton#PrimaryBtn, QPushButton#TextBtn, QPushButton#DangerTextBtn { padding:8px 18px; }
QFrame#Toast { background-color:#202B3B; border:1px solid #3F5C86; border-radius:16px; }
QFrame#Toast[kind="success"] { background-color:#1F3326; border:1px solid #3B6B4A; }
QFrame#Toast[kind="error"] { background-color:#3A2224; border:1px solid #7A3B3B; }
QFrame#Toast[kind="warning"] { background-color:#3A3220; border:1px solid #7A6530; }
QLabel#ToastText { font-size:13px; color:#E3E3E3; background:transparent; }
QPushButton#ToastClose { background:transparent; border:none; border-radius:14px; padding:0px; min-height:0px; }
QPushButton#ToastClose:hover { background-color:rgba(255,255,255,0.12); }
QPushButton#ToastClose:focus { border:1px solid #A8C7FA; }
"""


class StudioApplication(QApplication):
    def event(self, event):
        if event.type() == QEvent.Type.Quit:
            for window in self.topLevelWidgets():
                if isinstance(window, MainWindow) and getattr(window, "_busy", False):
                    event.ignore()
                    window.close()
                    return True
        return super().event(event)


def main():
    app = StudioApplication(sys.argv)
    app.setApplicationName("ADB Studio")
    app.setStyle(QStyleFactory.create("Fusion"))
    app.setStyleSheet(MATERIAL_DARK_QSS)
    journal = state_dir()
    journal.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(journal / "studio.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        print(
            "ADB Studio is already running or recovery storage is locked",
            file=sys.stderr,
        )
        return
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()