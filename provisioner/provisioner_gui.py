"""Nitrokey Connector Provisioner — PySide6 frontend.

Place alongside provisioner.py and the supplied red logo.svg.
Only the backend's public interface is used; provisioning business logic
and device state transitions belong to provisioner.py.
"""
from __future__ import annotations

import sys

from pathlib import Path
from typing import Callable

from PySide6 import QtCore as C, QtGui as G, QtWidgets as W, QtSvg
# Check privileges before loading the CTAP backend.
if __name__ == "__main__" and sys.platform == "win32":
    import ctypes

    if not ctypes.windll.shell32.IsUserAnAdmin():
        app = W.QApplication(sys.argv)
        app.setStyle("Fusion")
        font = app.font()
        font.setPointSize(11)
        app.setFont(font)
        W.QMessageBox.critical(
            None,
            "Administrator rights required",
            "Administrator rights are required for CTAP on Windows.\n\n"
            "Please run Nitrokey Connector Provisioner as administrator.",
        )
        sys.exit(1)

from provisioner import Provisioner, UI_Callbacks

Qt = C.Qt
TITLE = "Nitrokey Connector Provisioner"
RED = "#c91735"
GREY = "#808080"
GREEN = "#26954b"
HERE = Path(__file__).resolve().parent

ICON_PATHS = {
    "check": '<path d="m5 12 4 4L19 6"/>',
    "success": '<circle cx="12" cy="12" r="10"/><path d="m7 12 3 3 7-7"/>',
    "refresh": '<path d="M20 11a8 8 0 1 0-2 7M20 4v7h-7"/>',
    "orders": '<rect x="5" y="5" width="14" height="17" rx="2"/><rect x="9" y="2" width="6" height="5" rx="1"/><path d="M9 12h6M9 16h6"/>',
    "play": '<path d="M8 4v16l13-8Z"/>',
    "eye": '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
    "eye_off": '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/><path d="M3 3l18 18"/>',
    "usb": '<path d="M12 3v13m-4-9 4-4 4 4M12 16l-5-5V8m5 8 5-5V9"/><circle cx="12" cy="19" r="3"/><circle cx="7" cy="7" r="1.5"/><rect x="15.5" y="5.5" width="3" height="3" rx=".3"/>',
    "warning": '<path d="M12 3 22 21H2Z"/><path d="M12 9v5"/><circle cx="12" cy="17.5" r=".65"/>',
}
TOUCH_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 80">
<g fill="none" stroke="#808080" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">
<circle cx="30" cy="18" r="13" stroke-dasharray="4 5"/>
<path d="M24 45V20a6 6 0 0 1 12 0v20-8a6 6 0 0 1 12 0v11-6a5 5 0 0 1 10 0v10-5a5 5 0 0 1 10 0v13q0 12-10 20H36L14 49a6 6 0 0 1 9-8l7 7Z"/>
</g></svg>"""


def safe_check(check: Callable, on_error=None) -> bool:
    """Readiness checks return False on exception and notify the GUI."""
    try:
        return bool(check())
    except Exception as exc:
        if on_error is not None:
            on_error(exc)
        return False


def text_value(value):
    return "" if value is None else str(value)


def svg_pixmap(source, size):
    renderer = QtSvg.QSvgRenderer(C.QByteArray(source.encode("utf-8")))
    if not renderer.isValid():
        raise ValueError("Invalid SVG asset")
    dpr = max(1.0, W.QApplication.instance().devicePixelRatio())
    pix = G.QPixmap(round(size*dpr), round(size*dpr))
    pix.fill(Qt.GlobalColor.transparent)
    painter = G.QPainter(pix)
    painter.setRenderHint(G.QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    pix.setDevicePixelRatio(dpr)
    return pix


def icon(name, color=RED, size=24):
    source = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
              f'fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" '
              f'stroke-linejoin="round">{ICON_PATHS[name]}</svg>')
    return G.QIcon(svg_pixmap(source, size))


class LogoAssets:
    def __init__(self, path):
        original = path.read_text(encoding="utf-8")
        if RED not in original:
            raise ValueError(f"{path.name} must contain the original {RED} fill colour.")
        self.sources = {
            RED: original, GREY: original.replace(RED, GREY),
            GREEN: original.replace(RED, GREEN), "touch": TOUCH_SVG,
        }
        self.cache = {}

    def pixmap(self, color, size):
        key = color, size
        if key not in self.cache:
            self.cache[key] = svg_pixmap(self.sources[color], size)
        return self.cache[key]


def label(text="", name="", wrap=False):
    w = W.QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def heading(text, size=22):
    w = label(text, wrap=True)
    font = w.font()
    font.setPointSize(size)
    font.setWeight(G.QFont.Weight.DemiBold)
    w.setFont(font)
    return w


def read_field():
    box = W.QLineEdit()
    box.setReadOnly(True)
    box.setObjectName("readField")
    box.setMinimumHeight(28)
    return box


class ArrowComboBox(W.QComboBox):
    """Theme-aware arrow because the stylesheet removes the native arrow."""
    def paintEvent(self, event):
        super().paintEvent(event)
        opt = W.QStyleOptionComboBox()
        self.initStyleOption(opt)
        rect = self.style().subControlRect(W.QStyle.ComplexControl.CC_ComboBox, opt,
                                          W.QStyle.SubControl.SC_ComboBoxArrow, self)
        center = rect.center()
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        group = G.QPalette.ColorGroup.Active if self.isEnabled() else G.QPalette.ColorGroup.Disabled
        p.setBrush(self.palette().color(group, G.QPalette.ColorRole.ButtonText))
        p.drawPolygon(G.QPolygonF([C.QPointF(center.x()-4, center.y()-2),
                                   C.QPointF(center.x()+4, center.y()-2),
                                   C.QPointF(center.x(), center.y()+3)]))
        p.end()


class Job(C.QThread):
    """A blocking call with its result collected only after QThread.finished."""
    def __init__(self, fn, parent):
        super().__init__(parent)
        self.fn = fn
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.fn()
        except Exception as exc:
            self.error = exc
        finally:
            self.fn = None


class CallbackSignals(C.QObject):
    message = C.Signal(str)
    touch_on = C.Signal()
    touch_off = C.Signal()
    changed = C.Signal()


class DeviceUI(UI_Callbacks):
    """One backend callback object per device. All widgets live on the GUI thread."""
    def __init__(self, panel):
        super().__init__()
        self.active = True
        self.signals = CallbackSignals()
        queued = Qt.ConnectionType.QueuedConnection
        self.signals.message.connect(panel.append_log, queued)
        self.signals.touch_on.connect(panel.start_touch, queued)
        self.signals.touch_off.connect(panel.end_touch, queued)
        self.signals.changed.connect(panel.backend_updated, queued)

    def status(self, s):
        if self.active:
            self.signals.message.emit(str(s))

    def touch_start(self):
        if self.active:
            self.signals.touch_on.emit()

    def touch_end(self):
        if self.active:
            self.signals.touch_off.emit()

    def update(self):
        if self.active:
            self.signals.changed.emit()

    def detach(self):
        if not self.active:
            return
        self.active = False
        for signal in (self.signals.message, self.signals.touch_on,
                       self.signals.touch_off, self.signals.changed):
            signal.disconnect()


class DevicePanel(W.QFrame):
    WIDTH = 300

    def __init__(self, window, device):
        super().__init__()
        self.window = window
        self.device = device
        self.active = True
        self.config_busy = False
        self.touch_active = False
        self.logo_color = RED
        self._type_options = None
        self._backend_type = None
        self._locked = None
        self.setObjectName("devicePanel")
        self.setFixedWidth(self.WIDTH)
        self.setSizePolicy(W.QSizePolicy.Policy.Fixed, W.QSizePolicy.Policy.Expanding)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(3)

        self.device_logo = label()
        self.device_logo.setFixedHeight(55)
        self.device_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.device_logo)
        self.result = label("WAITING")
        font = self.result.font()
        font.setPointSize(23)
        font.setWeight(G.QFont.Weight.Bold)
        self.result.setFont(font)
        self.result.setFixedHeight(42)
        self.result.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.result)
        layout.addSpacing(5)

        self.name = read_field()
        self.add_field(layout, "Device name", self.name)
        self.type_text = read_field()
        self.type_stack = W.QStackedWidget()
        self.type_combo = ArrowComboBox()
        self.type_confirm = self.confirm_button("Confirm device type", self.confirm_type)
        type_row = self.edit_row(self.type_combo, self.type_confirm)
        self.type_stack.addWidget(self.type_text)
        self.type_stack.addWidget(type_row)
        self.type_stack.setFixedHeight(30)
        self.add_field(layout, "Device type", self.type_stack)

        self.pin_text = read_field()
        self.pin_text.setText("Device unlocked")
        self.pin_stack = W.QStackedWidget()
        self.pin = W.QLineEdit()
        self.pin.setEchoMode(W.QLineEdit.EchoMode.Password)
        self.pin.setPlaceholderText("Enter pin to unlock")
        self.pin_confirm = self.confirm_button("Confirm PIN", self.confirm_pin)
        self.pin.returnPressed.connect(self.confirm_pin)
        self.pin.textChanged.connect(self.update_input_controls)
        self.pin_stack.addWidget(self.pin_text)
        self.pin_stack.addWidget(self.edit_row(self.pin, self.pin_confirm))
        self.pin_stack.setFixedHeight(30)
        self.add_field(layout, "PIN", self.pin_stack)
        self.type_combo.currentIndexChanged.connect(self.update_input_controls)

        self.user = read_field()
        self.add_field(layout, "User principal", self.user)
        self.address = W.QPlainTextEdit()
        self.address.setReadOnly(True)
        self.address.setFixedHeight(76)
        self.address.setObjectName("readField")
        self.add_field(layout, "Shipping address", self.address)
        layout.addSpacing(3)
        self.log = W.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setUndoRedoEnabled(False)
        self.log.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.log.setMinimumHeight(86)
        self.log.setObjectName("activityLog")
        layout.addWidget(label("Activity log", "fieldLabel"))
        layout.addWidget(self.log, 1)
        self.ui = DeviceUI(self)
        self.refresh_state()

    @staticmethod
    def add_field(layout, name, widget):
        layout.addWidget(label(name, "fieldLabel"))
        layout.addWidget(widget)

    @staticmethod
    def edit_row(field, button):
        widget = W.QWidget()
        l = W.QHBoxLayout(widget)
        l.setContentsMargins(0, 0, 0, 0)
        l.setSpacing(5)
        l.addWidget(field, 1)
        l.addWidget(button)
        return widget

    @staticmethod
    def confirm_button(title, fn):
        b = W.QPushButton()
        b.setObjectName("tickButton")
        b.setFixedSize(34, 30)
        b.setIcon(icon("check", GREEN, 20))
        b.setIconSize(C.QSize(20, 20))
        b.setToolTip(title)
        b.setAccessibleName(title)
        b.clicked.connect(fn)
        return b

    def show_logo(self):
        self.device_logo.setPixmap(self.window.assets.pixmap(
            "touch" if self.touch_active else self.logo_color, 49))

    @C.Slot(str)
    def append_log(self, message):
        if self.active:
            self.log.appendPlainText(message)
            self.log.moveCursor(G.QTextCursor.MoveOperation.End)
            self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())

    @C.Slot()
    def start_touch(self):
        if self.active:
            self.touch_active = True
            self.show_logo()

    @C.Slot()
    def end_touch(self):
        if self.active and self.touch_active:
            self.touch_active = False
            self.show_logo()

    @C.Slot()
    def backend_updated(self):
        if self.active:
            try:
                self.refresh_state()
                self.window.recheck_buttons()
            except Exception as exc:
                self.window.show_error("Could not update device", exc)

    def refresh_state(self):
        dev = self.device
        self.name.setText(text_value(dev.name))
        editable = bool(dev.dev_type_editable)
        dev_type = dev.dev_type
        self.type_text.setText(self.window.device_name(dev_type))
        if editable:
            options = list(dev.dev_type_edit_options)
            if self._type_options != options or self._backend_type != dev_type:
                previous = self.type_combo.currentData()
                block = C.QSignalBlocker(self.type_combo)
                self.type_combo.clear()
                for value in options:
                    self.type_combo.addItem(self.window.device_name(value), value)
                target = dev_type if self._backend_type != dev_type else previous
                idx = self.type_combo.findData(target)
                if idx < 0:
                    idx = self.type_combo.findData(dev_type)
                self.type_combo.setCurrentIndex(idx if idx >= 0 else (0 if options else -1))
                del block
                self._type_options = options
            self.type_stack.setCurrentIndex(1)
        else:
            self.type_stack.setCurrentIndex(0)
            self._type_options = None
        self._backend_type = dev_type

        locked = bool(dev.is_locked)
        if locked != self._locked:
            self.pin.clear()
        self._locked = locked
        self.pin_stack.setCurrentIndex(1 if locked else 0)
        self.user.setText(text_value(dev.user_principal))
        address = text_value(dev.shipping_address)
        if self.address.toPlainText() != address:
            self.address.setPlainText(address)

        complete = bool(dev.is_complete)
        errored = bool(dev.is_errored)
        self.logo_color = GREEN if complete else GREY if self.window.check_device(dev, "is_ready") else RED
        self.show_logo()
        result, bg = ("FAIL", RED) if errored else ("PASS", GREEN) if complete else ("WAITING", "#72777f")
        self.result.setText(result)
        self.result.setStyleSheet(f"background:{bg};color:white;border-radius:4px;")
        self.update_input_controls()

    @C.Slot()
    def update_input_controls(self, *_):
        can_edit = self.active and not self.config_busy and not self.window.global_busy
        self.type_combo.setEnabled(can_edit)
        self.type_confirm.setEnabled(can_edit and self.type_combo.currentIndex() >= 0)
        self.pin.setEnabled(can_edit)
        self.pin_confirm.setEnabled(can_edit and bool(self.pin.text()))

    def confirm_type(self):
        if self.type_confirm.isEnabled() and self.device.dev_type_editable:
            value = self.type_combo.currentData()
            self.window.configure_device(self, lambda: self.device.set_type(value))

    def confirm_pin(self):
        if self.pin_confirm.isEnabled() and self.device.is_locked:
            value = self.pin.text()
            self.window.configure_device(self, lambda: self.device.validate_pin(value))
            self.pin.clear()

    def detach(self):
        self.active = False
        self.ui.detach()


class MainWindow(W.QMainWindow):
    def __init__(self, provisioner, assets):
        super().__init__()
        self.p, self.assets = provisioner, assets
        self.setWindowTitle(TITLE)
        self.setWindowIcon(G.QIcon(assets.pixmap(RED, 64)))
        self.resize(960, 680)
        self.setMinimumSize(740, 540)
        self.settings = C.QSettings("Nitrokey", "ConnectorProvisioner")
        self.theme = self.settings.value("appearance", "System")
        if self.theme not in ("System", "Light", "Dark"):
            self.theme = "System"
        self.global_busy = False
        self.batch_running = False
        self.batch_pending = 0
        self.batch_errors = 0
        self.jobs = {}
        self.panels = []
        self.customer_valid = False
        self.order_id = None
        self.order_rows = []
        self.order_excess = False
        self.status_error = False
        self.page = 0
        self.progress_rows = {}
        self._build()
        self.apply_theme(self.theme)
        self.show_page(0)
        W.QApplication.instance().styleHints().colorSchemeChanged.connect(self.system_theme_changed)

    def device_name(self, code):
        if code is None or code == "":
            return ""
        # The backend owns every model mapping. Unknown identifiers are displayed
        # as-is if the backend has no name for them yet.
        try:
            return text_value(self.p.device_name(code)) or str(code)
        except Exception as exc:
            self.show_error("Could not resolve device type", exc)
            return str(code)

    def button(self, text, fn, primary=False, art=None):
        b = W.QPushButton(text)
        b.setProperty("primary", primary)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _=False: fn())
        if art:
            b.setIcon(icon(art, "#ffffff" if primary else RED, 22))
            b.setIconSize(C.QSize(22, 22))
        return b

    @staticmethod
    def separator():
        line = W.QFrame()
        line.setObjectName("separator")
        line.setFixedHeight(1)
        return line

    def _build(self):
        root = W.QWidget(objectName="root")
        self.setCentralWidget(root)
        l = W.QVBoxLayout(root)
        l.setContentsMargins(0, 0, 0, 0)
        l.setSpacing(0)
        header = W.QWidget(objectName="header")
        h = W.QHBoxLayout(header)
        h.setContentsMargins(24, 13, 24, 13)
        h.setSpacing(12)
        self.header_brand = W.QWidget()
        brand = W.QHBoxLayout(self.header_brand)
        brand.setContentsMargins(0, 0, 0, 0)
        brand.setSpacing(12)
        logo = label()
        logo.setPixmap(self.assets.pixmap(RED, 44))
        logo.setFixedSize(44, 44)
        brand.addWidget(logo)
        title = heading(TITLE, 15)
        title.setWordWrap(False)
        brand.addWidget(title)
        h.addWidget(self.header_brand)
        h.addStretch(1)
        self.appearance = ArrowComboBox()
        self.appearance.addItems(["System", "Light", "Dark"])
        self.appearance.setCurrentText(self.theme)
        self.appearance.setFixedWidth(116)
        self.appearance.setAccessibleName("Appearance")
        self.appearance.currentTextChanged.connect(self.apply_theme)
        h.addWidget(self.appearance)
        l.addWidget(header)

        self.stack = W.QStackedWidget()
        l.addWidget(self.stack, 1)
        self.build_welcome()
        self.build_auth()
        self.build_orders()
        self.build_workspace()
        self.build_completion()

        self.footer = W.QWidget(objectName="footer")
        f = W.QHBoxLayout(self.footer)
        f.setContentsMargins(24, 12, 24, 12)
        self.back = self.button("Back", self.go_back)
        self.next = self.button("Next", self.go_next, True)
        self.exit = self.button("Cancel", self.close)
        for b in (self.back, self.next, self.exit):
            b.setMinimumWidth(98)
        f.addWidget(self.back)
        f.addStretch()
        f.addWidget(self.next)
        f.addWidget(self.exit)
        l.addWidget(self.footer)
        self.working_bar = W.QProgressBar()
        self.working_bar.setRange(0, 0)
        self.working_bar.setTextVisible(False)
        self.working_bar.setFixedHeight(5)
        self.working_bar.hide()
        l.addWidget(self.working_bar)

        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        bar.setMinimumHeight(42)
        self.status_warning = label()
        self.status_warning.setFixedSize(22, 22)
        self.status_warning.setContentsMargins(2, 0, 0, 0)
        self.status_warning.hide()
        bar.addWidget(self.status_warning)
        self.status = label("Ready", "status")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bar.addWidget(self.status, 1)
        self.step = label("", "muted")
        self.step.setContentsMargins(0, 0, 10, 0)
        bar.addPermanentWidget(self.step)

    def page_layout(self, name, margins=(30, 24, 30, 24)):
        w = W.QWidget(objectName=name)
        l = W.QVBoxLayout(w)
        l.setContentsMargins(*margins)
        l.setSpacing(12)
        self.stack.addWidget(w)
        return l

    def build_welcome(self):
        l = self.page_layout("welcome")
        l.addStretch(1)
        row = W.QWidget()
        h = W.QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(20)
        logo = label()
        logo.setPixmap(self.assets.pixmap(RED, 100))
        h.addWidget(logo)
        titles = W.QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(heading("Nitrokey", 32))
        sub = heading("Connector Provisioner", 22)
        sub.setObjectName("brandAccent")
        sub.setWordWrap(False)
        titles.addWidget(sub)
        h.addLayout(titles)
        l.addWidget(row, 0, Qt.AlignmentFlag.AlignHCenter)
        note = label("Provision Nitrokey devices for customer orders.", "muted")
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(note)
        l.addStretch(2)

    def build_auth(self):
        l = self.page_layout("auth")
        l.addStretch(1)
        center = W.QWidget()
        center.setFixedWidth(580)
        content = W.QVBoxLayout(center)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(12)
        content.addWidget(heading("Customer authentication", 24))
        content.addWidget(label("Enter the customer token to continue.", "muted"))
        content.addSpacing(8)
        content.addWidget(label("Enter customer token", "fieldLabel"))
        row = W.QHBoxLayout()
        self.token = W.QLineEdit()
        self.token.setPlaceholderText("Enter customer token")
        self.token.setEchoMode(W.QLineEdit.EchoMode.Password)
        self.token_eye = self.token.addAction(icon("eye", GREY, 20), W.QLineEdit.ActionPosition.TrailingPosition)
        self.token_eye.setToolTip("Reveal token")
        self.token_eye.triggered.connect(self.toggle_token)
        self.token.textChanged.connect(self.token_changed)
        self.token.returnPressed.connect(self.validate_customer)
        self.token_tick = DevicePanel.confirm_button("Validate customer token", self.validate_customer)
        row.addWidget(self.token, 1)
        row.addWidget(self.token_tick)
        content.addLayout(row)
        self.auth_message = label("", wrap=True)
        self.auth_message.setMinimumHeight(28)
        content.addWidget(self.auth_message)
        l.addWidget(center, 0, Qt.AlignmentFlag.AlignHCenter)
        l.addStretch(2)

    def build_orders(self):
        l = self.page_layout("orders")
        l.addWidget(heading("Select customer order", 24))
        l.addWidget(label("Select an order to view the required devices.", "muted"))
        columns = W.QHBoxLayout()
        columns.setSpacing(18)
        self.orders_table = W.QTableWidget(0, 2)
        self.orders_table.setHorizontalHeaderLabels(["Order ID", "Devices needed"])
        self.orders_table.verticalHeader().hide()
        self.orders_table.verticalHeader().setDefaultSectionSize(46)
        self.orders_table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
        self.orders_table.setSelectionMode(W.QAbstractItemView.SelectionMode.SingleSelection)
        self.orders_table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.orders_table.setAlternatingRowColors(True)
        self.orders_table.horizontalHeader().setSectionResizeMode(0, W.QHeaderView.ResizeMode.Stretch)
        self.orders_table.horizontalHeader().setSectionResizeMode(1, W.QHeaderView.ResizeMode.ResizeToContents)
        self.orders_table.itemSelectionChanged.connect(self.order_changed)
        columns.addWidget(self.orders_table, 3)
        detail = W.QFrame(objectName="detailPanel")
        dl = W.QVBoxLayout(detail)
        dl.setContentsMargins(16, 16, 16, 16)
        dl.addWidget(heading("Device requirements", 14))
        self.detail_title = label("Select an order.", "muted", True)
        dl.addWidget(self.detail_title)
        self.details = W.QTreeWidget()
        self.details.setColumnCount(2)
        self.details.setHeaderHidden(True)
        self.details.setRootIsDecorated(False)
        self.details.setSelectionMode(W.QAbstractItemView.SelectionMode.NoSelection)
        self.details.header().setSectionResizeMode(0, W.QHeaderView.ResizeMode.Stretch)
        self.details.header().setSectionResizeMode(1, W.QHeaderView.ResizeMode.ResizeToContents)
        dl.addWidget(self.details, 1)
        self.details_total = heading("", 13)
        dl.addWidget(self.details_total)
        columns.addWidget(detail, 2)
        l.addLayout(columns, 1)

    def build_workspace(self):
        l = self.page_layout("workspace", (18, 14, 18, 12))
        line = W.QHBoxLayout()
        self.refresh_button = self.button("Refresh devices", self.refresh_devices, art="refresh")
        self.assign_button = self.button("Assign orders", self.assign_orders, art="orders")
        self.start_button = self.button("Start provisioning", self.start_provisioning, True, art="play")
        for button in (self.refresh_button, self.assign_button, self.start_button):
            line.addWidget(button)
        line.addStretch(1)
        self.loaded = label("0 devices loaded", "muted")
        line.addWidget(self.loaded)
        l.addLayout(line)
        self.device_scroll = W.QScrollArea()
        self.device_scroll.setObjectName("deviceScroll")
        self.device_scroll.setWidgetResizable(True)
        self.device_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.device_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.device_scroll.setFrameShape(W.QFrame.Shape.NoFrame)
        self.device_container = W.QWidget(objectName="deviceArea")
        self.device_row = W.QHBoxLayout(self.device_container)
        self.device_row.setContentsMargins(2, 2, 2, 4)
        self.device_row.setSpacing(12)
        self.device_row.setSizeConstraint(W.QLayout.SizeConstraint.SetMinimumSize)
        self.empty = W.QWidget(objectName="emptyDevices")
        el = W.QVBoxLayout(self.empty)
        el.addStretch()
        emblem = label()
        emblem.setPixmap(icon("usb", GREY, 48).pixmap(48, 48))
        emblem.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.addWidget(emblem)
        t = heading("No devices loaded", 16)
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.addWidget(t)
        note = label("Connect your Nitrokeys and click Refresh devices.", "muted", True)
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.addWidget(note)
        el.addStretch()
        self.device_row.addWidget(self.empty, 1)
        self.device_row.addStretch(0)
        self.device_scroll.setWidget(self.device_container)
        l.addWidget(self.device_scroll, 1)

        self.progress_area = W.QWidget()
        p = W.QVBoxLayout(self.progress_area)
        p.setContentsMargins(0, 0, 0, 0)
        p.setSpacing(7)
        p.addWidget(self.separator())
        self.progress_scroll = W.QScrollArea()
        self.progress_scroll.setWidgetResizable(True)
        self.progress_scroll.setFrameShape(W.QFrame.Shape.NoFrame)
        self.progress_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.progress_scroll.setSizePolicy(W.QSizePolicy.Policy.Expanding, W.QSizePolicy.Policy.Fixed)
        self.progress_content = W.QWidget()
        self.progress_layout = W.QVBoxLayout(self.progress_content)
        self.progress_layout.setContentsMargins(0, 0, 4, 0)
        self.progress_layout.setSpacing(4)
        self.progress_scroll.setWidget(self.progress_content)
        p.addWidget(self.progress_scroll)
        l.addWidget(self.progress_area)
        self.progress_area.hide()

    def build_completion(self):
        l = self.page_layout("completion")
        l.addStretch(1)
        self.completion_icon = label()
        self.completion_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.completion_icon.setPixmap(icon("success", GREEN, 96).pixmap(96, 96))
        l.addWidget(self.completion_icon)
        title = heading("Provisioning complete", 25)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(title)
        note = label("All devices in this order have been provisioned.", "muted", True)
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(note)
        l.addStretch(2)

    def system_theme_changed(self, _):
        if self.theme == "System":
            self.apply_theme("System")

    def apply_theme(self, theme):
        self.theme = theme
        if self.appearance.currentText() != theme:
            blocker = C.QSignalBlocker(self.appearance)
            self.appearance.setCurrentText(theme)
            del blocker
        self.settings.setValue("appearance", theme)
        app = W.QApplication.instance()
        dark = theme == "Dark" or (theme == "System" and app.styleHints().colorScheme() == Qt.ColorScheme.Dark)
        bg, panel = ("#0d1117", "#161b22") if dark else ("#f6f8fa", "#ffffff")
        fg, muted = ("#c9d1d9", "#8b949e") if dark else ("#24292f", "#57606a")
        border, hover = ("#30363d", "#21262d") if dark else ("#d0d7de", "#eaeef2")
        selected = "#3d1f1a" if dark else "#fce8e6"
        accent = "#ff6b5b" if dark else "#c0392b"
        self.error_color = "#ff6b5b" if dark else RED
        self.success_color = "#3fb950" if dark else GREEN
        self.completion_icon.setPixmap(icon("success", self.success_color, 96).pixmap(96, 96))
        self.muted = muted
        roles = G.QPalette.ColorRole
        pal = G.QPalette()
        for role, color in ((roles.Window, bg), (roles.WindowText, fg), (roles.Base, panel),
                            (roles.AlternateBase, bg), (roles.Text, fg), (roles.Button, panel),
                            (roles.ButtonText, fg), (roles.Highlight, selected),
                            (roles.HighlightedText, fg), (roles.PlaceholderText, muted),
                            (roles.ToolTipBase, panel), (roles.ToolTipText, fg)):
            pal.setColor(role, G.QColor(color))
        for role in (roles.WindowText, roles.Text, roles.ButtonText):
            pal.setColor(G.QPalette.ColorGroup.Disabled, role, G.QColor(muted))
        app.setPalette(pal)
        app.setStyleSheet(f"""
            QWidget {{ color:{fg}; }}
            QMainWindow, QWidget#root, QWidget#welcome, QWidget#auth, QWidget#orders, QWidget#workspace,
            QWidget#deviceArea, QWidget#completion {{ background:{bg}; }}
            QWidget#header, QWidget#footer {{ background:{panel}; }}
            QWidget#header {{ border-bottom:1px solid {border}; }}
            QWidget#footer {{ border-top:1px solid {border}; }}
            QLabel {{ background:transparent; }}
            QLabel#muted, QLabel#status, QLabel#fieldLabel {{ color:{muted}; }}
            QLabel#fieldLabel {{ font-size:10pt; font-weight:600; }}
            QLabel#brandAccent {{ color:{RED if not dark else '#ff6b5b'}; }}
            QFrame#separator {{ background:{border}; }}
            QFrame#devicePanel,QFrame#detailPanel {{ background:{panel}; border:1px solid {border}; border-radius:7px; }}
            QWidget#emptyDevices {{ border:1px dashed {border}; border-radius:7px; }}
            QWidget#emptyDevices QLabel {{ border:0; }}
            QPushButton {{ background:{panel}; border:1px solid {border}; border-radius:5px; padding:8px 15px; min-height:20px; }}
            QPushButton:hover {{ background:{hover}; border-color:{muted}; }}
            QPushButton:focus {{ border-color:{accent}; }}
            QPushButton[primary="true"] {{ background:#c0392b; color:white; border-color:#c0392b; font-weight:600; }}
            QPushButton[primary="true"]:hover {{ background:#a93226; }}
            QPushButton:disabled {{ background:{hover}; color:{muted}; border-color:{border}; }}
            QPushButton#tickButton {{ padding:0; }}
            QLineEdit,QComboBox,QPlainTextEdit,QTableWidget,QTreeWidget {{ background:{panel}; border:1px solid {border}; border-radius:5px; selection-background-color:{selected}; selection-color:{fg}; }}
            QLineEdit,QComboBox {{ padding:5px 8px; min-height:22px; }}
            QFrame#devicePanel QLineEdit,QFrame#devicePanel QComboBox {{ min-height:18px; padding:3px 8px; }}
            QFrame#devicePanel QLabel#fieldLabel {{ font-size:9pt; }}
            QLineEdit#readField,QPlainTextEdit#readField {{ background:{bg}; }}
            QLineEdit:focus,QComboBox:focus,QPlainTextEdit:focus {{ border-color:{accent}; }}
            QComboBox::drop-down {{ border:0; width:22px; }}
            QComboBox::down-arrow {{ image:none; width:0; height:0; }}
            QComboBox QAbstractItemView {{ background:{panel}; color:{fg}; selection-background-color:{selected}; }}
            QPlainTextEdit {{ padding:5px; }}
            QPlainTextEdit#activityLog {{ font-family:monospace; font-size:9pt; }}
            QTableWidget,QTreeWidget {{ alternate-background-color:{bg}; gridline-color:{border}; }}
            QTreeWidget {{ border:0; }}
            QTreeWidget::item {{ padding:5px 0; }}
            QHeaderView::section {{ background:{panel}; color:{muted}; border:0; border-bottom:1px solid {border}; padding:9px; font-weight:600; }}
            QProgressBar {{ border:0; border-radius:4px; background:{hover}; text-align:center; }}
            QProgressBar::chunk {{ background:#c0392b; border-radius:4px; }}
            QStatusBar {{ background:{panel}; border-top:1px solid {border}; }}
            QStatusBar::item {{ border:0; }}
            QScrollArea {{ border:0; background:transparent; }}
            QScrollBar:vertical {{ background:{bg}; width:12px; margin:0; }}
            QScrollBar:horizontal {{ background:{bg}; height:12px; margin:0; }}
            QScrollBar::handle:vertical,QScrollBar::handle:horizontal {{ background:{muted}; border-radius:5px; min-height:24px; min-width:24px; }}
            QScrollBar::add-line,QScrollBar::sub-line {{ width:0; height:0; }}
            QScrollBar::add-page,QScrollBar::sub-page {{ background:transparent; }}
        """)
        self.set_auth_message(getattr(self, "auth_state", ""))
        self.refresh_status_style()

    def refresh_status_style(self):
        self.status.setStyleSheet(f"color:{self.error_color if self.status_error else self.muted};")
        self.status_warning.setPixmap(icon("warning", self.error_color, 20).pixmap(20, 20))
        self.status_warning.setVisible(self.status_error)

    def set_status(self, text, error=False, clear_error=False):
        # Background callbacks and progress messages must not immediately erase errors.
        if self.status_error and not error and not clear_error:
            return
        self.status_error = error
        self.status.setText(str(text))
        self.status.setToolTip(str(text) if error else "")
        self.refresh_status_style()

    def show_error(self, title, message):
        detail = str(message).strip() or type(message).__name__
        self.set_status(f"{title}: {detail}" if title else detail, error=True)

    def check_device(self, device, method):
        return safe_check(lambda: getattr(device, method)(), lambda exc: self.show_error(
            f"{text_value(device.name)} — {method}", exc))

    def show_page(self, page):
        self.page = page
        self.stack.setCurrentIndex(page)
        self.footer.setVisible(page != 3)
        self.header_brand.setVisible(page != 0)
        self.back.setVisible(page in (1, 2))
        self.exit.setVisible(page != 4)
        self.next.setText("Get started" if page == 0 else "Finish" if page == 4 else "Next")
        self.step.setText(f"Step {page+1} of 5" if page < 3 else f"Order {self.order_id}")
        self.set_status(("Ready", "Customer authentication", "Select customer order", "Ready", "Provisioning complete")[page], clear_error=True)
        self.update_navigation()
        if page == 3:
            self.recheck_buttons()

    def update_navigation(self):
        self.back.setEnabled(not self.global_busy)
        self.next.setEnabled(not self.global_busy and
                             (self.page in (0, 4) or self.page == 1 and self.customer_valid or
                              self.page == 2 and bool(self.orders_table.selectedItems())))
        self.token.setEnabled(not self.global_busy)
        self.token.setReadOnly(self.customer_valid)
        self.token_tick.setEnabled(not self.global_busy and not self.customer_valid and bool(self.token.text()))
        self.orders_table.setEnabled(not self.global_busy)

    def go_next(self):
        if self.global_busy:
            return
        if self.page == 0:
            self.show_page(1)
            self.token.setFocus()
        elif self.page == 1 and self.customer_valid:
            self.load_orders()
        elif self.page == 2 and self.orders_table.selectedItems():
            self.select_order()
        elif self.page == 4:
            self.close()

    def go_back(self):
        if not self.global_busy and self.page in (1, 2):
            self.show_page(self.page - 1)

    def toggle_token(self):
        reveal = self.token.echoMode() == W.QLineEdit.EchoMode.Password
        self.token.setEchoMode(W.QLineEdit.EchoMode.Normal if reveal else W.QLineEdit.EchoMode.Password)
        self.token_eye.setIcon(icon("eye_off" if reveal else "eye", GREY, 20))
        self.token_eye.setToolTip("Hide token" if reveal else "Reveal token")

    def token_changed(self):
        if not self.customer_valid and getattr(self, "auth_state", "") == "error":
            self.set_auth_message("")
            self.set_status("Customer authentication", clear_error=True)
        if hasattr(self, "next"):
            self.update_navigation()

    def set_auth_message(self, state):
        self.auth_state = state
        messages = {"success": "Customer token validated successfully."}
        self.auth_message.setText(messages.get(state, ""))
        color = self.success_color if state == "success" else self.error_color
        self.auth_message.setStyleSheet(f"color:{color};")

    def validate_customer(self):
        if self.global_busy or self.customer_valid or not self.token.text():
            return
        token = self.token.text()

        def done(_):
            self.customer_valid = True
            self.update_navigation()
            self.set_auth_message("success")
            self.set_status("Customer authenticated")

        def fail(_):
            self.set_auth_message("error")
            self.set_status("Invalid customer token. Please try again.", True)
            self.token.setFocus()
            self.token.selectAll()

        self.run_global("Validating customer token…", lambda: self.p.get_customer(token), done, fail)

    def load_orders(self):
        def work():
            return [(oid, dict(self.p.get_devices_order_id(oid))) for oid in self.p.all_orders]

        def done(rows):
            self.order_rows = rows
            table = self.orders_table
            block = C.QSignalBlocker(table)
            table.clearContents()
            table.setRowCount(len(rows))
            for i, (oid, counts) in enumerate(rows):
                order = W.QTableWidgetItem(str(oid))
                count = W.QTableWidgetItem(str(sum(counts.values())))
                count.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                table.setItem(i, 0, order)
                table.setItem(i, 1, count)
            table.clearSelection()
            del block
            self.order_changed()
            self.show_page(2)
            self.set_status(f"{len(rows)} orders available")

        self.run_global("Loading customer orders…", work, done)

    @C.Slot()
    def order_changed(self):
        selected = self.orders_table.selectedItems()
        self.details.clear()
        self.details_total.clear()
        if selected:
            oid, counts = self.order_rows[selected[0].row()]
            self.detail_title.setText(f"Order {oid}")
            for key, count in counts.items():
                item = W.QTreeWidgetItem([self.device_name(key), str(count)])
                item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.details.addTopLevelItem(item)
            self.details_total.setText(f"Total devices: {sum(counts.values())}")
        else:
            self.detail_title.setText("Select an order.")
        if hasattr(self, "next"):
            self.update_navigation()

    def select_order(self):
        selected = self.orders_table.selectedItems()
        if not selected:
            return
        oid = self.order_rows[selected[0].row()][0]

        def done(_):
            self.order_id = oid
            self.show_page(3)
            # Open the larger workspace while keeping the window within the screen.
            screen = self.screen().availableGeometry()
            if not self.isMaximized():
                self.resize(min(1380, screen.width()-30), min(900, screen.height()-48))
            self.refresh_progress()

        self.run_global("Selecting order…", lambda: self.p.choose_order(oid), done)

    def launch(self, fn, done, failed):
        job = Job(fn, self)
        self.jobs[job] = (done, failed)
        job.finished.connect(self.job_finished, Qt.ConnectionType.QueuedConnection)
        job.start()

    @C.Slot()
    def job_finished(self):
        job = self.sender()
        callbacks = self.jobs.pop(job, None)
        if callbacks is None:
            return
        done, failed = callbacks
        result, error = job.result, job.error
        job.deleteLater()
        try:
            if error is None:
                done(result)
            else:
                failed(error)
        except Exception as exc:
            # Also report exceptions raised while applying a worker's result.
            if not self.jobs and self.global_busy:
                self.batch_running = False
                self.set_global_busy(False)
            self.show_error("Operation failed", exc)

    def set_global_busy(self, busy, message=None):
        self.global_busy = busy
        self.working_bar.setVisible(busy and not self.batch_running)
        if message:
            self.set_status(message, clear_error=True)
        self.update_navigation()
        if self.page == 3:
            for panel in self.panels:
                panel.update_input_controls()
            self.recheck_buttons()

    def run_global(self, message, fn, done, failed=None):
        if self.global_busy:
            return
        self.set_global_busy(True, message)

        def ok(result):
            self.set_global_busy(False)
            self.set_status("Ready")
            done(result)

        def fail(exc):
            self.set_global_busy(False)
            if failed:
                failed(exc)
            else:
                self.show_error("Operation failed", exc)

        self.launch(fn, ok, fail)

    def clear_panels(self):
        for panel in self.panels:
            panel.detach()
            self.device_row.removeWidget(panel)
            panel.deleteLater()
        self.panels = []
        self.empty.show()
        self.loaded.setText("0 devices loaded")
        self.order_excess = False

    def refresh_devices(self):
        if self.global_busy or any(panel.config_busy for panel in self.panels):
            return
        self.clear_panels()

        def done(_):
            for dev in self.p.devices:
                panel = DevicePanel(self, dev)
                self.panels.append(panel)
                self.device_row.insertWidget(len(self.panels)-1, panel)
            self.empty.setVisible(not self.panels)
            # Register all panels before callbacks can be serviced.
            for panel in self.panels:
                panel.device.set_ui(panel.ui)
            self.loaded.setText(f"{len(self.panels)} devices loaded")
            self.device_scroll.horizontalScrollBar().setValue(0)
            self.recheck_buttons()

        self.run_global("Refreshing devices…", self.p.get_devices, done)

    def recheck_buttons(self):
        if self.page != 3:
            return
        self.refresh_button.setEnabled(not self.global_busy and not any(p.config_busy for p in self.panels))
        if self.global_busy:
            self.assign_button.setEnabled(False)
            self.start_button.setEnabled(False)
            return
        # Only evaluate the backend devices associated with the current panels.
        devices = [p.device for p in self.panels]
        can_assign = False
        can_start = bool(devices) and all(self.check_device(d, "is_ready") for d in devices)
        too_many = False
        if devices and all(self.check_device(d, "ready_for_order") for d in devices):
            try:
                can_assign = bool(self.p.ready_for_order_assignment())
                too_many = not can_assign
            except Exception as exc:
                self.show_error("Could not check order assignment readiness", exc)
                can_assign = False
        self.assign_button.setEnabled(can_assign)
        self.start_button.setEnabled(can_start)
        if too_many:
            self.order_excess = True
            self.show_error("", "More devices connected than in order")
        else:
            if self.order_excess and self.status.text() == "More devices connected than in order":
                self.set_status("Ready", clear_error=True)
            self.order_excess = False

    def configure_device(self, panel, fn):
        if self.global_busy or panel.config_busy or not panel.active:
            return
        self.set_status("Ready", clear_error=True)
        panel.config_busy = True
        panel.update_input_controls()
        # Only Refresh is globally guarded during individual blocking operations;
        # Assign and Start remain controlled by the backend readiness methods.
        self.refresh_button.setEnabled(False)

        def release():
            panel.config_busy = False
            panel.update_input_controls()
            self.refresh_button.setEnabled(not self.global_busy and not any(p.config_busy for p in self.panels))

        def done(_):
            release()

        def fail(_):
            release()
            # Do not include raw exception strings in case they contain a PIN.
            self.show_error("Device configuration failed", "The device operation failed. Please try again.")

        self.launch(fn, done, fail)

    def assign_orders(self):
        if self.global_busy or not self.assign_button.isEnabled():
            return
        self.run_global("Assigning orders…", self.p.assign_orders,
                        lambda _: self.set_status("Orders assigned"))

    def start_provisioning(self):
        if self.global_busy or not self.start_button.isEnabled():
            return
        self.batch_running = True
        self.batch_pending = len(self.panels)
        self.batch_errors = 0
        self.set_global_busy(True, "Provisioning devices…")
        for panel in self.panels:
            def failed(exc, panel=panel):
                # Defensive only: the backend normally handles its own errors.
                self.batch_errors += 1
                self.show_error(f"{text_value(panel.device.name)} — provisioning failed", exc)
                panel.append_log("Provisioning worker stopped unexpectedly.")
                self.device_finished()
            self.launch(panel.device.perform_provision, lambda _: self.device_finished(), failed)

    def device_finished(self):
        self.batch_pending -= 1
        if self.batch_pending:
            return
        self.set_status("Updating orders…")
        self.working_bar.show()

        def done(_):
            # Keep the global busy guard until the counters are refreshed.
            if not self.batch_errors:
                W.QMessageBox.information(self, "Provisioning complete", "Current batch of devices provisioned")
            self.refresh_progress(after_batch=True)

        def failed(exc):
            self.batch_running = False
            self.set_global_busy(False)
            self.show_error("Order update failed", exc)

        self.launch(self.p.update_all_orders, done, failed)

    def counts(self, after_batch=False):
        pending = dict(self.p.get_devices_orders())
        # Check the freshly fetched pending counts directly. An empty mapping
        # or zero for every device type means the order is complete.
        if after_batch and all(count == 0 for count in pending.values()):
            return True, []

        # Totals are only needed to render progress bars on the workspace.
        total = dict(self.p.get_devices_orders(self.p.orders))
        rows = []
        for key in dict.fromkeys([*total, *pending]):
            count = total.get(key, 0)
            remaining = pending.get(key, 0)
            if count == 0 and remaining == 0:
                continue
            if count < 0 or remaining < 0 or remaining > count:
                raise ValueError(f"Inconsistent order counts for {key}.")
            rows.append((key, count - remaining, count))
        return False, rows

    def refresh_progress(self, after_batch=False):
        if not after_batch:
            self.set_global_busy(True, "Loading order progress…")

        def done(result):
            order_complete, rows = result
            self.batch_running = False
            if order_complete:
                self.show_page(4)
            else:
                self.render_progress(rows)
            self.set_global_busy(False)
            if not order_complete:
                self.set_status("Ready")

        def failed(exc):
            self.batch_running = False
            self.set_global_busy(False)
            self.show_error("Could not refresh order progress", exc)

        self.launch(lambda: self.counts(after_batch), done, failed)

    def render_progress(self, rows):
        for key in list(self.progress_rows):
            if key not in {r[0] for r in rows}:
                widget, _, _ = self.progress_rows.pop(key)
                self.progress_layout.removeWidget(widget)
                widget.deleteLater()
        for index, (key, complete, total) in enumerate(rows):
            if key not in self.progress_rows:
                widget = W.QWidget()
                l = W.QHBoxLayout(widget)
                l.setContentsMargins(0, 0, 0, 0)
                l.setSpacing(12)
                name = label(self.device_name(key), "fieldLabel")
                name.setMinimumWidth(180)
                l.addWidget(name)
                bar = W.QProgressBar()
                bar.setTextVisible(False)
                bar.setFixedHeight(12)
                l.addWidget(bar, 1)
                counter = label()
                counter.setMinimumWidth(85)
                counter.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                l.addWidget(counter)
                self.progress_rows[key] = widget, bar, counter
            widget, bar, counter = self.progress_rows[key]
            self.progress_layout.insertWidget(index, widget)
            bar.setRange(0, int(total))
            bar.setValue(int(complete))
            counter.setText(f"{complete} of {total}")
        self.progress_scroll.setFixedHeight(min(156, max(25, len(rows)*25)))
        self.progress_area.setVisible(bool(rows))

    def closeEvent(self, event):
        if self.jobs or self.global_busy:
            self.set_status("Please wait for the current device operations to finish.", True)
            event.ignore()
            return
        for panel in self.panels:
            panel.detach()
        self.token.clear()
        self.settings.sync()
        event.accept()


def main():
    app = W.QApplication(sys.argv)
    app.setStyle("Fusion")
    font = app.font()
    font.setPointSize(11)
    app.setFont(font)
    try:
        assets = LogoAssets(HERE / "logo.svg")
        p = Provisioner()
        window = MainWindow(p, assets)
    except Exception as exc:
        # No normal window exists yet. Use a small fallback window with the
        # same status-bar error treatment rather than a modal error dialog.
        window = W.QMainWindow()
        window.setWindowTitle(TITLE)
        window.resize(740, 300)
        content = W.QWidget()
        layout = W.QVBoxLayout(content)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addWidget(heading(TITLE, 20))
        layout.addStretch()
        close = W.QPushButton("Close")
        close.clicked.connect(window.close)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        window.setCentralWidget(content)
        bar = window.statusBar()
        bar.setSizeGripEnabled(False)
        bar.setMinimumHeight(42)
        dark = app.styleHints().colorScheme() == Qt.ColorScheme.Dark
        error_color = "#ff6b5b" if dark else RED
        warning = label()
        warning.setPixmap(icon("warning", error_color, 20).pixmap(20, 20))
        bar.addWidget(warning)
        message = label(f"Cannot start the provisioner: {exc}", wrap=True)
        message.setStyleSheet(f"color:{error_color};")
        message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        message.setToolTip(message.text())
        bar.addWidget(message, 1)
        window.show()
        app.exec()
        return 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
