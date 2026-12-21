"""Nitrokey Connector Deployment Wizard.

Place this file beside the existing deploy.py and optional logo.svg.
The deployment engine is imported only at startup and is never modified.
"""
from __future__ import annotations

import sys
import threading
import multiprocessing as mp
import pickle
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import Any

from PySide6 import QtCore as C, QtGui as G, QtWidgets as W, QtSvg

Qt = C.Qt
TITLE = "Nitrokey Connector Deployment Wizard"
HERE = Path(__file__).resolve().parent

# SVG artwork is embedded; the supplied square Nitrokey logo is loaded separately.
AZURE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96">
<defs><linearGradient id="a" x1=".15" y1="0" x2=".85" y2="1">
<stop stop-color="#114A8B"/><stop offset="1" stop-color="#0669BC"/></linearGradient>
<linearGradient id="b" x1="0" y1="0" x2="1" y2="1">
<stop stop-color="#3CCBF4"/><stop offset="1" stop-color="#0078D4"/></linearGradient></defs>
<path d="M31 6H58L31 86H8Q3 86 5 81Z" fill="url(#a)"/>
<path d="M25 56H76L91 80Q95 86 88 86H53Z" fill="#0078D4"/>
<path d="M40 6H65L92 80Q95 86 89 86H65Q62 86 60 82L35 9Q34 6 40 6Z" fill="url(#b)"/>
</svg>"""
MICROSOFT_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
<rect x="1" y="1" width="14" height="14" fill="#F25022"/>
<rect x="17" y="1" width="14" height="14" fill="#7FBA00"/>
<rect x="1" y="17" width="14" height="14" fill="#00A4EF"/>
<rect x="17" y="17" width="14" height="14" fill="#FFB900"/>
</svg>"""
PATHS = {
    "deploy": '<path d="M7 18H5a4 4 0 0 1-.3-8A7 7 0 0 1 18 8.7a4.7 4.7 0 0 1 1 9.3h-2M12 21V12m-4 4 4-4 4 4"/>',
    "rollback": '<path d="M4 10h10a6 6 0 1 1 0 12H8M4 10l5-5m-5 5 5 5"/>',
    "update": '<circle cx="7.5" cy="7.5" r="5"/><path d="M11 11L21 21M15 15L18 12M18 18L21 15"/>',
    "selection": '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6m-6 4h6m-6 4h3"/>',
    "copy": '<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/>',
    "success": '<circle cx="12" cy="12" r="10"/><path d="m7 12 3 3 7-7"/>',
    "warning": '<path d="M12 3 22 21H2Z"/><path d="M12 9v5"/><circle cx="12" cy="17.5" r=".65"/>',
    "info": '<circle cx="12" cy="12" r="10"/><path d="M12 11v6"/><circle cx="12" cy="7" r=".6"/>',
    "finish": '<circle cx="12" cy="12" r="10"/><path d="M8 12h8m-3-3 3 3-3 3"/>',
    "next": '<path d="m9 5 7 7-7 7"/>',
}
PLACEHOLDER_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96">
<path d="M48 6 83 21v25c0 19-13 34-35 44C26 80 13 65 13 46V21Z" fill="none" stroke="#c80636" stroke-width="6" stroke-linejoin="round"/>
<g fill="none" stroke="#c80636" stroke-width="5" stroke-linecap="round"><circle cx="43" cy="40" r="12"/><path d="m52 49 16 16m-6-6-6 6"/></g></svg>"""


def svg_pixmap(svg: str | bytes, size: int, right_padding: int = 0) -> G.QPixmap:
    data = svg.encode() if isinstance(svg, str) else svg
    renderer = QtSvg.QSvgRenderer(C.QByteArray(data))
    if not renderer.isValid():
        return G.QPixmap()
    # Render at high resolution for crisp icons on high-DPI screens.
    dpr = max(1.0, W.QApplication.instance().devicePixelRatio())
    pixmap = G.QPixmap(round((size + right_padding)*dpr), round(size*dpr))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = G.QPainter(pixmap)
    painter.setRenderHint(G.QPainter.RenderHint.Antialiasing)
    native = renderer.defaultSize()
    aspect = native.width()/native.height() if native.height() > 0 and native.width() > 0 else 1
    pixels = size*dpr
    w, h = (pixels, pixels/aspect) if aspect >= 1 else (pixels*aspect, pixels)
    renderer.render(painter, C.QRectF((pixels-w)/2, (pixels-h)/2, w, h))
    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


def outline(name: str, color: str, size: int) -> G.QPixmap:
    return svg_pixmap(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{PATHS[name]}</svg>', size)


def label(text="", name="", wrap=False):
    widget = W.QLabel()
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setText(text)
    if name:
        widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def heading(text, points=20):
    widget = label(text, wrap=True)
    font = widget.font()
    font.setPointSize(points)
    font.setWeight(G.QFont.Weight.DemiBold)
    widget.setFont(font)
    return widget


@dataclass
class Request:
    kind: str
    payload: Any
    ready: threading.Event = field(default_factory=threading.Event)
    answer: Any = None

    def resolve(self, answer):
        if not self.ready.is_set():
            self.answer = answer
            self.ready.set()


@dataclass
class Outcome:
    operation: str
    state: str
    detail: str = ""
    app_url: str = ""


class NavigationCancelled(Exception):
    """Internal wizard navigation; never a response to an engine callback."""

    def __init__(self, action):
        self.action = action


class Workflow:
    """Synchronous orchestration derived from the supplied CLI, not deploy.py."""

    def __init__(self, engine, ui):
        self.engine = engine
        self.ui = ui

    def authenticate(self, operation):
        while True:
            action = self.ui.prompt_auth("azure", operation)
            if action != "login":
                raise NavigationCancelled(action)
            azure = self.engine.login()
            action = self.ui.prompt_auth("entra", operation)
            if action == "back":
                # No deployment has started. Re-authenticate Azure on request.
                continue
            if action != "login":
                raise NavigationCancelled(action)
            entra = self.engine.login_entra()
            return azure, entra

    def rollback(self):
        return self.tenant_operation("rollback")

    def tenant_operation(self, operation):
        params = self.engine.login_required_for_rollback()
        if params is None:
            azure, entra = self.authenticate(operation)
            credential, subscription_id, _, _, azure_tenant = azure
            entra_credential, entra_tenant = entra
        else:
            credential, entra_credential, subscription_id, azure_tenant, entra_tenant = params
        self.ui.progress(operation)
        routine = (self.engine.perform_rollback if operation == "rollback"
                   else self.engine.update_cross_tenant_secrets)
        result = routine(
            credential, entra_credential, subscription_id, azure_tenant, entra_tenant
        )
        if operation == "update":
            return Outcome(operation, "finished" if result is None else "success" if result is True else "not_confirmed" if result is False else "finished")
        # The CLI has no explicit success/cancellation result for rollback.
        # A normal None return alone cannot distinguish success from a declined
        # or partially unsuccessful rollback. Never parse the log to guess.
        if result is True:
            return Outcome("rollback", "success")
        if result is False:
            return Outcome("rollback", "not_confirmed")
        return Outcome("rollback", "finished")

    def run(self, operation):
        try:
            self.engine.init_credentials()
            self.engine.enable_ui(
                self.ui.show, self.ui.show_status, self.ui.choose_menu, self.ui.choose_bool
            )
            if operation in ("rollback", "update"):
                return self.tenant_operation(operation)
            try:
                azure, entra = self.authenticate("deploy")
                credential, subscription_id, subscription_client, suffix, azure_tenant = azure
                entra_credential, entra_tenant = entra
                self.deployment_started = True
                self.ui.progress("deploy")
                app_url = self.engine.deploy_connector(
                    subscription_client, suffix, credential, entra_credential,
                    subscription_id, azure_tenant, entra_tenant
                )
                return Outcome("deploy", "success", app_url=app_url or "")
            except NavigationCancelled:
                raise
            except Exception as exc:
                self.ui.show(f"Deployment failed: {exc}")
                if not getattr(self, "deployment_started", False):
                    return Outcome("deploy", "failed", str(exc))
                self.ui.progress("deploy")
                if self.ui.choose_bool("Nitrokey Connector deployment failed. Rollback?"):
                    try:
                        return self.rollback()
                    except NavigationCancelled as nav:
                        if nav.action == "back":
                            return Outcome("deploy", "failed", str(exc))
                        raise
                    except Exception as rollback_exc:
                        self.ui.show(f"Rollback failed: {rollback_exc}")
                        return Outcome("rollback", "failed", str(rollback_exc))
                return Outcome("deploy", "failed", str(exc))
        except NavigationCancelled as nav:
            return Outcome(operation, nav.action)
        except Exception as exc:
            self.ui.show(f"{'Rollback' if operation == 'rollback' else 'Operation'} failed: {exc}")
            return Outcome(operation, "failed", str(exc))


class ProcessUI:
    def __init__(self, conn):
        self.conn = conn
        self.lock = threading.Lock()

    def send(self, kind, value):
        with self.lock:
            self.conn.send((kind, value))

    def show(self, s):
        self.send("log", str(s))

    def show_status(self, s):
        self.send("status", str(s))

    def request(self, kind, payload):
        with self.lock:
            self.conn.send(("request", (kind, payload)))
            return self.conn.recv()

    def choose_menu(self, options, title):
        options = [str(o) for o in options]
        if not options:
            raise ValueError("No options available for: " + str(title))
        return int(self.request("menu", (options, str(title))))

    def choose_bool(self, title):
        return bool(self.request("bool", str(title)))

    def prompt_auth(self, provider, operation):
        return self.request("auth", (provider, operation))

    def progress(self, operation):
        # Acknowledge the transition before any cloud mutation starts.
        self.request("progress", operation)


class RemoteRef:
    def __init__(self, key):
        self.key = key


class RemoteObject:
    """Keep SDK objects in the parent; forward their public operations."""
    def __init__(self, bridge, key):
        self._bridge = bridge
        self._key = key

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return self._bridge.call("attr", self._key, name)

    def __call__(self, *args, **kwargs):
        return self._bridge.call("call", self._key, args, kwargs)

    def __iter__(self):
        return self._bridge.call("iter", self._key)

    def __next__(self):
        return self._bridge.call("next", self._key)


class EngineBridge:
    def __init__(self, conn, ui, engine):
        self.conn, self.ui, self.engine = conn, ui, engine
        self.lock = threading.RLock()

    def decode(self, value):
        if isinstance(value, RemoteRef):
            return RemoteObject(self, value.key)
        if type(value) is tuple:
            return tuple(self.decode(v) for v in value)
        return value

    def call(self, *args):
        with self.lock:
            self.conn.send(args)
            while True:
                kind, value = self.conn.recv()
                if kind == "callback":
                    name, params = value
                    self.conn.send(getattr(self.ui, name)(*params))
                elif kind == "error":
                    if isinstance(value, BaseException):
                        raise value
                    raise RuntimeError(value)
                else:
                    return self.decode(value)

    def init_credentials(self):
        self.call("init")
        self.engine.init_credentials()

    def enable_ui(self, *callbacks):
        self.engine.enable_ui(*callbacks)

    def login(self):
        return self.call("login")

    def login_entra(self):
        return self.call("login_entra")

    def login_required_for_rollback(self):
        return self.call("rollback_params")

    def __getattr__(self, name):
        return getattr(self.engine, name)


class AuthCache:
    """Session-only authentication state, owned by the GUI process."""
    def __init__(self, engine):
        self.engine = engine
        self.azure = self.entra = None
        self.objects = {}
        self.serial = 0
        self.initialized = False
        self.lock = threading.Lock()

    def ref(self, value):
        self.serial += 1
        self.objects[self.serial] = value
        return RemoteRef(self.serial)

    def encode(self, value):
        if type(value) is tuple:
            return tuple(self.encode(v) for v in value)
        if callable(value) or hasattr(value, "__next__"):
            return self.ref(value)
        try:
            pickle.dumps(value)
        except Exception:
            return self.ref(value)
        return value

    def serve(self, conn, cancelled):
        def callback(name):
            def invoke(*args):
                if cancelled.is_set():
                    raise RuntimeError("Authentication cancelled")
                conn.send(("callback", (name, args)))
                return conn.recv()
            return invoke
        try:
            while not cancelled.is_set():
                request = conn.recv()
                op, *args = request
                try:
                    with self.lock:
                        if cancelled.is_set():
                            return
                        if op == "init":
                            if not self.initialized:
                                self.engine.init_credentials()
                                self.initialized = True
                            self.engine.enable_ui(*(callback(n) for n in ("show", "show_status", "choose_menu", "choose_bool")))
                            result = None
                        elif op == "login":
                            self.azure = self.entra = None
                            credential, sub, client, suffix, tenant = self.engine.login()
                            if cancelled.is_set():
                                return
                            self.azure = (self.ref(credential), sub, self.ref(client), suffix, tenant)
                            result = self.azure
                        elif op == "login_entra":
                            credential, tenant = self.engine.login_entra()
                            if cancelled.is_set():
                                return
                            self.entra = (self.ref(credential), tenant)
                            result = self.entra
                        elif op == "rollback_params":
                            if self.azure is not None and self.entra is not None:
                                cred, sub, _, _, tenant = self.azure
                                entra, entra_tenant = self.entra
                                result = (cred, entra, sub, tenant, entra_tenant)
                            else:
                                params = self.engine.login_required_for_rollback()
                                if params is None:
                                    result = None
                                else:
                                    cred, entra, sub, tenant, entra_tenant = params
                                    result = (self.ref(cred), self.ref(entra), sub, tenant, entra_tenant)
                        else:
                            obj = self.objects[args[0]]
                            if op == "attr":
                                result = self.encode(getattr(obj, args[1]))
                            elif op == "call":
                                result = self.encode(obj(*args[1], **args[2]))
                            elif op == "iter":
                                result = self.ref(iter(obj))
                            elif op == "next":
                                result = self.encode(next(obj))
                            else:
                                raise ValueError(op)
                    conn.send(("result", result))
                except Exception as exc:
                    try:
                        pickle.dumps(exc)
                        error = exc
                    except Exception:
                        error = str(exc)
                    conn.send(("error", error))
        except (EOFError, OSError):
            pass
        finally:
            conn.close()


def engine_process(conn, operation, auth_conn):
    ui = ProcessUI(conn)
    try:
        import deploy
        outcome = Workflow(EngineBridge(auth_conn, ui, deploy), ui).run(operation)
        ui.send("outcome", outcome)
    except Exception as exc:
        ui.send("outcome", Outcome(operation, "failed", str(exc)))
    finally:
        auth_conn.close()
        conn.close()


class Worker(C.QObject):
    event = C.Signal(str, object)
    finished = C.Signal()

    def __init__(self, engine, operation, auth_cache):
        super().__init__()
        self.operation = operation
        self.outcome = None
        ctx = mp.get_context("spawn")
        self.conn, child = ctx.Pipe()
        self.child = child
        self.auth_parent, self.auth_child = ctx.Pipe()
        self.auth_cancelled = threading.Event()
        self.auth_thread = threading.Thread(target=auth_cache.serve, args=(self.auth_parent, self.auth_cancelled), daemon=True)
        self.process = ctx.Process(target=engine_process, args=(child, operation, self.auth_child))
        self.timer = C.QTimer(self)
        self.timer.setInterval(25)
        self.timer.timeout.connect(self.poll)
        self.stopped = False

    def start(self):
        self.process.start()
        self.child.close()
        self.auth_child.close()
        self.auth_thread.start()
        self.timer.start()

    def poll(self):
        if self.stopped:
            return
        try:
            for _ in range(100):
                if not self.conn.poll():
                    break
                kind, value = self.conn.recv()
                if kind == "outcome":
                    self.outcome = value
                elif kind == "request":
                    request_kind, payload = value
                    if request_kind == "progress":
                        self.event.emit("progress", payload)
                        if not self.stopped:
                            self.conn.send(True)
                    else:
                        req = Request(request_kind, payload)
                        req.resolve = self.reply
                        self.event.emit("request", req)
                    if self.stopped:
                        return
                else:
                    self.event.emit(kind, value)
        except (EOFError, OSError):
            pass
        if not self.stopped and not self.process.is_alive():
            self.stop()
            self.finished.emit()

    def reply(self, answer):
        if not self.stopped:
            self.conn.send(answer)

    def stop(self):
        self.stopped = True
        self.auth_cancelled.set()
        self.timer.stop()
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(1)
            if self.process.is_alive():
                self.process.kill()
        self.process.join()
        self.conn.close()
        self.process.close()


class BusyBar(W.QWidget):
    """Indeterminate sliding segment; pausing really freezes its animation."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(9)
        self.setSizePolicy(W.QSizePolicy.Policy.Expanding, W.QSizePolicy.Policy.Fixed)
        self.phase = 0
        self.track = G.QColor("#d0d7de")
        self.fill = G.QColor("#c0392b")
        self.timer = C.QTimer(self, interval=16)
        self.timer.timeout.connect(self.advance)
        self.clock = C.QElapsedTimer()

    def advance(self):
        elapsed = self.clock.restart()
        self.phase = (self.phase + elapsed/1750.0) % 2.0
        self.update()

    def running(self, active):
        if active and not self.timer.isActive():
            self.clock.start()
            self.timer.start()
        elif not active:
            self.timer.stop()
        self.update()

    def paintEvent(self, event):
        painter = G.QPainter(self)
        painter.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        track = C.QRectF(self.rect())
        radius = track.height()/2
        painter.setBrush(self.track)
        painter.drawRoundedRect(track, radius, radius)
        width = track.width()*0.26
        fraction = self.phase if self.phase <= 1 else 2-self.phase
        # Smooth reversal without inventing a completion percentage.
        fraction = fraction*fraction*(3-2*fraction)
        painter.setBrush(self.fill)
        painter.drawRoundedRect(C.QRectF((track.width()-width)*fraction, 0, width, track.height()), radius, radius)


class ArrowComboBox(W.QComboBox):
    """Theme-aware standard triangle that remains visible with custom QSS."""

    def paintEvent(self, event):
        super().paintEvent(event)
        opt = W.QStyleOptionComboBox()
        self.initStyleOption(opt)
        rect = self.style().subControlRect(W.QStyle.ComplexControl.CC_ComboBox, opt,
                                          W.QStyle.SubControl.SC_ComboBoxArrow, self)
        center = rect.center()
        painter = G.QPainter(self)
        painter.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.palette().color(G.QPalette.ColorRole.ButtonText))
        painter.drawPolygon(G.QPolygonF([
            C.QPointF(center.x()-4, center.y()-2),
            C.QPointF(center.x()+4, center.y()-2),
            C.QPointF(center.x(), center.y()+3),
        ]))


class Wizard(W.QMainWindow):
    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self.auth_cache = AuthCache(engine)
        self.setWindowTitle(TITLE)
        self.resize(900, 600)
        self.setMinimumSize(740, 520)
        self.settings = C.QSettings("Nitrokey", "ConnectorDeploymentWizard")
        self.theme = str(self.settings.value("appearance", "System"))
        if self.theme not in ("System", "Light", "Dark"):
            self.theme = "System"
        try:
            self.logo = (HERE/"logo.svg").read_bytes()
        except OSError:
            self.logo = PLACEHOLDER_SVG
        if svg_pixmap(self.logo, 48).isNull():
            self.logo = PLACEHOLDER_SVG
        self.setWindowIcon(G.QIcon(svg_pixmap(self.logo, 64)))
        self.worker = None
        self.active_deployment = False
        self.closing = False
        self.pending = None
        self.status_message = ""
        self.status_error = False
        self.current_step = ""
        self.current_operation = "deploy"
        self.decorations = []
        self.busy_bars = []
        self.pages = {}
        self.log_lines = []
        self.logs_expanded = False
        self.log_sections = []
        self._build()
        self.apply_theme(self.theme)
        self.display_page("welcome")
        W.QApplication.instance().styleHints().colorSchemeChanged.connect(self.system_theme_changed)

    def _build(self):
        root = W.QWidget(objectName="wizard")
        self.setCentralWidget(root)
        layout = W.QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = W.QWidget(objectName="header")
        hl = W.QHBoxLayout(header)
        hl.setContentsMargins(28, 16, 28, 16)
        hl.setSpacing(12)
        self.header_brand = W.QWidget()
        brand_layout = W.QHBoxLayout(self.header_brand)
        brand_layout.setContentsMargins(0, 0, 0, 0)
        brand_layout.setSpacing(12)
        logo = label()
        logo.setPixmap(svg_pixmap(self.logo, 48))
        logo.setFixedSize(48, 48)
        brand_layout.addWidget(logo)
        title = heading(TITLE, 15)
        font = title.font()
        font.setWeight(G.QFont.Weight.Bold)
        title.setFont(font)
        title.setWordWrap(False)
        brand_layout.addWidget(title, 1)
        hl.addWidget(self.header_brand, 1)
        hl.addStretch(0)
        self.theme_combo = ArrowComboBox()
        self.theme_combo.addItems(["System", "Light", "Dark"])
        self.theme_combo.setCurrentText(self.theme)
        self.theme_combo.setAccessibleName("Appearance")
        self.theme_combo.setToolTip("Appearance")
        self.theme_combo.setFixedWidth(116)
        self.theme_combo.currentTextChanged.connect(self.apply_theme)
        hl.addWidget(self.theme_combo, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(header)

        self.stack = W.QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.build_welcome()
        self.build_operations()
        self.build_auth("azure")
        self.build_auth("entra")
        self.build_progress()
        self.build_menu()
        self.build_completion()

        footer = W.QWidget(objectName="footer")
        fl = W.QHBoxLayout(footer)
        fl.setContentsMargins(28, 12, 28, 12)
        fl.setSpacing(10)
        fl.addStretch()
        self.back_button = self.button("Back", self.go_back)
        self.next_button = self.button("Next", self.go_next, primary=True)
        self.cancel_button = self.button("Cancel", self.cancel)
        for b in (self.back_button, self.next_button, self.cancel_button):
            b.setMinimumWidth(100)
            fl.addWidget(b)
        layout.addWidget(footer)

        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        bar.setMinimumHeight(45)
        status_container = W.QWidget()
        sl = W.QHBoxLayout(status_container)
        sl.setContentsMargins(14, 6, 14, 6)
        sl.setSpacing(8)
        self.status_icon = label()
        self.status_icon.setFixedSize(20, 20)
        sl.addWidget(self.status_icon)
        self.status_label = label("Ready", wrap=True)
        self.status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sl.addWidget(self.status_label, 1)
        bar.addWidget(status_container, 1)
        self.set_status("Ready")

    def page(self, key):
        widget = W.QWidget(objectName="page")
        layout = W.QVBoxLayout(widget)
        layout.setContentsMargins(32, 24, 32, 20)
        layout.setSpacing(12)
        self.stack.addWidget(widget)
        self.pages[key] = widget
        return layout

    def button(self, text, callback, primary=False, icon=None):
        b = W.QPushButton(text)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setProperty("primary", primary)
        b.clicked.connect(lambda _=False: callback())
        if icon:
            b.setIcon(G.QIcon(icon))
            b.setIconSize(C.QSize(32, 32))
        return b

    def image(self, name, size, role="brand"):
        widget = label()
        widget.setFixedSize(size, size)
        self.decorations.append((widget, name, size, role))
        return widget

    def build_welcome(self):
        l = self.page("welcome")
        l.addStretch(1)
        brand = W.QWidget()
        row = W.QHBoxLayout(brand)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(18)
        logo = label()
        logo.setPixmap(svg_pixmap(self.logo, 94))
        row.addWidget(logo)
        words = W.QVBoxLayout()
        words.setSpacing(0)
        name = heading("Nitrokey", 30)
        name.setObjectName("brandName")
        words.addWidget(name)
        sub = heading("Connector Deployment Wizard", 22)
        sub.setObjectName("brandAccent")
        sub.setWordWrap(False)
        words.addWidget(sub)
        row.addLayout(words)
        l.addWidget(brand, 0, Qt.AlignmentFlag.AlignHCenter)
        l.addSpacing(12)
        welcome = label("Welcome to the Nitrokey Connector Deployment Wizard.", "subtitle", True)
        welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(welcome)
        tip = label("Click Next to continue.", "muted")
        tip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(tip)
        l.addStretch(2)

    def build_operations(self):
        l = self.page("operations")
        l.addStretch(1)
        title = heading("Choose an operation", 22)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(title)
        l.addSpacing(10)
        for key, name, text, icon in (
            ("deploy", "Deploy Nitrokey Connector", "Create a Nitrokey Connector deployment.", "deploy"),
            ("rollback", "Rollback deployment", "Perform a Nitrokey Connector rollback.", "rollback"),
            ("update", "Update cross tenant secrets", "Update Nitrokey Connector cross tenant secrets.", "update"),
        ):
            # One accessible push button per action; all artwork is shared SVG.
            card = self.button(name + "\n" + text, lambda k=key: self.start(k),
                               icon=outline(icon, "#c80636", 32))
            card.setObjectName("operationCard")
            card.setFixedWidth(540)
            card.setMinimumHeight(86)
            card.setIconSize(C.QSize(42, 42))
            l.addWidget(card, 0, Qt.AlignmentFlag.AlignHCenter)
        l.addStretch(2)

    def build_auth(self, provider):
        l = self.page(provider)
        l.addStretch(1)
        is_entra = provider == "entra"
        title = heading("Microsoft Entra authentication" if is_entra else "Azure authentication", 23)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(title)
        description = label(
            "Please log in with your Microsoft Entra credentials to continue." if is_entra
            else "Please log in with your Azure credentials to continue.", "subtitle", True)
        description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(description)
        l.addSpacing(12)
        b = self.button("Login with Entra" if is_entra else "Login with Azure",
                        self.login_clicked, icon=svg_pixmap(MICROSOFT_SVG if is_entra else AZURE_SVG, 32, right_padding=12))
        b.setIconSize(C.QSize(44, 32))
        b.setObjectName("loginButton")
        b.setMinimumHeight(54)
        b.setFixedWidth(286)
        l.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
        busy_label = label("", "muted", True)
        busy_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(busy_label)
        busy_label.hide()
        busy = BusyBar()
        busy.setMaximumWidth(420)
        l.addWidget(busy, 0, Qt.AlignmentFlag.AlignHCenter)
        busy.hide()
        setattr(self, provider+"_button", b)
        setattr(self, provider+"_busy", busy)
        setattr(self, provider+"_status", busy_label)
        self.busy_bars.append(busy)
        if is_entra:
            l.addSpacing(12)
            notes = W.QWidget()
            notes.setFixedWidth(600)
            nl = W.QVBoxLayout(notes)
            nl.setContentsMargins(0, 0, 0, 0)
            nl.setSpacing(10)
            for text in (
                "The Entra tenant should be where the users are and it may or may not be same as the Azure tenant.",
                "Allow Graph API permissions when prompted in the login screen.",
            ):
                row = W.QHBoxLayout()
                row.setSpacing(10)
                row.addWidget(self.image("info", 19, "muted"), 0, Qt.AlignmentFlag.AlignTop)
                message = label(text, "muted", True)
                message.setSizePolicy(W.QSizePolicy.Policy.Preferred, W.QSizePolicy.Policy.MinimumExpanding)
                message.setMinimumHeight(44 if text.startswith("The Entra tenant") else 26)
                row.addWidget(message, 1)
                nl.addLayout(row)
            l.addWidget(notes, 0, Qt.AlignmentFlag.AlignHCenter)
        l.addStretch(2)

    def log_widget(self):
        editor = W.QPlainTextEdit(objectName="activityLog")
        editor.setReadOnly(True)
        editor.setUndoRedoEnabled(False)
        return editor

    def log_section(self, layout, title, progress_bar=None):
        row = W.QHBoxLayout()
        arrow = W.QToolButton()
        arrow.setObjectName("logDisclosure")
        arrow.setAutoRaise(True)
        arrow.setCursor(Qt.CursorShape.PointingHandCursor)
        arrow.setFixedSize(24, 28)
        arrow.clicked.connect(self.toggle_logs)
        row.addWidget(arrow, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(title, 1)
        title.setCursor(Qt.CursorShape.PointingHandCursor)
        title.mousePressEvent = lambda event: self.toggle_logs() if event.button() == Qt.MouseButton.LeftButton else None
        layout.addLayout(row)
        if progress_bar is not None:
            layout.addWidget(progress_bar)
        panel = W.QWidget()
        inner = W.QVBoxLayout(panel)
        inner.setContentsMargins(0, 0, 0, 0)
        editor = self.log_widget()
        editor.setMinimumHeight(100)
        inner.addWidget(editor, 1)
        copy = self.button("Copy logs", self.copy_log)
        copy.setObjectName("smallButton")
        inner.addWidget(copy, 0, Qt.AlignmentFlag.AlignRight)
        layout.addWidget(panel, 2)
        self.log_sections.append((arrow, panel, editor))
        self.update_log_visibility()
        return editor

    def toggle_logs(self):
        self.logs_expanded = not self.logs_expanded
        self.update_log_visibility()

    def update_log_visibility(self):
        for arrow, panel, editor in self.log_sections:
            arrow.setArrowType(Qt.ArrowType.DownArrow if self.logs_expanded else Qt.ArrowType.RightArrow)
            arrow.setToolTip("Hide activity log" if self.logs_expanded else "Show activity log")
            arrow.setAccessibleName(arrow.toolTip())
            panel.setVisible(self.logs_expanded)
            if self.logs_expanded:
                editor.verticalScrollBar().setValue(editor.verticalScrollBar().maximum())

    def build_progress(self):
        l = self.page("progress")
        l.addStretch(1)
        self.progress_icon = label()
        self.progress_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(self.progress_icon)
        self.progress_heading = heading("Deploying Nitrokey Connector", 22)
        self.progress_heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(self.progress_heading)
        note = label("Please wait while the operation is in progress.", "subtitle", True)
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(note)
        l.addStretch(1)
        self.step_label = heading("", 12)
        self.progress_bar = BusyBar()
        self.busy_bars.append(self.progress_bar)
        self.log = self.log_section(l, self.step_label, self.progress_bar)

    def build_menu(self):
        l = self.page("menu")
        row = W.QHBoxLayout()
        row.setSpacing(40)
        left = W.QVBoxLayout()
        left.setSpacing(15)
        left.addStretch()
        left.addWidget(self.image("selection", 98), 0, Qt.AlignmentFlag.AlignHCenter)
        txt = heading("Select an option", 17)
        txt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left.addWidget(txt)
        left.addStretch()
        row.addLayout(left, 1)
        right = W.QVBoxLayout()
        right.setSpacing(10)
        self.menu_title = heading("", 20)
        right.addWidget(self.menu_title)
        self.menu_search = W.QLineEdit()
        self.menu_search.setPlaceholderText("Search options...")
        self.menu_search.setClearButtonEnabled(True)
        self.menu_search.textChanged.connect(self.filter_menu)
        right.addWidget(self.menu_search)
        self.menu_list = W.QListWidget()
        self.menu_list.setSelectionMode(W.QAbstractItemView.SelectionMode.SingleSelection)
        self.menu_list.setAlternatingRowColors(True)
        self.menu_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.menu_list.setUniformItemSizes(True)
        self.menu_list.currentItemChanged.connect(self.selection_changed)
        self.menu_list.itemDoubleClicked.connect(lambda _: self.submit_menu())
        self.menu_list.installEventFilter(self)
        self.menu_search.returnPressed.connect(self.submit_menu)
        right.addWidget(self.menu_list, 1)
        self.menu_count = label("", "muted")
        right.addWidget(self.menu_count)
        row.addLayout(right, 2)
        l.addLayout(row, 1)
        self.menu_log = self.log_section(l, heading("Activity log", 12))

    def build_completion(self):
        l = self.page("completion")
        l.addStretch(1)
        self.completion_icon = label()
        self.completion_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(self.completion_icon)
        self.completion_title = heading("", 25)
        self.completion_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(self.completion_title)
        self.completion_text = label("", "subtitle", True)
        self.completion_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.completion_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        l.addWidget(self.completion_text)
        self.completion_docs = label("", "subtitle", True)
        self.completion_docs.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = self.completion_docs.font()
        font.setPointSize(10)
        self.completion_docs.setFont(font)
        self.completion_docs.setTextFormat(Qt.TextFormat.RichText)
        self.completion_docs.setTextInteractionFlags(
            Qt.TextInteractionFlag.LinksAccessibleByMouse |
            Qt.TextInteractionFlag.LinksAccessibleByKeyboard
        )
        self.completion_docs.setOpenExternalLinks(True)
        self.completion_docs.hide()
        l.addWidget(self.completion_docs)
        l.addStretch(1)
        self.completion_hint = label("Click Finish to close the wizard.", "muted")
        self.completion_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(self.completion_hint)
        self.completion_log = self.log_section(l, heading("Activity log", 12))

    def system_theme_changed(self, _):
        if self.theme == "System":
            self.apply_theme("System")

    def apply_theme(self, theme):
        self.theme = theme
        self.settings.setValue("appearance", theme)
        app = W.QApplication.instance()
        self.dark = theme == "Dark" or (theme == "System" and app.styleHints().colorScheme() == Qt.ColorScheme.Dark)
        d = self.dark
        bg, surface = ("#0d1117", "#161b22") if d else ("#f6f8fa", "#ffffff")
        text, muted = ("#c9d1d9", "#8b949e") if d else ("#24292f", "#57606a")
        border, hover = ("#30363d", "#21262d") if d else ("#d0d7de", "#eaeef2")
        focus, disabled = ("#768390", "#6e7681") if d else ("#6e7781", "#8c959f")
        selected = "#3d1f1a" if d else "#fce8e6"
        accent = "#ff6b5b" if d else "#c0392b"
        self.error_color = "#ff6b5b" if d else "#c80636"
        self.success_color = "#3fb950" if d else "#27864c"
        self.muted = muted
        self.accent = accent
        roles = G.QPalette.ColorRole
        p = G.QPalette()
        for role, col in (
            (roles.Window, bg), (roles.WindowText, text), (roles.Base, surface),
            (roles.AlternateBase, bg), (roles.Text, text), (roles.Button, surface),
            (roles.ButtonText, text), (roles.Highlight, selected), (roles.HighlightedText, text),
            (roles.PlaceholderText, muted), (roles.ToolTipBase, surface), (roles.ToolTipText, text),
            (roles.Link, "#58a6ff" if d else "#0969da"),
        ):
            p.setColor(role, G.QColor(col))
        for role in (roles.WindowText, roles.Text, roles.ButtonText):
            p.setColor(G.QPalette.ColorGroup.Disabled, role, G.QColor(disabled))
        app.setPalette(p)
        app.setStyleSheet(f"""
            QMainWindow, QWidget#wizard, QWidget#page {{ background:{bg}; }}
            QWidget#header {{ background:{surface}; border-bottom:1px solid {border}; }}
            QWidget#footer {{ background:{surface}; border-top:1px solid {border}; }}
            QLabel {{ background:transparent; color:{text}; }}
            QLabel#subtitle, QLabel#muted {{ color:{muted}; }}
            QLabel#brandAccent {{ color:{'#ff6b5b' if d else '#c80636'}; }}
            QPushButton {{ color:{text}; background:{surface}; border:1px solid {border};
                border-radius:6px; padding:8px 16px; min-height:20px; }}
            QPushButton:hover {{ background:{hover}; border-color:{focus}; }}
            QPushButton:focus {{ border-color:{accent}; }}
            QPushButton:pressed {{ background:{selected}; }}
            QPushButton[primary="true"] {{ color:#ffffff; background:#c0392b; border:1px solid #c0392b; font-weight:600; }}
            QPushButton[primary="true"]:hover {{ background:#a93226; border-color:#a93226; }}
            QPushButton[primary="true"]:pressed {{ background:#922b21; }}
            QPushButton:disabled {{ color:{disabled}; background:{hover}; border-color:{border}; }}
            QPushButton#operationCard {{ text-align:left; padding:16px 22px; font-size:11pt; }}
            QPushButton#loginButton {{ font-weight:600; }}
            QPushButton#smallButton {{ padding:5px 12px; }}
            QToolButton#logDisclosure {{ color:{text}; background:transparent; border:0; }}
            QToolButton#logDisclosure:hover {{ background:{hover}; border-radius:4px; }}
            QLineEdit, QComboBox, QPlainTextEdit, QListWidget {{
                color:{text}; background:{surface}; border:1px solid {border}; border-radius:6px;
                selection-background-color:{selected}; selection-color:{text}; }}
            QLineEdit, QComboBox {{ padding:7px 10px; }}
            QLineEdit:focus, QComboBox:focus, QListWidget:focus {{ border-color:{focus}; }}
            QComboBox::drop-down {{ border:0; width:25px; }}
            QComboBox::down-arrow {{ image:none; width:0; height:0; }}
            QComboBox QAbstractItemView {{ background:{surface}; color:{text}; selection-background-color:{selected}; }}
            QListWidget {{ outline:0; alternate-background-color:{bg}; }}
            QListWidget::item {{ padding:10px; border-bottom:1px solid {border}; }}
            QListWidget::item:selected {{ background:{selected}; color:{accent}; }}
            QListWidget::item:hover:!selected {{ background:{hover}; }}
            QPlainTextEdit#activityLog {{ padding:12px; }}
            QStatusBar {{ background:{surface}; border-top:1px solid {border}; }}
            QStatusBar::item {{ border:0; }}
            QToolTip {{ background:{surface}; color:{text}; border:1px solid {border}; padding:4px; }}
        """)
        for widget, name, size, role in self.decorations:
            widget.setPixmap(outline(name, muted if role == "muted" else accent, size))
        for busy in self.busy_bars:
            busy.track = G.QColor(border)
            busy.fill = G.QColor("#c0392b")
            busy.update()
        self.progress_icon.setPixmap(outline(self.current_operation, self.accent, 64))
        self.paint_status()
        if getattr(self, "completion_state", None):
            self.paint_completion()

    def set_status(self, message, error=False):
        self.status_message = str(message)
        self.status_error = error
        self.status_label.setText(self.status_message)
        self.status_label.setToolTip(self.status_message)
        self.paint_status()

    def paint_status(self):
        if not hasattr(self, "muted"):
            return
        self.status_label.setStyleSheet(f"color:{self.error_color if self.status_error else self.muted};")
        self.status_icon.setVisible(self.status_error)
        if self.status_error:
            self.status_icon.setPixmap(outline("warning", self.error_color, 20))

    def display_page(self, name):
        self.current_page = name
        self.stack.setCurrentWidget(self.pages[name])
        self.header_brand.setVisible(name != "welcome")
        self.update_controls()

    def update_controls(self):
        page = self.current_page
        auth_wait = page in ("azure", "entra") and self.pending is not None and self.pending.kind == "auth"
        self.back_button.setVisible(page == "operations" or auth_wait)
        self.back_button.setEnabled(True)
        self.cancel_button.setVisible(page in ("welcome", "operations") or auth_wait)
        self.cancel_button.setEnabled(auth_wait or self.worker is None)
        self.next_button.setVisible(page in ("welcome", "menu", "progress", "completion"))
        self.next_button.setText("Finish" if page in ("progress", "completion") else "Next")
        self.next_button.setEnabled(page != "progress")
        if page == "menu":
            self.selection_changed()
        for provider in ("azure", "entra"):
            getattr(self, provider+"_button").setEnabled(auth_wait and page == provider)

    def set_busy(self, active):
        # All hidden indicators stop as well as the visible one.
        for bar in self.busy_bars:
            bar.running(False)
        if self.current_page in ("azure", "entra"):
            bar = getattr(self, self.current_page+"_busy")
            bar.setVisible(active)
            bar.running(active)
            getattr(self, self.current_page+"_status").setVisible(active)
        elif self.current_page == "progress":
            self.progress_bar.running(active)

    def go_next(self):
        if self.current_page == "welcome":
            self.display_page("operations")
        elif self.current_page == "menu":
            self.submit_menu()
        elif self.current_page == "completion":
            self.close()

    def go_back(self):
        if self.current_page == "operations":
            self.display_page("welcome")
        elif self.pending is not None and self.pending.kind == "auth":
            self.resolve_auth("back")

    def cancel(self):
        self.close()

    def start(self, operation, preserve_logs=False):
        if self.worker is not None:
            return
        self.current_operation = operation
        self.active_deployment = False
        self.current_step = ""
        if not preserve_logs:
            self.log_lines.clear()
            for _, _, editor in self.log_sections:
                editor.clear()
        self.set_status("Preparing...")
        self.worker = Worker(self.engine, operation, self.auth_cache)
        self.worker.event.connect(self.on_worker_event)
        self.worker.finished.connect(self.worker_finished)
        self.pages["operations"].setEnabled(False)
        self.back_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.worker.start()

    @C.Slot(str, object)
    def on_worker_event(self, kind, value):
        if kind == "log":
            self.log_lines.append(value)
            for _, _, editor in self.log_sections:
                editor.appendPlainText(value)
                editor.verticalScrollBar().setValue(editor.verticalScrollBar().maximum())
        elif kind == "status":
            self.current_step = value
            self.step_label.setText(value)
            if self.current_page in ("azure", "entra"):
                getattr(self, self.current_page+"_status").setText(value)
            if self.pending is None and self.current_page != "menu":
                self.set_status(value)
        elif kind == "progress":
            self.active_deployment = value == "deploy"
            self.current_operation = value
            self.progress_icon.setPixmap(outline(value, self.accent, 64))
            self.progress_heading.setText({"rollback": "Rolling back Nitrokey Connector",
                                           "deploy": "Deploying Nitrokey Connector",
                                           "update": "Updating cross tenant secrets"}[value])
            self.step_label.setText(self.current_step)
            self.display_page("progress")
            self.set_status(self.current_step or "Working...")
            self.set_busy(True)
        elif kind == "request":
            self.handle_request(value)

    def handle_request(self, req):
        self.pending = req
        if req.kind == "auth":
            provider, self.current_operation = req.payload
            self.set_busy(False)
            self.display_page(provider)
            self.set_busy(False)
            self.set_status("Waiting for Azure authentication" if provider == "azure"
                            else "Waiting for Entra authentication")
        elif req.kind == "menu":
            self.return_page = self.current_page
            self.set_busy(False)
            options, title = req.payload
            self.menu_title.setText(title)
            self.menu_list.clear()
            self.menu_search.clear()
            for i, option in enumerate(options):
                item = W.QListWidgetItem(str(option))
                item.setData(Qt.ItemDataRole.UserRole, i)
                item.setToolTip(str(option))
                self.menu_list.addItem(item)
            self.menu_list.setCurrentRow(0)
            self.filter_menu("")
            self.display_page("menu")
            self.set_status("Waiting for selection")
            self.menu_list.setFocus()
        elif req.kind == "bool":
            self.set_busy(False)
            self.set_status("Waiting for confirmation")
            box = W.QMessageBox(W.QMessageBox.Icon.Question, TITLE, req.payload,
                                W.QMessageBox.StandardButton.Yes | W.QMessageBox.StandardButton.No, self)
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setDefaultButton(W.QMessageBox.StandardButton.No)
            box.setEscapeButton(W.QMessageBox.StandardButton.No)
            answer = box.exec() == W.QMessageBox.StandardButton.Yes
            if self.pending is not req:
                return
            self.pending = None
            self.set_status(self.current_step or "Working...")
            self.set_busy(True)
            req.resolve(answer)

    def login_clicked(self):
        if self.pending is not None and self.pending.kind == "auth":
            self.resolve_auth("login")

    def resolve_auth(self, action):
        req = self.pending
        if req is None or req.kind != "auth":
            return
        self.pending = None
        self.update_controls()
        if action == "login":
            self.set_status("Signing in...")
            getattr(self, self.current_page+"_status").setText("Signing in...")
            self.set_busy(True)
        else:
            self.set_busy(False)
        req.resolve(action)

    def filter_menu(self, text):
        query = text.casefold()
        current = self.menu_list.currentItem()
        first = None
        count = 0
        for index in range(self.menu_list.count()):
            item = self.menu_list.item(index)
            visible = query in item.text().casefold()
            item.setHidden(not visible)
            if visible:
                count += 1
                if first is None:
                    first = item
        if current is None or current.isHidden():
            self.menu_list.setCurrentItem(first)
        self.menu_count.setText(f"{count} of {self.menu_list.count()} options")
        self.selection_changed()

    def selection_changed(self, *_):
        if not hasattr(self, "next_button") or getattr(self, "current_page", "") != "menu":
            return
        item = self.menu_list.currentItem()
        self.next_button.setEnabled(item is not None and not item.isHidden())

    def submit_menu(self):
        if self.pending is None or self.pending.kind != "menu":
            return
        item = self.menu_list.currentItem()
        if item is None or item.isHidden():
            return
        index = item.data(Qt.ItemDataRole.UserRole)
        req = self.pending
        self.pending = None
        self.display_page(self.return_page)
        self.set_status(self.current_step or "Working...")
        self.set_busy(True)
        req.resolve(index)

    def eventFilter(self, obj, event):
        if obj is self.menu_list and event.type() == C.QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.submit_menu()
                return True
        return super().eventFilter(obj, event)

    def copy_log(self):
        W.QApplication.clipboard().setText("\n".join(self.log_lines))

    @C.Slot()
    def worker_finished(self):
        worker = self.worker
        outcome = worker.outcome or Outcome(self.current_operation, "failed", "The operation stopped unexpectedly.")
        self.worker = None
        self.pending = None
        worker.deleteLater()
        self.set_busy(False)
        self.pages["operations"].setEnabled(True)
        self.cancel_button.setEnabled(True)
        if outcome.state == "back":
            self.display_page("operations")
            self.set_status("Ready")
        elif outcome.state == "cancel":
            self.close()
        else:
            self.complete(outcome)

    def complete(self, outcome):
        self.completion_state = outcome.state
        name = {"deploy": "Deployment", "rollback": "Rollback",
                "update": "Cross tenant secrets update"}[outcome.operation]
        if outcome.state == "success":
            title = name + " successful"
        elif outcome.state == "failed":
            title = name + " failed"
        elif outcome.state == "not_confirmed":
            title = name + " not confirmed"
        else:
            title = name + " finished"
        description = "See activity logs for details."
        self.completion_title.setText(title)
        self.completion_text.setText(description)
        if outcome.operation == "deploy" and outcome.state == "success" and outcome.app_url:
            docs_url = f"{outcome.app_url.rstrip('/')}/docs/"
            self.completion_docs.setText(
                'The API documentations for your new Nitrokey Connector can be found '
                f'<a href="{escape(docs_url, quote=True)}">here</a>'
            )
            self.completion_docs.show()
        else:
            self.completion_docs.clear()
            self.completion_docs.hide()
        self.completion_log.setPlainText("\n".join(self.log_lines))
        self.update_log_visibility()
        self.display_page("completion")
        self.paint_completion()
        self.set_status(title, error=outcome.state == "failed")

    def paint_completion(self):
        state = self.completion_state
        color = self.success_color if state == "success" else self.error_color if state == "failed" else self.muted
        name = "success" if state == "success" else "warning" if state == "failed" else "finish"
        self.completion_icon.setPixmap(outline(name, color, 80))

    def confirm(self, title, message):
        return W.QMessageBox.question(
            self, title, message,
            W.QMessageBox.StandardButton.Yes | W.QMessageBox.StandardButton.No,
            W.QMessageBox.StandardButton.No
        ) == W.QMessageBox.StandardButton.Yes

    def closeEvent(self, event):
        if self.closing:
            event.ignore()
            return
        if self.worker is None and self.current_page in ("welcome", "completion"):
            self.settings.sync()
            event.accept()
            return
        self.closing = True
        worker = self.worker
        if worker is not None:
            worker.timer.stop()
        try:
            operation = self.current_operation
            if not self.confirm("Cancel operation?", "Are you sure you want to cancel the wizard?"):
                if worker is not None:
                    worker.timer.start()
                event.ignore()
                return
            offer_rollback = worker is not None and self.active_deployment and operation == "deploy"
            if worker is not None:
                worker.stop()
                self.worker = None
                self.pending = None
                worker.deleteLater()
            self.set_busy(False)
            self.active_deployment = False
            if offer_rollback and self.confirm("Rollback deployment?", "Would you like to roll back the deployment?\n\nAzure operations already submitted may still finish remotely."):
                self.start("rollback", preserve_logs=True)
                event.ignore()
                return
            self.settings.sync()
            event.accept()
        finally:
            self.closing = False


def main():
    app = W.QApplication(sys.argv)
    app.setStyle("Fusion")
    font = app.font()
    font.setPointSize(11)
    app.setFont(font)
    try:
        import deploy
    except ImportError as exc:
        W.QMessageBox.critical(None, TITLE, f"Cannot load deploy.py or one of its dependencies:\n{exc}")
        return 1
    window = Wizard(deploy)
    window.show()
    return app.exec()


if __name__ == "__main__":
    mp.freeze_support()
    sys.exit(main())
