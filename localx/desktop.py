"""ULTRON X Windows tray host. The sign-in listener can run without a dashboard."""
import ctypes
from pathlib import Path
import socket
import sys
import threading

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W, QtNetwork as N
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEnginePermission,
    QWebEngineSettings, QWebEngineUrlRequestInterceptor)
import app
import wake

PIPE = 'UltronX.Desktop.' + Path.home().name


class LocalOnly(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        url = info.requestUrl()
        if url.scheme() not in ('blob', 'data', 'about') and not local(url):
            info.block(True)


def local(url):
    return url.scheme() == 'http' and url.host() == app.HOST and url.port() == app.PORT


class Orb(W.QLabel):
    def __init__(self, host):
        super().__init__(None, C.Qt.Tool | C.Qt.FramelessWindowHint | C.Qt.WindowStaysOnTopHint)
        self.setAttribute(C.Qt.WA_TranslucentBackground)
        self.host = host
        self.setFixedSize(100, 100)
        area = W.QApplication.primaryScreen().availableGeometry()
        self.move(area.right()-120, area.bottom()-130)
        self.anim = G.QMovie(str(app.ROOT/'src/ultron/widget_orb/idle.webp'))
        self.anim.setScaledSize(self.size())
        self.setMovie(self.anim)
        self.anim.start()
        self.setCursor(C.Qt.PointingHandCursor)
        self.badge = W.QLabel(self)
        self.badge.setGeometry(8, 80, 84, 19)
        self.badge.setAlignment(C.Qt.AlignCenter)

    def mousePressEvent(self, event):
        if event.button() == C.Qt.RightButton:
            self.host.menu.popup(event.globalPosition().toPoint())
        self.origin = event.globalPosition().toPoint()
        self.start = self.pos()

    def mouseMoveEvent(self, event):
        if event.buttons() & C.Qt.LeftButton:
            self.move(self.start + (event.globalPosition().toPoint()-self.origin))

    def mouseReleaseEvent(self, event):
        if event.button() == C.Qt.LeftButton and (event.globalPosition().toPoint()-self.origin).manhattanLength() < 6:
            self.host.open()


class Host(W.QMainWindow):
    heard = C.Signal(object)
    state = C.Signal(object, str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle('ULTRON X')
        area = W.QApplication.primaryScreen().availableGeometry()
        self.resize(min(1170,area.width()-40), min(780,area.height()-70))
        self.setMinimumSize(420, 440)
        self.setStyleSheet('QMainWindow { background:#080d15 }')
        self.view = self.server = self.child = self.worker = self.cancel = None
        self.ending = False
        self.settings = C.QSettings(str(app.DATA/'desktop.ini'), C.QSettings.IniFormat)
        self.tray = W.QSystemTrayIcon(W.QApplication.windowIcon(), self)
        self.menu = W.QMenu(self)
        self.menu.addAction('Open ULTRON X', self.open)
        self.mic = self.menu.addAction('Listen for “Open Ultron” when hidden')
        self.mic.setCheckable(True)
        self.mic.setChecked(self.settings.value('listen', True, type=bool))
        self.mic.toggled.connect(self.configure)
        self.widget = self.menu.addAction('Show floating orb')
        self.widget.setCheckable(True)
        self.widget.setChecked(self.settings.value('orb', True, type=bool))
        self.widget.toggled.connect(self.configure)
        self.menu.addSeparator()
        self.menu.addAction('Quit ULTRON X', self.quit_desktop)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.activate)
        self.tray.messageClicked.connect(self.open)
        self.tray.show()
        self.orb = Orb(self)
        self.heard.connect(self.on_wake)
        self.state.connect(self.indicate)
        self.indicate(None, 'Mic off')
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.reminders)
        self.timer.start(15000)
        self.notified = set()

    def reminders(self):
        with app.db() as db:
            due = set(tuple(r) for r in db.execute('SELECT id,due FROM items WHERE due BETWEEN 1 AND ?', (int(app.time.time()),)))
        if due - self.notified and not self.isVisible():
            self.tray.showMessage('ULTRON X', 'A reminder is due. Open ULTRON X to review.')
        self.notified = due

    def activate(self, reason):
        if reason == W.QSystemTrayIcon.Trigger:
            self.open()

    def configure(self):
        self.settings.setValue('listen', self.mic.isChecked())
        self.settings.setValue('orb', self.widget.isChecked())
        self.settings.sync()
        self.background()

    def indicate(self, token, text):
        if token is not self.cancel:
            return
        self.orb.badge.setText(text)
        color = '#62ffcb' if text == 'Listening' else '#ffd0ad'
        self.orb.badge.setStyleSheet(f'background:#101b29;color:{color};border-radius:8px;font:600 11px "Segoe UI"')
        self.tray.setToolTip('ULTRON X · Wake mic: '+text)
        self.orb.setToolTip('ULTRON X · '+text+' · Right-click for controls')
        if text == 'Mic error':
            self.tray.showMessage('ULTRON X', 'Check Windows microphone access and your input device. Toggle listening to retry.')

    def pause(self):
        if self.cancel:
            self.cancel.set()
            self.cancel = None
        self.indicate(None, 'Mic off')

    def background(self):
        hidden = not self.isVisible() or self.isMinimized()
        self.orb.setVisible(hidden and self.widget.isChecked())
        self.orb.anim.setPaused(not self.orb.isVisible())
        if self.ending or not hidden or not self.mic.isChecked():
            self.pause()
            return
        if self.cancel:
            return
        if self.worker and self.worker.is_alive():
            C.QTimer.singleShot(250, self.background)
            return
        token = self.cancel = threading.Event()
        self.indicate(token, 'Starting')
        def run():
            try:
                wake.listen(token, lambda s: self.state.emit(token, s), lambda: self.heard.emit(token))
            except Exception:
                self.state.emit(token, 'Mic error')
        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def on_wake(self, token):
        if self.cancel is token and not token.is_set():
            self.open()

    def open(self):
        self.pause()
        self.orb.hide()
        self.orb.anim.setPaused(True)
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        if self.server:
            return
        self.setCentralWidget(W.QLabel('    Starting ULTRON X…'))
        self.sock = socket.socket()
        self.sock.bind((app.HOST, 0))
        app.PORT = self.sock.getsockname()[1]
        self.sock.listen(16)
        config = app.uvicorn.Config(app.app, log_config=None, access_log=False, proxy_headers=False)
        self.server = app.uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, kwargs={'sockets':[self.sock]}, daemon=True)
        self.thread.start()
        try:
            self.child = app.start_ollama()
        except OSError:
            self.tray.showMessage('ULTRON X', 'Could not start Ollama. Local tools are still available.')
        self.ready()

    def ready(self):
        if self.ending:
            return
        if not self.server.started:
            if not self.thread.is_alive():
                W.QMessageBox.critical(self, 'ULTRON X', 'Local service failed to start. Quit and reopen ULTRON X.')
                return
            C.QTimer.singleShot(60, self.ready)
            return
        self.view = QWebEngineView(self)
        self.setCentralWidget(self.view)
        page = self.view.page()
        page.setBackgroundColor(G.QColor('#080d15'))
        self.guard = LocalOnly(self)
        page.setUrlRequestInterceptor(self.guard)
        page.settings().setAttribute(QWebEngineSettings.ScreenCaptureEnabled, True)
        page.settings().setAttribute(QWebEngineSettings.JavascriptCanOpenWindows, False)
        page.settings().setAttribute(QWebEngineSettings.JavascriptCanAccessClipboard, True)
        page.permissionRequested.connect(self.permission)
        page.desktopMediaRequested.connect(self.capture)
        page.profile().downloadRequested.connect(self.download)
        self.view.setContextMenuPolicy(C.Qt.NoContextMenu)
        self.view.setUrl(C.QUrl(f'http://{app.HOST}:{app.PORT}/#{app.TOKEN}'))

    def permission(self, request):
        kinds = QWebEnginePermission.PermissionType
        if self.isVisible() and local(request.origin()) and request.permissionType() in (
                kinds.MediaAudioCapture, kinds.DesktopVideoCapture):
            request.grant()
        else:
            request.deny()

    def capture(self, request):
        choices = []
        for label, model, select in [('Window',request.windowsModel(),request.selectWindow),
                                     ('Display',request.screensModel(),request.selectScreen)]:
            for n in range(model.rowCount()):
                index = model.index(n,0)
                choices.append((f'{label} {n+1}: {index.data()}',select,C.QPersistentModelIndex(index)))
        if self.isVisible() and choices:
            names = [x[0] for x in choices]
            name, ok = W.QInputDialog.getItem(self, 'ULTRON X', 'Read one frame from:', names, 0, False)
            if ok:
                _, select, index = choices[names.index(name)]
                if index.isValid():
                    select(C.QModelIndex(index))
                    return
        request.cancel()

    def download(self, request):
        if request.page() != self.view.page() or not request.suggestedFileName().endswith('.glb'):
            request.cancel()
            return
        path, _ = W.QFileDialog.getSaveFileName(self, 'Export pavilion', 'pavilion.glb', '3D model (*.glb)')
        if path and path.lower().endswith('.glb'):
            request.setDownloadDirectory(str(Path(path).parent))
            request.setDownloadFileName(Path(path).name)
            request.accept()

    def closeEvent(self, event):
        if self.ending:
            event.accept()
            return
        event.ignore()
        self.hide()
        self.background()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == C.QEvent.WindowStateChange and hasattr(self,'orb'):
            self.background()

    def quit_desktop(self):
        self.ending = True
        C.QCoreApplication.exit(0)

    def shutdown(self):
        self.ending = True
        self.pause()
        self.orb.hide()
        self.tray.hide()
        if self.server:
            self.server.should_exit = True
            self.thread.join(2)
            self.sock.close()
        if self.child and self.child.poll() is None:
            self.child.terminate()
        if self.worker:
            self.worker.join(1)


def main():
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('UltronX.Desktop')
    qt = W.QApplication([sys.argv[0]])
    qt.setApplicationName('ULTRON X')
    qt.setQuitOnLastWindowClosed(False)
    qt.setWindowIcon(G.QIcon(str(HERE/'ultron.ico')))
    pipe = N.QLocalServer()
    pipe.setSocketOptions(N.QLocalServer.UserAccessOption)
    peer = N.QLocalSocket()
    peer.connectToServer(PIPE)
    if peer.waitForConnected(500):
        peer.disconnectFromServer()
        return
    if not pipe.listen(PIPE):
        raise RuntimeError('Cannot register the desktop instance.')
    app.init()
    host = Host()
    def reopen():
        while pipe.hasPendingConnections():
            pipe.nextPendingConnection().deleteLater()
        host.open()
    pipe.newConnection.connect(reopen)
    qt.aboutToQuit.connect(host.shutdown)
    if '--tray' in sys.argv:
        host.background()
    else:
        host.open()
    qt.exec()


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(None, f'Startup failed: {type(exc).__name__}. See ULTRON-X.md.', 'ULTRON X', 16)
        raise
