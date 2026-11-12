"""Optional Qt status indicator. Synchronization stays in the separate runner."""

import html
import json
import os
import signal
import sys
import time

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Qt, QRectF
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPixmap, QPalette
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from .config import ConfigError
from .logging import get_cli_logger
from .runtime import current_command
from .tray_control import tray_lock, TrayAlreadyRunning
from .tray_status import LABELS, TraySnapshot, summarize

COLORS = {
    'attention': '#cf3345',
    'syncing': '#287bd1',
    'retrying': '#b77a10',
    'warning': '#b77a10',
    'paused': '#8c6bb1',
    'stopped': '#66717e',
    'idle': '#25835c',
}
BADGES = {'attention': '!', 'syncing': '↻', 'retrying': '…',
          'warning': '!', 'paused': 'Ⅱ', 'stopped': '−', 'idle': '✓'}


def status_icon(state):
    """Paint several native icon sizes so the tray stays sharp at desktop scale."""
    icon = QIcon()
    for size in (16, 22, 32, 48, 64):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(size / 32, size / 32)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS[state]))
        painter.drawEllipse(QRectF(1, 1, 30, 30))
        cloud = QPainterPath()
        cloud.moveTo(8, 21)
        cloud.cubicTo(2, 21, 2, 12, 8, 12)
        cloud.cubicTo(9, 5, 19, 4, 22, 12)
        cloud.cubicTo(29, 10, 30, 21, 24, 21)
        cloud.closeSubpath()
        painter.setBrush(QColor('white'))
        painter.drawPath(cloud)
        painter.setBrush(QColor(COLORS[state]))
        painter.drawEllipse(QRectF(16, 16, 15, 15))
        painter.setPen(QColor('white'))
        font = QFont('Sans Serif')
        font.setPixelSize(13)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(QRectF(16, 15, 15, 16), Qt.AlignmentFlag.AlignCenter, BADGES[state])
        painter.end()
        icon.addPixmap(pixmap)
    return icon


class TrayMonitor(QObject):
    """Poll status asynchronously so corrupt or locked configuration cannot freeze Qt."""

    def __init__(self, paths, app):
        super().__init__(app)
        self.paths = paths
        # Capture the stable launcher name while this installation is active.
        # Following that same link on later polls survives a tool reinstall.
        self.command = current_command()
        self.app = app
        self.tray = QSystemTrayIcon(self)
        self.menu = QMenu()
        # Status rows are intentionally non-actionable, but should retain
        # normal text contrast instead of looking like unavailable controls.
        color = self.menu.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.Text).name()
        self.menu.setStyleSheet(f'QMenu::item:disabled {{ color: {color}; }}')
        self.tray.setContextMenu(self.menu)
        self.icons = {state: status_icon(state) for state in LABELS}
        self.snapshot = None
        self.process = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert('XDG_STATE_HOME', str(paths.state.parent))
        environment.insert('XDG_CACHE_HOME', str(paths.cache.parent))
        self.process.setProcessEnvironment(environment)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.process_error)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.timed_out)
        self.poll = QTimer(self)
        self.poll.setInterval(2000)
        self.poll.timeout.connect(self.refresh)
        self.update(TraySnapshot('warning', 'Reading sync status'))

    def update(self, snapshot):
        if snapshot == self.snapshot:
            return
        self.snapshot = snapshot
        self.tray.setIcon(self.icons[snapshot.state])
        lines = ['Reicloud — ' + snapshot.title]
        for job in snapshot.jobs:
            line = job.name + ': ' + job.details[0]
            if job.state in ('attention', 'retrying', 'warning'):
                line += ' — ' + job.details[1][:180]
            lines.append(line)
        self.tray.setToolTip('<qt>' + '<br>'.join(html.escape(line) for line in lines) + '</qt>')

        # Rebuild only when data changes, and leave an open menu intact until
        # it closes. Clearing an open QMenu can discard keyboard navigation.
        if not self.menu.isVisible():
            self.populate_menu()

    def populate_menu(self):
        self.menu.clear()
        self.menu.addAction('Reicloud — ' + self.snapshot.title).setEnabled(False)
        for job in self.snapshot.jobs:
            submenu = self.menu.addMenu(job.name.replace('&', '&&'))
            submenu.setToolTipsVisible(True)
            for detail in job.details:
                # Paths and provider diagnostics can be very long. Keep the
                # menu within a laptop screen and expose full text on hover.
                label = detail if len(detail) <= 90 else detail[:87] + '…'
                action = submenu.addAction(label.replace('&', '&&'))
                action.setToolTip(html.escape(detail))
                action.setEnabled(False)
        self.menu.addSeparator()
        self.menu.addAction('Quit status indicator', self.app.quit)

    def refresh(self):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        # The selected launcher and explicit paths keep this observer on its
        # own profile even if PATH or the ambient rclone environment changes.
        self.process.start(self.command[0], [*self.command[1:], '--config-dir',
                                            str(self.paths.config), 'status', '--json'])
        self.timeout.start(5000)

    def finished(self, code, exit_status):
        self.timeout.stop()
        output = bytes(self.process.readAllStandardOutput()).decode('utf-8', errors='replace')
        self.process.readAllStandardError()
        if exit_status != QProcess.ExitStatus.NormalExit or code:
            self.update(TraySnapshot('attention', 'Cannot read status; check reicloud status'))
            return
        try:
            snapshot = summarize(json.loads(output))
        except (ValueError, TypeError, KeyError):
            snapshot = TraySnapshot('attention', 'Invalid status response; check reicloud status')
        self.update(snapshot)

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.timeout.stop()
            self.update(TraySnapshot('attention', 'Cannot start status reader'))

    def timed_out(self):
        self.process.kill()
        self.update(TraySnapshot('attention', 'Status reader timed out'))

    def close(self):
        self.poll.stop()
        self.timeout.stop()
        # This process only reads status. Killing it cannot interrupt a sync.
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
        self.tray.hide()
        self.menu.close()


def run_tray(paths, *, wait_for_tray=False):
    if not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
        raise ConfigError('Run reicloud tray inside a graphical desktop session.')
    try:
        with tray_lock(paths):
            paths.load()
            return run_event_loop(paths, wait_for_tray=wait_for_tray)
    except TrayAlreadyRunning:
        get_cli_logger().info('Tray indicator is already running.')
        return 0


def run_event_loop(paths, *, wait_for_tray=False):
    app = QApplication([sys.argv[0]])
    app.setApplicationName('Reicloud')
    app.setQuitOnLastWindowClosed(False)
    host_available = QSystemTrayIcon.isSystemTrayAvailable()
    if not host_available and not wait_for_tray:
        raise ConfigError('No system tray is available. Enable tray support in your desktop session.')
    # Desktop panels may appear after XDG autostart launches the application.
    # Qt adds a visible tray icon when a host appears. Keep its event loop
    # alive while waiting, with a bound for desktops that have no tray host.
    host_timer = QTimer(app)
    deadline = time.monotonic() + 60

    def check_host():
        if QSystemTrayIcon.isSystemTrayAvailable():
            host_timer.stop()
        elif time.monotonic() >= deadline:
            get_cli_logger().error('No desktop tray host appeared within 60 seconds.')
            host_timer.stop()
            app.exit(1)
    if wait_for_tray:
        if not host_available:
            get_cli_logger().info('Waiting for the desktop tray host to become available.')
        host_timer.timeout.connect(check_host)
        host_timer.start(1000)
    monitor = TrayMonitor(paths, app)
    monitor.menu.aboutToShow.connect(monitor.populate_menu)
    app.aboutToQuit.connect(monitor.close)
    previous = {}
    # A timer keeps Python handling SIGINT while Qt owns the event loop.
    for sig in (signal.SIGINT, signal.SIGTERM):
        previous[sig] = signal.signal(sig, lambda *_: app.quit())
    monitor.tray.show()
    monitor.poll.start()
    monitor.refresh()
    get_cli_logger().info('Tray status indicator started.')
    try:
        return app.exec()
    finally:
        host_timer.stop()
        monitor.close()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
