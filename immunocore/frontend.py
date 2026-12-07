"""ImmunoCore FRONTEND - the desktop application window.   Run:  python frontend.py

Needs only backend.py next to it (plus PyQt6 and psycopg2-binary).

On start-up the backend creates the database and tables if they do not exist.
You then sign in (the very first run asks you to create the administrator).

Pages:  Dashboard | Patients | Vaccinations | Due & Overdue | Stock | Reports | Administration
"""
from __future__ import annotations

import sys
import time
from datetime import date, datetime, timedelta

from PyQt6.QtCore import QDate, QEvent, QMarginsF, QPointF, QRectF, Qt, QTimer, QUrl
from PyQt6.QtGui import (QAction, QBrush, QColor, QCursor, QDesktopServices, QFont, QFontMetrics,
                         QKeySequence, QPageLayout, QPageSize, QPainter, QPalette, QPdfWriter, QPen,
                         QTextDocument)
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem, QTabWidget,
    QVBoxLayout, QWidget)

import backend as bk
from backend import (APP_NAME, APP_TITLE, APP_VERSION, GENDER_LABELS, ROLE_DESCRIPTIONS, ROLES,
                     SETTING_SPECS, AuthError, DatabaseError, DbConfig, ImmunoCoreBackend, ImmunoError,
                     Patient, build_certificate_html)

# =====================================================================
# THEMES
# =====================================================================
THEMES = {
    "light": dict(bg="#f3f6f8", panel="#ffffff", alt="#f7fafb", text="#1b2b34", muted="#5f7380",
                  primary="#0b7a75", primary_hover="#096661", primary_text="#ffffff",
                  border="#d3dde3", accent="#e4f1f0", select="#cde9e6", header="#e9f0f3",
                  side="#0f2e33", side_text="#d6ebea", danger="#c62828", warn="#b26a00",
                  ok="#2e7d32", gray="#78909c", bar="#0b7a75", bar2="#e08e0b"),
    "dark": dict(bg="#11181c", panel="#1a2429", alt="#1e2a30", text="#e3edf0", muted="#8fa5af",
                 primary="#26a69a", primary_hover="#2bbbad", primary_text="#06201d",
                 border="#2f3f47", accent="#223941", select="#245a58", header="#223038",
                 side="#0a1316", side_text="#c5dcdb", danger="#ef5350", warn="#ffb74d",
                 ok="#66bb6a", gray="#90a4ae", bar="#26a69a", bar2="#ffb74d"),
}

_QSS = """
QWidget { color: @text@; font-size: 10pt; }
QMainWindow, QDialog, QStackedWidget, QWidget#page { background: @bg@; }
QFrame#card { background: @panel@; border: 1px solid @border@; border-radius: 10px; }
QLabel#kpiValue { font-size: 22pt; font-weight: 700; color: @primary@; }
QLabel#kpiLabel { color: @muted@; }
QLabel#title { font-size: 17pt; font-weight: 700; }
QLabel#muted { color: @muted@; }
QLabel#error { color: @danger@; }
QLabel#hint { background: @accent@; border-radius: 6px; padding: 8px; }
QLineEdit, QPlainTextEdit, QSpinBox, QDateEdit, QComboBox {
    background: @panel@; border: 1px solid @border@; border-radius: 6px; padding: 5px 8px;
    selection-background-color: @select@; selection-color: @text@; }
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDateEdit:focus, QComboBox:focus { border: 1px solid @primary@; }
QComboBox QAbstractItemView { background: @panel@; selection-background-color: @select@; selection-color: @text@; }
QPushButton { background: @panel@; border: 1px solid @border@; border-radius: 6px; padding: 6px 14px; }
QPushButton:hover { background: @accent@; }
QPushButton:disabled { color: @muted@; background: @bg@; }
QPushButton#primary { background: @primary@; color: @primary_text@; border: none; font-weight: 600; }
QPushButton#primary:hover { background: @primary_hover@; }
QPushButton#primary:disabled { background: @border@; color: @muted@; }
QPushButton#danger { color: @danger@; }
QTableWidget { background: @panel@; alternate-background-color: @alt@; border: 1px solid @border@;
    gridline-color: @border@; selection-background-color: @select@; selection-color: @text@; }
QHeaderView::section { background: @header@; border: none; border-bottom: 1px solid @border@;
    border-right: 1px solid @border@; padding: 6px; font-weight: 600; }
QTabWidget::pane { border: 1px solid @border@; border-radius: 6px; background: @bg@; top: -1px; }
QTabBar::tab { padding: 7px 16px; background: @header@; border: 1px solid @border@; border-bottom: none;
    border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; }
QTabBar::tab:selected { background: @panel@; font-weight: 600; }
QGroupBox { border: 1px solid @border@; border-radius: 8px; margin-top: 14px; padding: 12px; background: @panel@; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; font-weight: 600; }
QFrame#sidebar { background: @side@; }
QLabel#brand { color: #ffffff; font-size: 16pt; font-weight: 700; padding: 18px 16px 0 16px; }
QLabel#brandSub { color: @side_text@; padding: 0 16px 14px 16px; font-size: 8pt; }
QListWidget#nav { background: transparent; border: none; outline: none; }
QListWidget#nav::item { color: @side_text@; padding: 11px 16px; border-radius: 8px; margin: 2px 8px; }
QListWidget#nav::item:selected { background: @primary@; color: @primary_text@; }
QListWidget#nav::item:hover:!selected { background: rgba(255, 255, 255, 25); }
QLabel#userBox { color: @side_text@; padding: 6px 16px; }
QPushButton#sideButton { background: transparent; color: @side_text@; border: 1px solid rgba(255, 255, 255, 60); }
QPushButton#sideButton:hover { background: rgba(255, 255, 255, 25); }
QStatusBar, QMenuBar { background: @header@; color: @muted@; }
QMenu { background: @panel@; border: 1px solid @border@; }
QMenu::item { padding: 6px 22px; }
QMenu::item:selected { background: @select@; color: @text@; }
QToolTip { background: @panel@; color: @text@; border: 1px solid @border@; padding: 4px; }
QSplitter::handle { background: @border@; }
"""


def build_stylesheet(theme: dict) -> str:
    css = _QSS
    for key, value in theme.items():
        css = css.replace(f"@{key}@", value)
    return css


# status text -> theme colour name
STATUS_COLOURS = {"Overdue": "danger", "Due soon": "warn", "Upcoming": "gray", "OK": "ok", "LOW": "warn",
                  "OUT": "danger", "EXPIRING": "warn", "EXPIRED": "danger", "EMPTY": "gray",
                  "valid": "ok", "voided": "gray", "Complete": "ok", "In progress": "warn",
                  "Severe": "danger", "Moderate": "warn", "Mild": "ok", "Archived": "gray",
                  "Active": "ok", "Locked": "danger"}


# =====================================================================
# SMALL HELPERS
# =====================================================================
def fmt(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def sort_key(value):
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    return str(value).lower()


def to_qdate(d: date | None) -> QDate:
    d = d or date.today()
    return QDate(d.year, d.month, d.day)


def warn(parent, message: str, title: str = "ImmunoCore") -> None:
    QMessageBox.warning(parent, title, message)


def info(parent, message: str, title: str = "ImmunoCore") -> None:
    QMessageBox.information(parent, title, message)


def ask(parent, message: str, title: str = "Please confirm") -> bool:
    answer = QMessageBox.question(parent, title, message,
                                  QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                  QMessageBox.StandardButton.No)
    return answer == QMessageBox.StandardButton.Yes


def guarded(parent, fn, *args):
    """Run fn(*args); show friendly messages for expected errors instead of crashing."""
    try:
        return fn(*args)
    except (ImmunoError, ValueError) as exc:
        warn(parent, str(exc))
    except Exception as exc:                                  # unexpected: log it, keep the app alive
        bk.log.exception("Unexpected error")
        warn(parent, f"Something unexpected went wrong:\n{exc}\n\nDetails were written to the log file.")
    return None


def save_html_as_pdf(html: str, path: str) -> None:
    writer = QPdfWriter(path)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setResolution(110)
    try:
        writer.setPageMargins(QMarginsF(15, 15, 15, 15), QPageLayout.Unit.Millimeter)
    except Exception:
        pass
    doc = QTextDocument()
    doc.setHtml(html)
    printer = getattr(doc, "print", None) or getattr(doc, "print_")
    printer(writer)


def open_file(path: str) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


# =====================================================================
# DATA TABLE: sortable, read-only, colour-coded statuses
# =====================================================================
ROW_ROLE = Qt.ItemDataRole.UserRole.value + 1      # PyQt6 enums do not support '+'


class SortItem(QTableWidgetItem):
    """Sorts by a real value (number / ISO date) instead of by the displayed text."""

    def __init__(self, text: str, key):
        super().__init__(text)
        self._key = key

    def __lt__(self, other):
        a, b = self._key, getattr(other, "_key", None)
        try:
            return a < b
        except TypeError:
            return str(a) < str(b)


class DataTable(QTableWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[dict] = []
        self.columns: list[tuple[str, str]] = []
        self.theme = THEMES["light"]
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setStretchLastSection(True)
        self.setSortingEnabled(True)
        self.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)   # keep query order until clicked

    def set_theme(self, theme: dict) -> None:
        self.theme = theme

    def set_data(self, columns: list[tuple[str, str]], rows: list[dict]) -> None:
        header = self.horizontalHeader()
        section, order = header.sortIndicatorSection(), header.sortIndicatorOrder()
        self.setSortingEnabled(False)
        self.clearContents()
        self.columns, self.rows = columns, rows
        self.setColumnCount(len(columns))
        self.setHorizontalHeaderLabels([label for _, label in columns])
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, (key, _) in enumerate(columns):
                value = row.get(key)
                item = SortItem(fmt(value), sort_key(value))
                if c == 0:
                    item.setData(ROW_ROLE, r)
                colour = STATUS_COLOURS.get(item.text())
                if colour:
                    item.setForeground(QBrush(QColor(self.theme[colour])))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                elif row.get("status") in ("voided", "Archived") or row.get("is_active") is False:
                    item.setForeground(QBrush(QColor(self.theme["gray"])))
                self.setItem(r, c, item)
        self.resizeColumnsToContents()
        for c in range(len(columns)):
            self.setColumnWidth(c, min(max(self.columnWidth(c) + 8, 70), 340))
        self.setSortingEnabled(True)
        if section >= 0:
            header.setSortIndicator(section, order)

    def selected_row(self) -> dict | None:
        if not self.selectedItems():
            return None
        item = self.item(self.currentRow(), 0)
        idx = item.data(ROW_ROLE) if item else None
        return self.rows[idx] if idx is not None and 0 <= idx < len(self.rows) else None

    def select_where(self, key: str, value) -> bool:
        """Select (and scroll to) the row whose data[key] == value, whatever the sort order."""
        for r in range(self.rowCount()):
            item = self.item(r, 0)
            idx = item.data(ROW_ROLE) if item else None
            if idx is not None and self.rows[idx].get(key) == value:
                self.selectRow(r)
                self.scrollToItem(item)
                return True
        return False

    def export_rows(self) -> tuple[list[dict], list[str]]:
        """Rows as displayed (labels as column names) for CSV export."""
        labels = [label for _, label in self.columns]
        out = [{label: row.get(key) for key, label in self.columns} for row in self.rows]
        return out, labels


# =====================================================================
# KPI CARD and BAR CHART (drawn with QPainter - no extra packages needed)
# =====================================================================
class KpiCard(QFrame):
    def __init__(self, label: str, value: str = "-", parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(2)
        self.value = QLabel(value)
        self.value.setObjectName("kpiValue")
        self.caption = QLabel(label)
        self.caption.setObjectName("kpiLabel")
        layout.addWidget(self.value)
        layout.addWidget(self.caption)

    def set_value(self, value, colour: str | None = None) -> None:
        self.value.setText(str(value))
        self.value.setStyleSheet(f"color: {colour};" if colour else "")


class BarChart(QWidget):
    """Vertical bars (time series) or horizontal bars (rankings, percentages)."""

    def __init__(self, title: str = "", horizontal: bool = False, max_value: float | None = None,
                 suffix: str = "", parent=None):
        super().__init__(parent)
        self.title, self.horizontal, self.fixed_max, self.suffix = title, horizontal, max_value, suffix
        self.items: list[tuple[str, float]] = []
        self.colour = QColor(THEMES["light"]["bar"])
        self.text_colour: QColor | None = None
        self.setMinimumHeight(220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_theme(self, theme: dict, bar: str = "bar") -> None:
        """Colours come from the app theme (the widget palette is not reliable under style sheets)."""
        self.colour = QColor(theme[bar])
        self.text_colour = QColor(theme["text"])

    def set_data(self, items: list[tuple[str, float]], colour: str | None = None) -> None:
        self.items = items
        if colour:
            self.colour = QColor(colour)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        text_colour = self.text_colour or self.palette().color(QPalette.ColorRole.WindowText)
        muted = QColor(text_colour)
        muted.setAlpha(140)
        w, h = self.width(), self.height()
        bold = QFont(self.font())
        bold.setBold(True)
        p.setFont(bold)
        p.setPen(text_colour)
        p.drawText(QPointF(8, 18), self.title)
        p.setFont(self.font())
        fm = QFontMetrics(self.font())
        if not self.items:
            p.setPen(muted)
            p.drawText(QPointF(w / 2 - 30, h / 2), "No data yet")
            p.end()
            return
        top = 30
        maximum = self.fixed_max or max((v for _, v in self.items), default=1) or 1
        p.setBrush(QBrush(self.colour))
        if self.horizontal:
            label_w = min(190, int(w * 0.38))
            right_pad = 56
            plot_w = max(w - label_w - right_pad - 12, 20)
            row_h = max(min((h - top - 8) / len(self.items), 34), 18)
            for i, (label, value) in enumerate(self.items):
                y = top + i * row_h
                p.setPen(text_colour)
                p.drawText(QPointF(8, y + row_h / 2 + fm.ascent() / 2 - 2),
                           fm.elidedText(label, Qt.TextElideMode.ElideRight, label_w - 8))
                bar_w = plot_w * (value / maximum)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(QRectF(label_w, y + 4, max(bar_w, 2), row_h - 8), 4, 4)
                p.setPen(text_colour)
                p.drawText(QPointF(label_w + bar_w + 6, y + row_h / 2 + fm.ascent() / 2 - 2),
                           f"{value:g}{self.suffix}")
        else:
            left, bottom = 34, 24
            plot_w, plot_h = w - left - 10, h - top - bottom
            p.setPen(QPen(muted, 1))
            p.drawLine(left, top + plot_h, left + plot_w, top + plot_h)
            p.drawText(QPointF(4, top + 10), f"{maximum:g}")
            slot = plot_w / len(self.items)
            bar_w = slot * 0.62
            for i, (label, value) in enumerate(self.items):
                bar_h = plot_h * (value / maximum)
                x = left + i * slot + (slot - bar_w) / 2
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(self.colour))
                p.drawRoundedRect(QRectF(x, top + plot_h - bar_h, bar_w, max(bar_h, 1)), 3, 3)
                p.setPen(text_colour)
                if value and bar_w > 16:
                    p.drawText(QPointF(x + bar_w / 2 - fm.horizontalAdvance(f"{value:g}") / 2,
                                       top + plot_h - bar_h - 4), f"{value:g}")
                p.setPen(muted)
                p.drawText(QPointF(x + bar_w / 2 - fm.horizontalAdvance(label) / 2, h - 7), label)
        p.end()


# =====================================================================
# GENERIC FORM DIALOG (used for almost every "add / edit" window)
# =====================================================================
class Field:
    """kind: text | multiline | int | int_opt | bool | choice | date | date_opt | password"""

    def __init__(self, key: str, label: str, kind: str = "text", *, required: bool = False,
                 choices: list | None = None, default=None, minimum: int = 0, maximum: int = 1_000_000,
                 placeholder: str = "", min_date: date | None = None, max_date: date | None = None):
        self.key, self.label, self.kind, self.required = key, label, kind, required
        self.choices, self.default, self.minimum, self.maximum = choices or [], default, minimum, maximum
        self.placeholder, self.min_date, self.max_date = placeholder, min_date, max_date


class FormDialog(QDialog):
    def __init__(self, title: str, fields: list[Field], values: dict | None = None, parent=None,
                 validator=None, ok_text: str = "Save", intro: str = ""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        self.fields, self.validator = fields, validator
        self.widgets: dict[str, QWidget] = {}
        values = values or {}
        layout = QVBoxLayout(self)
        if intro:
            note = QLabel(intro)
            note.setWordWrap(True)
            note.setObjectName("muted")
            layout.addWidget(note)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        for f in fields:
            widget = self._make(f, values.get(f.key, f.default))
            self.widgets[f.key] = widget
            form.addRow(f.label + (" *" if f.required else ""), widget)
        layout.addLayout(form)
        self.error = QLabel("")
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText(ok_text)
        ok.setObjectName("primary")
        buttons.accepted.connect(self.try_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # -- building widgets ------------------------------------------------
    def _make(self, f: Field, value):
        if f.kind in ("text", "password"):
            w = QLineEdit("" if value is None else str(value))
            w.setPlaceholderText(f.placeholder)
            if f.kind == "password":
                w.setEchoMode(QLineEdit.EchoMode.Password)
            return w
        if f.kind == "multiline":
            w = QPlainTextEdit("" if value is None else str(value))
            w.setFixedHeight(84)
            w.setPlaceholderText(f.placeholder)
            return w
        if f.kind in ("int", "int_opt"):
            w = QSpinBox()
            if f.kind == "int_opt":
                w.setRange(f.minimum - 1, f.maximum)
                w.setSpecialValueText("not set")
                w.setValue(f.minimum - 1 if value is None else int(value))
            else:
                w.setRange(f.minimum, f.maximum)
                w.setValue(f.minimum if value is None else int(value))
            return w
        if f.kind == "bool":
            w = QCheckBox(f.placeholder)
            w.setChecked(bool(value))
            return w
        if f.kind == "choice":
            w = QComboBox()
            for choice in f.choices:
                label, data = choice if isinstance(choice, tuple) else (str(choice), choice)
                w.addItem(label, data)
            index = w.findData(value)
            w.setCurrentIndex(index if index >= 0 else 0)
            return w
        if f.kind in ("date", "date_opt"):
            w = QDateEdit()
            w.setCalendarPopup(True)
            w.setDisplayFormat("yyyy-MM-dd")
            w.setMinimumDate(to_qdate(f.min_date or date(1900, 1, 1)))
            w.setMaximumDate(to_qdate(f.max_date or date.today()))
            if f.kind == "date_opt":
                w.setSpecialValueText("not set")
                w.setDate(w.minimumDate() if value is None else to_qdate(value))
            else:
                w.setDate(to_qdate(value or min(date.today(), f.max_date or date.today())))
            return w
        raise ValueError(f"Unknown field kind {f.kind}")

    def _read(self, f: Field):
        w = self.widgets[f.key]
        if f.kind in ("text", "password"):
            text = w.text() if f.kind == "password" else w.text().strip()
            return text or None
        if f.kind == "multiline":
            return w.toPlainText().strip() or None
        if f.kind == "int":
            return w.value()
        if f.kind == "int_opt":
            return None if w.value() == f.minimum - 1 else w.value()
        if f.kind == "bool":
            return w.isChecked()
        if f.kind == "choice":
            return w.currentData()
        if f.kind == "date":
            return w.date().toPyDate()
        if f.kind == "date_opt":
            return None if w.date() == w.minimumDate() else w.date().toPyDate()

    def values(self) -> dict:
        return {f.key: self._read(f) for f in self.fields}

    def try_accept(self) -> None:
        vals = self.values()
        for f in self.fields:
            if f.required and vals[f.key] in (None, ""):
                self.error.setText(f"{f.label} is required.")
                return
        if self.validator:
            problem = self.validator(vals)
            if problem:
                self.error.setText(problem)
                return
        self.accept()


def choose_dialog(parent, title: str, fields: list[Field], values=None, validator=None,
                  ok_text="Save", intro="") -> dict | None:
    """Show a FormDialog; return its values, or None when cancelled."""
    dialog = FormDialog(title, fields, values, parent, validator, ok_text, intro)
    return dialog.values() if dialog.exec() else None


def password_fields(with_old: bool = False) -> list[Field]:
    fields = [Field("old", "Current password", "password", required=True)] if with_old else []
    return fields + [Field("new", "New password", "password", required=True,
                           placeholder="at least 8 characters, letters and numbers"),
                     Field("confirm", "Repeat new password", "password", required=True)]


def password_validator(vals: dict) -> str | None:
    if vals["new"] != vals["confirm"]:
        return "The two passwords do not match."
    return bk.validate_password_strength(vals["new"])


# =====================================================================
# CONNECTION / FIRST-RUN / LOGIN DIALOGS
# =====================================================================
class ConnectionDialog(QDialog):
    """Shown when PostgreSQL cannot be reached or rejects the login."""

    def __init__(self, config: DbConfig, error: str = ""):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} - connect to PostgreSQL")
        self.setMinimumWidth(440)
        self.host = QLineEdit(config.host)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(config.port)
        self.dbname = QLineEdit(config.dbname)
        self.user = QLineEdit(config.user)
        self.password = QLineEdit(config.password)
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText("the password you chose when installing PostgreSQL")
        self.seed = QCheckBox("Load sample data if the database is new")
        self.seed.setChecked(config.seed_sample)
        form = QFormLayout()
        for label, widget in (("Host", self.host), ("Port", self.port), ("Database name", self.dbname),
                              ("User", self.user), ("Password", self.password)):
            form.addRow(label, widget)
        form.addRow("", self.seed)
        layout = QVBoxLayout(self)
        if error:
            msg = QLabel(error)
            msg.setWordWrap(True)
            msg.setObjectName("error")
            layout.addWidget(msg)
        layout.addLayout(form)
        note = QLabel("The database is created automatically if it does not exist.\n"
                      "The password is used for this session only and is never saved.")
        note.setObjectName("muted")
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("Connect")
        ok.setObjectName("primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.password.setFocus()

    def config(self) -> DbConfig:
        return DbConfig(host=self.host.text().strip() or "localhost", port=self.port.value(),
                        dbname=self.dbname.text().strip() or "immunocore",
                        user=self.user.text().strip() or "postgres",
                        password=self.password.text(), seed_sample=self.seed.isChecked())


class LoginDialog(QDialog):
    def __init__(self, backend: ImmunoCoreBackend, username: str = ""):
        super().__init__()
        self.backend, self.user = backend, None
        self.setWindowTitle(f"{APP_NAME} - sign in")
        self.setMinimumWidth(380)
        layout = QVBoxLayout(self)
        title = QLabel(APP_NAME)
        title.setObjectName("title")
        sub = QLabel("Immunization Management System")
        sub.setObjectName("muted")
        layout.addWidget(title)
        layout.addWidget(sub)
        form = QFormLayout()
        self.username = QLineEdit(username)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Username", self.username)
        form.addRow("Password", self.password)
        layout.addLayout(form)
        self.error = QLabel("")
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("Sign in")
        ok.setObjectName("primary")
        buttons.accepted.connect(self.try_login)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        (self.password if username else self.username).setFocus()

    def try_login(self) -> None:
        try:
            self.user = self.backend.auth.login(self.username.text(), self.password.text())
        except AuthError as exc:
            self.error.setText(str(exc))
            self.password.clear()
            self.password.setFocus()
            return
        except ImmunoError as exc:
            self.error.setText(str(exc))
            return
        self.accept()


# =====================================================================
# PAGE BASE CLASS AND SHARED PIECES
# =====================================================================
class Page(QWidget):
    """Every screen in the sidebar. refresh() is called each time the page is shown."""

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.setObjectName("page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.win = win
        self.backend: ImmunoCoreBackend = win.backend

    @property
    def theme(self) -> dict:
        return self.win.theme

    def can(self, permission: str) -> bool:
        return self.backend.auth.can(permission)

    def run(self, fn, *args):
        return guarded(self, fn, *args)

    def status(self, message: str) -> None:
        self.win.statusBar().showMessage(message, 7000)

    def header(self, text: str, *widgets: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        title = QLabel(text)
        title.setObjectName("title")
        row.addWidget(title)
        row.addStretch(1)
        for w in widgets:
            row.addWidget(w)
        return row

    def button(self, text: str, slot, primary: bool = False, danger: bool = False, tip: str = "") -> QPushButton:
        btn = QPushButton(text)
        if primary:
            btn.setObjectName("primary")
        elif danger:
            btn.setObjectName("danger")
        if tip:
            btn.setToolTip(tip)
        btn.clicked.connect(lambda _=False: self.run(slot))
        return btn

    def table(self) -> DataTable:
        t = DataTable()
        t.set_theme(self.theme)
        return t

    def export_table(self, table: DataTable, label: str) -> None:
        rows, _labels = table.export_rows()
        if not rows:
            info(self, "There is nothing to export yet.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export to CSV", f"{label}_{date.today()}.csv",
                                              "CSV files (*.csv)")
        if not path:
            return
        count = self.backend.reports.export_rows(path, rows, label)
        self.status(f"Exported {count} row(s) to {path}")

    def refresh(self) -> None:
        pass


HISTORY_COLUMNS = [("vaccine", "Vaccine"), ("dose_text", "Dose"), ("date_administered", "Date given"),
                   ("batch_number", "Batch"), ("administered_by", "Given by"), ("facility", "Facility"),
                   ("site", "Site"), ("status", "Status"), ("remarks", "Remarks")]


def history_rows(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        remarks = []
        if r.get("override_reason"):
            remarks.append(f"Override: {r['override_reason']}")
        if r.get("voided_reason"):
            remarks.append(f"Voided: {r['voided_reason']}")
        if r.get("adverse_events"):
            remarks.append(f"{r['adverse_events']} adverse event(s)")
        if r.get("notes"):
            remarks.append(r["notes"])
        out.append({**r, "dose_text": f"{r['dose_number']} / {r['doses_required']}",
                    "remarks": " | ".join(remarks)})
    return out


def void_record_dialog(page: Page, record: dict) -> bool:
    """Ask for a reason and void the record. Returns True when something changed."""
    if record["status"] != "valid":
        info(page, "This record is already voided.")
        return False
    vals = choose_dialog(
        page, "Void vaccination record",
        [Field("reason", "Reason", "multiline", required=True, placeholder="e.g. entered for the wrong patient"),
         Field("restock", "Stock", "bool", placeholder="Return the dose to stock (it was never actually used)")],
        ok_text="Void record",
        intro=f"{record['vaccine']} dose {record['dose_number']} given on {record['date_administered']}.\n"
              "The record stays in the history, marked as voided, with who did it and why.")
    if vals is None:
        return False
    page.backend.vaccinations.void(record["record_id"], vals["reason"], vals["restock"])
    page.status("Record voided.")
    return True


def adverse_dialog(page: Page, record: dict) -> bool:
    if record["status"] != "valid":
        info(page, "Adverse events can only be reported on valid records.")
        return False
    vals = choose_dialog(
        page, "Report adverse event",
        [Field("onset", "Onset date", "date", required=True, default=date.today(),
               min_date=record["date_administered"]),
         Field("severity", "Severity", "choice", choices=["Mild", "Moderate", "Severe"]),
         Field("outcome", "Outcome", "choice",
               choices=["Unknown", "Recovered", "Recovering", "Not recovered", "Hospitalized", "Fatal"]),
         Field("description", "What happened", "multiline", required=True)],
        ok_text="Report",
        intro=f"Following {record['vaccine']} dose {record['dose_number']} ({record['date_administered']}).")
    if vals is None:
        return False
    page.backend.vaccinations.report_adverse_event(record["record_id"], vals["onset"], vals["severity"],
                                                   vals["description"], vals["outcome"])
    page.status("Adverse event reported.")
    return True


# =====================================================================
# DASHBOARD
# =====================================================================
class DashboardPage(Page):
    def __init__(self, win):
        super().__init__(win)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 18, 14)
        self.stamp = QLabel("")
        self.stamp.setObjectName("muted")
        outer.addLayout(self.header("Dashboard", self.stamp, self.button("Refresh", self.refresh)))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setObjectName("page")
        body.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        scroll.setWidget(body)
        outer.addWidget(scroll)
        layout = QVBoxLayout(body)

        self.cards = {}
        grid = QGridLayout()
        specs = [("patients_total", "Registered patients"), ("vaccinations_30d", "Doses, last 30 days"),
                 ("vaccinations_today", "Doses today"), ("overdue", "Overdue doses"),
                 ("due_soon", "Due soon"), ("stock_alerts", "Stock alerts"),
                 ("expiring_batches", "Batches expiring soon"), ("adverse_30d", "Adverse events, 30 days")]
        for i, (key, label) in enumerate(specs):
            self.cards[key] = KpiCard(label)
            grid.addWidget(self.cards[key], i // 4, i % 4)
        layout.addLayout(grid)

        charts = QHBoxLayout()
        self.trend = BarChart("Vaccinations per month")
        self.coverage = BarChart("Series completed by vaccine (%)", horizontal=True, max_value=100, suffix="%")
        for chart in (self.trend, self.coverage):
            frame = QFrame()
            frame.setObjectName("card")
            QVBoxLayout(frame).addWidget(chart)
            charts.addWidget(frame)
        layout.addLayout(charts)

        lists = QHBoxLayout()
        left, right = QVBoxLayout(), QVBoxLayout()
        left.addWidget(QLabel("<b>Needs attention - most overdue</b>"))
        self.overdue = self.table()
        self.overdue.setMinimumHeight(190)
        left.addWidget(self.overdue)
        right.addWidget(QLabel("<b>Stock and expiry alerts</b>"))
        self.alerts = self.table()
        self.alerts.setMinimumHeight(190)
        right.addWidget(self.alerts)
        lists.addLayout(left)
        lists.addLayout(right)
        layout.addLayout(lists)

    def refresh(self) -> None:
        data = self.run(self.backend.reports.dashboard)
        if data is None:
            return
        t = self.theme
        for key, card in self.cards.items():
            value = data.get(key, 0)
            colour = None
            if key in ("overdue", "stock_alerts") and value:
                colour = t["danger"]
            elif key in ("due_soon", "expiring_batches") and value:
                colour = t["warn"]
            card.set_value(value, colour)
        self.trend.set_theme(t, "bar")
        self.trend.set_data([(m[5:] + "/" + m[2:4], n) for m, n in data["trend"]])
        self.coverage.set_theme(t, "bar2")
        self.coverage.set_data([(c["vaccine"], c["coverage_pct"]) for c in data["coverage"] if c["eligible"]])
        self.overdue.set_theme(t)
        self.overdue.set_data([("status", "Status"), ("patient_name", "Patient"), ("vaccine", "Vaccine"),
                               ("days_overdue", "Days late"), ("contact", "Contact")], data["top_overdue"])
        alerts = [{"type": "Stock", "item": f"{r['vaccine']} @ {r['facility']}",
                   "detail": f"{r['usable_quantity']} doses", "status": r["stock_status"]} for r in data["low_stock"]]
        alerts += [{"type": "Expiry", "item": f"{r['vaccine']} {r['batch_number']} @ {r['facility']}",
                    "detail": f"{r['expiry_date']} ({r['quantity']} left)", "status": r["batch_status"]}
                   for r in data["expiring"]]
        self.alerts.set_theme(t)
        self.alerts.set_data([("status", "Status"), ("type", "Type"), ("item", "Item"), ("detail", "Detail")], alerts)
        self.stamp.setText(f"Updated {datetime.now():%H:%M:%S}")


# =====================================================================
# PATIENTS
# =====================================================================
class PatientsPage(Page):
    COLS = [("patient_id", "ID"), ("name", "Name"), ("age", "Age"), ("gender_label", "Gender"),
            ("dob", "Date of birth"), ("contact", "Contact"), ("guardian", "Guardian"),
            ("district", "District"), ("national_id", "National ID"), ("state", "Status")]

    def __init__(self, win):
        super().__init__(win)
        self._districts_loaded = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        self.count = QLabel("")
        self.count.setObjectName("muted")
        layout.addLayout(self.header("Patients", self.count))

        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by name, phone, ID, national ID, guardian or district...")
        self.search.setClearButtonEnabled(True)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(300)
        self.timer.timeout.connect(lambda: self.run(self.refresh))
        self.search.textChanged.connect(lambda _t: self.timer.start())
        self.district = QComboBox()
        self.district.setMinimumWidth(170)
        self.district.currentIndexChanged.connect(lambda _i: self.run(self.refresh))
        self.archived = QCheckBox("Show archived")
        self.archived.toggled.connect(lambda _c: self.run(self.refresh))
        bar.addWidget(self.search, 1)
        bar.addWidget(self.district)
        bar.addWidget(self.archived)
        layout.addLayout(bar)

        actions = QHBoxLayout()
        self.btn_new = self.button("New patient", self.add_patient, primary=True)
        self.btn_edit = self.button("Edit", self.edit_patient)
        self.btn_archive = self.button("Archive", self.toggle_archive)
        self.btn_delete = self.button("Delete...", self.delete_patient, danger=True,
                                      tip="Permanent. Only for patients without vaccination records.")
        self.btn_cert = self.button("Certificate (PDF)", self.certificate)
        self.btn_import = self.button("Import CSV", self.import_csv)
        self.btn_template = self.button("CSV template", self.save_template)
        self.btn_export = self.button("Export CSV", lambda: self.export_table(self.table_view, "patients"))
        for b in (self.btn_new, self.btn_edit, self.btn_archive, self.btn_delete, self.btn_cert):
            actions.addWidget(b)
        actions.addStretch(1)
        for b in (self.btn_import, self.btn_template, self.btn_export):
            actions.addWidget(b)
        layout.addLayout(actions)

        split = QSplitter(Qt.Orientation.Vertical)
        self.table_view = self.table()
        self.table_view.itemSelectionChanged.connect(lambda: self.run(self.on_select))
        self.table_view.itemDoubleClicked.connect(lambda _i: self.run(self.edit_patient))
        split.addWidget(self.table_view)

        lower = QTabWidget()
        history_tab = QWidget()
        hl = QVBoxLayout(history_tab)
        hbar = QHBoxLayout()
        self.btn_record = self.button("Record dose", self.record_dose, primary=True)
        self.btn_void = self.button("Void record...", self.void_selected)
        self.btn_adverse = self.button("Report adverse event...", self.report_adverse)
        for b in (self.btn_record, self.btn_void, self.btn_adverse):
            hbar.addWidget(b)
        hbar.addStretch(1)
        hl.addLayout(hbar)
        self.history = self.table()
        hl.addWidget(self.history)
        lower.addTab(history_tab, "Vaccination history")
        self.details = QLabel("Select a patient to see details.")
        self.details.setWordWrap(True)
        self.details.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.details.setMargin(12)
        lower.addTab(self.details, "Details")
        split.addWidget(lower)
        split.setSizes([300, 260])
        layout.addWidget(split, 1)
        self.on_select()

    # -- data ------------------------------------------------------------
    def reload_districts(self) -> None:
        current = self.district.currentData()
        self.district.blockSignals(True)
        self.district.clear()
        self.district.addItem("All districts", None)
        for name in self.backend.patients.districts():
            self.district.addItem(name, name)
        index = self.district.findData(current)
        self.district.setCurrentIndex(index if index >= 0 else 0)
        self.district.blockSignals(False)
        self._districts_loaded = True

    def refresh(self) -> None:
        if not self._districts_loaded:
            self.reload_districts()
        patients = self.backend.patients.search(self.search.text(), self.district.currentData(),
                                                self.archived.isChecked())
        rows = []
        for p in patients:
            rows.append({
                "patient_id": p.patient_id, "name": p.full_name, "age": p.age_text,
                "gender_label": GENDER_LABELS[p.gender], "dob": p.date_of_birth,
                "contact": p.phone or p.guardian_phone or "", "guardian": p.get_guardian_name() or "",
                "district": p.district or "", "national_id": p.national_id or "",
                "state": "Archived" if p.is_archived else "Active", "status": "Archived" if p.is_archived else "",
                "_patient": p})
        selected = self.current_patient()
        self.table_view.set_theme(self.theme)
        self.table_view.set_data(self.COLS, rows)
        self.count.setText(f"{len(rows)} patient(s)" + ("  (first 500 shown - refine the search)" if len(rows) >= 500 else ""))
        if selected:
            self.table_view.select_where("patient_id", selected.patient_id)
        self.on_select()

    def current_patient(self) -> Patient | None:
        row = self.table_view.selected_row()
        return row["_patient"] if row else None

    def on_select(self) -> None:
        patient = self.current_patient()
        has = patient is not None
        auth = self.backend.auth
        self.btn_new.setEnabled(auth.can("patients.edit"))
        self.btn_edit.setEnabled(has and auth.can("patients.edit"))
        self.btn_archive.setEnabled(has and auth.can("patients.archive"))
        self.btn_archive.setText("Restore" if has and patient.is_archived else "Archive")
        self.btn_delete.setVisible(auth.can("patients.delete"))
        self.btn_delete.setEnabled(has)
        self.btn_cert.setEnabled(has and auth.can("certificate.issue"))
        self.btn_import.setVisible(auth.can("import.patients"))
        self.btn_template.setVisible(auth.can("import.patients"))
        self.btn_record.setEnabled(has and auth.can("vax.record") and not patient.is_archived)
        self.btn_void.setEnabled(has and auth.can("vax.void"))
        self.btn_adverse.setEnabled(has and auth.can("adverse.report"))
        if not has:
            self.history.set_data(HISTORY_COLUMNS, [])
            self.details.setText("Select a patient to see details.")
            return
        self.show_history()
        from html import escape
        p = patient
        lines = [f"<h3>{escape(p.full_name)}</h3>",
                 f"<b>Patient no.</b> {p.patient_id} &nbsp; <b>Age</b> {p.age_text} &nbsp; "
                 f"<b>Gender</b> {GENDER_LABELS[p.gender]} &nbsp; <b>Born</b> {p.date_of_birth}",
                 f"<b>Phone</b> {escape(p.phone or '-')} &nbsp; <b>E-mail</b> {escape(p.email or '-')} &nbsp; "
                 f"<b>National ID</b> {escape(p.national_id or '-')}",
                 f"<b>Guardian</b> {escape(p.get_guardian_name() or '-')} ({escape(p.guardian_phone or '-')})",
                 f"<b>District</b> {escape(p.district or '-')} &nbsp; <b>Address</b> {escape(p.address or '-')}",
                 f"<b>Notes</b> {escape(p.notes or '-')}"]
        self.details.setText("<br>".join(lines))

    def show_history(self) -> None:
        patient = self.current_patient()
        if patient is None:
            return
        try:
            rows = history_rows(self.backend.vaccinations.history(patient.patient_id))
        except ImmunoError as exc:
            warn(self, str(exc))
            return
        self.history.set_theme(self.theme)
        self.history.set_data(HISTORY_COLUMNS, rows)

    # -- actions -----------------------------------------------------------
    def patient_fields(self) -> list[Field]:
        guardian_hint = (f"required under {Patient.GUARDIAN_AGE} years" if Patient.GUARDIAN_AGE > 0 else "")
        return [Field("first_name", "First name", required=True),
                Field("last_name", "Last name", required=True),
                Field("date_of_birth", "Date of birth", "date_opt", required=True, max_date=date.today()),
                Field("gender", "Gender", "choice", required=True,
                      choices=[(label, key) for key, label in GENDER_LABELS.items()]),
                Field("phone", "Phone"),
                Field("guardian_name", "Guardian name", placeholder=guardian_hint),
                Field("guardian_phone", "Guardian phone"),
                Field("district", "District"), Field("address", "Address"),
                Field("national_id", "National ID", placeholder="optional, must be unique"),
                Field("email", "E-mail"), Field("notes", "Notes", "multiline")]

    @staticmethod
    def validator_for(holder: dict, extra: dict | None = None):
        def validate(vals: dict) -> str | None:
            try:
                holder["patient"] = Patient.build(**vals, **(extra or {}))
            except ValueError as exc:
                return str(exc)
            return None
        return validate

    def add_patient(self) -> None:
        holder: dict = {}
        vals = choose_dialog(self, "New patient", self.patient_fields(), None,
                             self.validator_for(holder), "Register")
        if vals is None:
            return
        patient = self.backend.patients.add(holder["patient"])
        self.status(f"Registered {patient.full_name} (no. {patient.patient_id}).")
        self.reload_districts()
        self.refresh()
        self.table_view.select_where("patient_id", patient.patient_id)

    def edit_patient(self) -> None:
        old = self.current_patient()
        if old is None or not self.can("patients.edit"):
            return
        holder: dict = {}
        extra = {"patient_id": old.patient_id, "facility_id": old.facility_id, "is_archived": old.is_archived}
        vals = choose_dialog(self, f"Edit patient #{old.patient_id}", self.patient_fields(), old.to_dict(),
                             self.validator_for(holder, extra), "Save changes")
        if vals is None:
            return
        self.backend.patients.update(holder["patient"])
        self.status("Patient updated.")
        self.reload_districts()
        self.refresh()

    def toggle_archive(self) -> None:
        patient = self.current_patient()
        if patient is None:
            return
        verb = "Restore" if patient.is_archived else "Archive"
        extra = ("" if patient.is_archived else
                 "\nArchived patients disappear from lists, due-lists and coverage, "
                 "but their records are kept and they can be restored.")
        if ask(self, f"{verb} {patient.full_name}?{extra}"):
            self.backend.patients.set_archived(patient.patient_id, not patient.is_archived)
            self.refresh()

    def delete_patient(self) -> None:
        patient = self.current_patient()
        if patient is None:
            return
        if ask(self, f"Permanently delete {patient.full_name}?\nThis cannot be undone. "
                     "Patients who have vaccination records cannot be deleted - archive them instead."):
            self.backend.patients.delete(patient.patient_id)
            self.status("Patient deleted.")
            self.reload_districts()
            self.refresh()

    def record_dose(self) -> None:
        patient = self.current_patient()
        if patient:
            self.win.open_record(patient.patient_id)

    def selected_record(self) -> dict | None:
        row = self.history.selected_row()
        if row is None:
            info(self, "Select a vaccination in the history first.")
        return row

    def void_selected(self) -> None:
        record = self.selected_record()
        if record and void_record_dialog(self, record):
            self.show_history()

    def report_adverse(self) -> None:
        record = self.selected_record()
        if record and adverse_dialog(self, record):
            self.show_history()

    def certificate(self) -> None:
        patient = self.current_patient()
        if patient is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save certificate",
                                              f"immunization_certificate_{patient.patient_id}.pdf", "PDF files (*.pdf)")
        if not path:
            return
        data = self.backend.vaccinations.issue_certificate(patient.patient_id)
        save_html_as_pdf(build_certificate_html(data), path)
        self.status(f"Certificate {data['code']} saved.")
        open_file(path)

    def import_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import patients", "", "CSV files (*.csv);;All files (*)")
        if not path:
            return
        result = self.backend.reports.import_patients_csv(path)
        box = QMessageBox(self)
        box.setWindowTitle("Import finished")
        box.setIcon(QMessageBox.Icon.Information if not result.errors else QMessageBox.Icon.Warning)
        box.setText(f"{result.imported} of {result.total} patient(s) imported."
                    + (f"\n{len(result.errors)} row(s) were skipped." if result.errors else ""))
        if result.errors:
            box.setDetailedText("\n".join(f"Line {n}: {msg}" for n, msg in result.errors[:200]))
        box.exec()
        self.reload_districts()
        self.refresh()

    def save_template(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save CSV template", "patients_template.csv", "CSV files (*.csv)")
        if path:
            self.backend.reports.write_patient_template(path)
            self.status(f"Template saved to {path}")


# =====================================================================
# VACCINATIONS (recording)
# =====================================================================
class VaccinationsPage(Page):
    SITES = ["", "Left arm", "Right arm", "Left thigh", "Right thigh", "Oral", "Other"]

    def __init__(self, win):
        super().__init__(win)
        self.vaccines: dict[int, bk.Vaccine] = {}
        self.workers: dict[int, bk.HealthWorker] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.addLayout(self.header("Record vaccination"))
        body = QHBoxLayout()
        layout.addLayout(body, 1)

        box = QGroupBox("New dose")
        form = QFormLayout(box)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Type a name, phone or ID, then pick the patient below")
        self.search.setClearButtonEnabled(True)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(300)
        self.timer.timeout.connect(lambda: self.run(self.load_patients))
        self.search.textChanged.connect(lambda _t: self.timer.start())
        self.patient = QComboBox()
        self.vaccine = QComboBox()
        self.worker = QComboBox()
        self.dose = QSpinBox()
        self.dose.setRange(1, 20)
        self.batch = QComboBox()
        self.when = QDateEdit()
        self.when.setCalendarPopup(True)
        self.when.setDisplayFormat("yyyy-MM-dd")
        self.when.setMaximumDate(to_qdate(date.today()))
        self.when.setDate(to_qdate(date.today()))
        self.site = QComboBox()
        self.site.addItems(self.SITES)
        self.notes = QLineEdit()
        self.override = QCheckBox("Override schedule rules (clinician only)")
        self.override_reason = QLineEdit()
        self.override_reason.setPlaceholderText("Reason for the override (required)")
        self.override_reason.setEnabled(False)
        self.override.toggled.connect(self.override_reason.setEnabled)
        self.hint = QLabel("Choose a patient and a vaccine.")
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        self.record_btn = self.button("Record vaccination", self.record, primary=True)
        form.addRow("Find patient", self.search)
        form.addRow("Patient", self.patient)
        form.addRow("Vaccine", self.vaccine)
        form.addRow("Dose number", self.dose)
        form.addRow("Given by", self.worker)
        form.addRow("Date given", self.when)
        form.addRow("Stock batch", self.batch)
        form.addRow("Site", self.site)
        form.addRow("Notes", self.notes)
        form.addRow(self.override)
        form.addRow(self.override_reason)
        form.addRow(self.hint)
        form.addRow(self.record_btn)
        box.setMaximumWidth(470)
        body.addWidget(box)

        right = QVBoxLayout()
        right.addWidget(QLabel("<b>Series progress</b>"))
        self.progress = self.table()
        self.progress.setMaximumHeight(170)
        right.addWidget(self.progress)
        hbar = QHBoxLayout()
        hbar.addWidget(QLabel("<b>Vaccination history</b>"))
        hbar.addStretch(1)
        self.btn_void = self.button("Void record...", self.void_selected)
        self.btn_adverse = self.button("Report adverse event...", self.report_adverse)
        hbar.addWidget(self.btn_void)
        hbar.addWidget(self.btn_adverse)
        right.addLayout(hbar)
        self.history = self.table()
        right.addWidget(self.history, 1)
        body.addLayout(right, 1)

        for combo in (self.patient, self.vaccine, self.worker):
            combo.currentIndexChanged.connect(lambda _i: self.run(self.context_changed))
        self.when.dateChanged.connect(lambda _d: self.run(self.context_changed))

    # -- loading -----------------------------------------------------------
    def refresh(self) -> None:
        vax = self.backend.vaccinations
        vaccines, workers = vax.vaccines(), vax.workers()
        facilities = {f.facility_id: f.name for f in vax.facilities(False)}
        self.vaccines = {v.vaccine_id: v for v in vaccines}
        self.workers = {w.worker_id: w for w in workers}
        keep_v, keep_w = self.vaccine.currentData(), self.worker.currentData()
        keep_w = keep_w or self.backend.prefs.get("last_worker")
        for combo in (self.vaccine, self.worker):
            combo.blockSignals(True)
            combo.clear()
        for v in vaccines:
            self.vaccine.addItem(v.name, v.vaccine_id)
        for w in workers:
            self.worker.addItem(f"{w.full_name} ({w.role}) - {facilities.get(w.facility_id, '')}", w.worker_id)
        for combo, keep in ((self.vaccine, keep_v), (self.worker, keep_w)):
            index = combo.findData(keep)
            combo.setCurrentIndex(index if index >= 0 else 0)
            combo.blockSignals(False)
        self.override.setVisible(self.can("vax.override"))
        self.override_reason.setVisible(self.can("vax.override"))
        self.record_btn.setEnabled(self.can("vax.record"))
        self.btn_void.setEnabled(self.can("vax.void"))
        self.btn_adverse.setEnabled(self.can("adverse.report"))
        if self.patient.count() == 0:
            self.load_patients()
        else:
            self.context_changed()

    def load_patients(self, select_id: int | None = None) -> None:
        term = self.search.text().strip()
        patients = []
        if select_id:
            found = self.backend.patients.get(select_id)
            patients = [found] if found else []
        elif len(term) >= 2 or term.isdigit():
            patients = self.backend.patients.search(term, None, False, 50)
        self.patient.blockSignals(True)
        self.patient.clear()
        for p in patients:
            self.patient.addItem(f"{p.full_name} - {p.age_text} - no. {p.patient_id}", p.patient_id)
        if not patients:
            self.patient.addItem("- search for a patient above -", None)
        self.patient.blockSignals(False)
        self.context_changed()

    def preselect(self, patient_id: int, vaccine_id: int | None = None) -> None:
        """Called from other pages (Patients, Due & Overdue) to prepare a dose."""
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.refresh()
        if vaccine_id:
            index = self.vaccine.findData(vaccine_id)
            if index >= 0:
                self.vaccine.setCurrentIndex(index)
        self.load_patients(select_id=patient_id)

    def context_changed(self) -> None:
        pid, vid, wid = self.patient.currentData(), self.vaccine.currentData(), self.worker.currentData()
        vaccine, worker = self.vaccines.get(vid), self.workers.get(wid)
        vax = self.backend.vaccinations
        # stock batches at the worker's facility
        self.batch.blockSignals(True)
        self.batch.clear()
        self.batch.addItem("Automatic (earliest expiry first)", None)
        batches = []
        if vaccine and worker:
            batches = vax.batches_for(worker.facility_id, vid, self.when.date().toPyDate())
            for b in batches:
                self.batch.addItem(f"{b['batch_number']}  (expires {b['expiry_date']}, {b['quantity']} left)",
                                   b["batch_id"])
        self.batch.blockSignals(False)
        # schedule hint
        notes = []
        if pid and vaccine:
            s = vax.dose_summary(pid, vaccine)
            self.dose.setRange(1, max(vaccine.max_doses, 1))
            self.dose.setValue(s["next_dose"])
            line = f"<b>{s['received']} of {s['required']}</b> doses recorded."
            if s["at_maximum"]:
                line += " All allowed doses have been given."
            elif s["series_complete"]:
                line += " Series complete - the next dose would be a booster."
            notes.append(line)
            if s["earliest_allowed"]:
                notes.append(f"Earliest allowed date: {s['earliest_allowed']}"
                             + (f" | recommended: {s['recommended']}" if s["recommended"] else ""))
            self.record_btn.setEnabled(self.can("vax.record") and not s["at_maximum"])
        else:
            self.record_btn.setEnabled(False)
        if vaccine and worker and not batches and self.backend.settings.get("allow_without_stock") != "true":
            notes.append(f"<span style='color:{self.theme['danger']}'>No usable stock of {vaccine.name} at this "
                         "worker's facility. Receive stock first (Stock page), or pick a worker at another facility.</span>")
        self.hint.setText("<br>".join(notes) or "Choose a patient and a vaccine.")
        self.show_history(pid)

    def show_history(self, pid: int | None) -> None:
        if not pid:
            self.history.set_data(HISTORY_COLUMNS, [])
            self.progress.set_data([], [])
            return
        vax = self.backend.vaccinations
        self.history.set_theme(self.theme)
        self.progress.set_theme(self.theme)
        self.history.set_data(HISTORY_COLUMNS, history_rows(vax.history(pid)))
        prog = [{**r, "doses_text": f"{r['doses_received']} / {r['doses_required']}"} for r in vax.progress(pid)]
        self.progress.set_data([("vaccine", "Vaccine"), ("doses_text", "Doses"), ("status", "Status"),
                                ("last_dose_date", "Last dose")], prog)

    # -- actions -----------------------------------------------------------
    def record(self) -> None:
        pid, vid, wid = self.patient.currentData(), self.vaccine.currentData(), self.worker.currentData()
        if not pid:
            warn(self, "Please find and choose a patient first.")
            return
        if not vid or not wid:
            warn(self, "Please choose the vaccine and the health worker.")
            return
        reason = self.override_reason.text().strip() if self.override.isChecked() else None
        if self.override.isChecked() and not reason:
            warn(self, "Please give a reason for overriding the schedule rules.")
            return
        self.backend.vaccinations.record(
            pid, vid, wid, self.dose.value(), self.when.date().toPyDate(), batch_id=self.batch.currentData(),
            site=self.site.currentText(), notes=self.notes.text(), override_reason=reason)
        self.backend.prefs.set("last_worker", wid)
        self.status(f"Recorded {self.vaccine.currentText()} dose {self.dose.value()}.")
        self.notes.clear()
        self.override.setChecked(False)
        self.override_reason.clear()
        self.context_changed()

    def _selected_record(self) -> dict | None:
        row = self.history.selected_row()
        if row is None:
            info(self, "Select a vaccination in the history first.")
        return row

    def void_selected(self) -> None:
        record = self._selected_record()
        if record and void_record_dialog(self, record):
            self.context_changed()

    def report_adverse(self) -> None:
        record = self._selected_record()
        if record and adverse_dialog(self, record):
            self.context_changed()


# =====================================================================
# DUE & OVERDUE WORKLIST
# =====================================================================
class DuePage(Page):
    COLS = [("status", "Status"), ("patient_name", "Patient"), ("age", "Age"), ("vaccine", "Vaccine"),
            ("dose_text", "Dose"), ("due_date", "Due date"), ("days_overdue", "Days overdue"),
            ("contact", "Contact"), ("guardian_name", "Guardian"), ("district", "District")]
    VIEWS = ["Overdue + due soon", "Overdue only", "Due soon only", "Upcoming", "Everything"]

    def __init__(self, win):
        super().__init__(win)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        self.summary = QLabel("")
        self.summary.setObjectName("muted")
        layout.addLayout(self.header("Due & overdue vaccinations", self.summary))
        note = QLabel("Who needs which routine dose? Use this list to call, visit or remind families. "
                      "Only vaccines marked as routine are listed (Administration > Vaccines).")
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        bar = QHBoxLayout()
        self.view = QComboBox()
        self.view.addItems(self.VIEWS)
        self.vaccine = QComboBox()
        self.district = QComboBox()
        for combo in (self.view, self.vaccine, self.district):
            combo.setMinimumWidth(160)
            combo.currentIndexChanged.connect(lambda _i: self.run(self.reload))
            bar.addWidget(combo)
        bar.addStretch(1)
        self.btn_record = self.button("Record this dose", self.record, primary=True)
        bar.addWidget(self.btn_record)
        bar.addWidget(self.button("Refresh", self.refresh))
        bar.addWidget(self.button("Export CSV", lambda: self.export_table(self.grid, "due_list")))
        layout.addLayout(bar)
        self.grid = self.table()
        self.grid.itemDoubleClicked.connect(lambda _i: self.run(self.record))
        layout.addWidget(self.grid, 1)

    def refresh(self) -> None:
        vax = self.backend.vaccinations
        keep_v, keep_d = self.vaccine.currentData(), self.district.currentData()
        for combo in (self.vaccine, self.district):
            combo.blockSignals(True)
            combo.clear()
        self.vaccine.addItem("All vaccines", None)
        for v in vax.vaccines():
            if v.is_routine:
                self.vaccine.addItem(v.name, v.vaccine_id)
        self.district.addItem("All districts", None)
        for d in self.backend.patients.districts():
            self.district.addItem(d, d)
        for combo, keep in ((self.vaccine, keep_v), (self.district, keep_d)):
            index = combo.findData(keep)
            combo.setCurrentIndex(index if index >= 0 else 0)
            combo.blockSignals(False)
        self.reload()

    def reload(self) -> None:
        rows = self.backend.reports.due_list(self.district.currentData(), self.vaccine.currentData(),
                                             include_upcoming=True)
        mode = self.view.currentIndex()
        keep = {0: ("Overdue", "Due soon"), 1: ("Overdue",), 2: ("Due soon",), 3: ("Upcoming",),
                4: ("Overdue", "Due soon", "Upcoming")}.get(mode, ("Overdue", "Due soon"))
        shown = [{**r, "dose_text": f"{r['next_dose']} / {r['doses_required']}"} for r in rows if r["status"] in keep]
        self.grid.set_theme(self.theme)
        self.grid.set_data(self.COLS, shown)
        overdue = sum(1 for r in rows if r["status"] == "Overdue")
        soon = sum(1 for r in rows if r["status"] == "Due soon")
        self.summary.setText(f"{overdue} overdue | {soon} due soon | {len(shown)} shown")
        self.btn_record.setEnabled(self.can("vax.record"))

    def record(self) -> None:
        row = self.grid.selected_row()
        if row is None:
            info(self, "Select a line first.")
            return
        self.win.open_record(row["patient_id"], row["vaccine_id"])


# =====================================================================
# STOCK
# =====================================================================
class StockPage(Page):
    LEVEL_COLS = [("facility", "Facility"), ("vaccine", "Vaccine"), ("usable_quantity", "Usable doses"),
                  ("expired_quantity", "Expired doses"), ("next_expiry", "Next expiry"), ("stock_status", "Status")]
    BATCH_COLS = [("facility", "Facility"), ("vaccine", "Vaccine"), ("batch_number", "Batch"),
                  ("expiry_date", "Expiry"), ("days_to_expiry", "Days left"), ("quantity", "Doses"),
                  ("batch_status", "Status"), ("received_on", "Received"), ("supplier", "Supplier")]
    LEDGER_COLS = [("created_at", "When"), ("facility", "Facility"), ("vaccine", "Vaccine"),
                   ("batch_number", "Batch"), ("change_qty", "Change"), ("reason", "Reason"),
                   ("note", "Note"), ("by_user", "By")]

    def __init__(self, win):
        super().__init__(win)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.addLayout(self.header("Vaccine stock"))
        bar = QHBoxLayout()
        self.btn_receive = self.button("Receive stock...", self.receive, primary=True)
        self.btn_adjust = self.button("Adjust selected batch...", self.adjust)
        self.btn_writeoff = self.button("Write off expired...", self.write_off, danger=True)
        for b in (self.btn_receive, self.btn_adjust, self.btn_writeoff):
            bar.addWidget(b)
        bar.addStretch(1)
        self.facility = QComboBox()
        self.facility.setMinimumWidth(190)
        self.facility.currentIndexChanged.connect(lambda _i: self.run(self.load_batches))
        self.show_empty = QCheckBox("Include empty batches")
        self.show_empty.toggled.connect(lambda _c: self.run(self.load_batches))
        bar.addWidget(self.facility)
        bar.addWidget(self.show_empty)
        bar.addWidget(self.button("Export CSV", self.export_current))
        layout.addLayout(bar)
        self.tabs = QTabWidget()
        self.levels, self.batches, self.ledger = self.table(), self.table(), self.table()
        self.tabs.addTab(self.levels, "Stock levels")
        self.tabs.addTab(self.batches, "Batches and expiry")
        self.tabs.addTab(self.ledger, "Movement ledger")
        self.batches.itemSelectionChanged.connect(lambda: self.run(self.load_ledger))
        layout.addWidget(self.tabs, 1)
        self.note = QLabel("")
        self.note.setObjectName("muted")
        layout.addWidget(self.note)

    def refresh(self) -> None:
        stock = self.backend.stock
        keep = self.facility.currentData()
        self.facility.blockSignals(True)
        self.facility.clear()
        self.facility.addItem("All facilities", None)
        for f in self.backend.vaccinations.facilities(False):
            self.facility.addItem(f.name, f.facility_id)
        index = self.facility.findData(keep)
        self.facility.setCurrentIndex(index if index >= 0 else 0)
        self.facility.blockSignals(False)
        manage = self.can("stock.manage")
        for b in (self.btn_receive, self.btn_adjust, self.btn_writeoff):
            b.setVisible(manage)
        self.levels.set_theme(self.theme)
        self.levels.set_data(self.LEVEL_COLS, stock.levels())
        self.load_batches()
        threshold = self.backend.setting_int("low_stock_threshold", 10)
        warn_days = self.backend.setting_int("expiry_warning_days", 30)
        self.note.setText(f"Stock is LOW below {threshold} usable doses; batches are flagged EXPIRING within "
                          f"{warn_days} days. Doses are taken from the batch that expires first. "
                          "Change these limits in Administration > Settings.")

    def load_batches(self) -> None:
        self.batches.set_theme(self.theme)
        self.batches.set_data(self.BATCH_COLS, self.backend.stock.batches(self.show_empty.isChecked(),
                                                                         self.facility.currentData()))
        self.load_ledger()

    def load_ledger(self) -> None:
        row = self.batches.selected_row()
        self.ledger.set_theme(self.theme)
        self.ledger.set_data(self.LEDGER_COLS, self.backend.stock.movements(row["batch_id"] if row else None))

    def export_current(self) -> None:
        table = (self.levels, self.batches, self.ledger)[self.tabs.currentIndex()]
        self.export_table(table, ("stock_levels", "stock_batches", "stock_ledger")[self.tabs.currentIndex()])

    def receive(self) -> None:
        vax = self.backend.vaccinations
        facilities = vax.facilities()
        user_facility = self.backend.auth.current_user.facility_id
        vals = choose_dialog(
            self, "Receive stock",
            [Field("facility_id", "Facility", "choice", choices=[(f.name, f.facility_id) for f in facilities],
                   default=user_facility),
             Field("vaccine_id", "Vaccine", "choice", choices=[(v.name, v.vaccine_id) for v in vax.vaccines()]),
             Field("batch_number", "Batch / lot number", required=True),
             Field("expiry", "Expiry date", "date", required=True, default=date.today() + timedelta(days=365),
                   min_date=date.today() + timedelta(days=1), max_date=date.today() + timedelta(days=3650)),
             Field("quantity", "Doses received", "int", minimum=1, maximum=1_000_000, default=100),
             Field("supplier", "Supplier"), Field("note", "Note")],
            ok_text="Receive",
            intro="Receiving an existing batch number adds to that batch.")
        if vals is None:
            return
        self.backend.stock.receive(vals["facility_id"], vals["vaccine_id"], vals["batch_number"], vals["expiry"],
                                   vals["quantity"], vals["supplier"], vals["note"])
        self.status(f"Received {vals['quantity']} doses.")
        self.refresh()

    def adjust(self) -> None:
        row = self.batches.selected_row()
        if row is None:
            info(self, "Select a batch in the 'Batches and expiry' tab first.")
            self.tabs.setCurrentIndex(1)
            return
        vals = choose_dialog(
            self, "Adjust batch",
            [Field("delta", "Change in doses", "int", minimum=-100000, maximum=100000, default=0,
                   placeholder="use a minus sign to remove doses"),
             Field("reason", "Reason", "choice", choices=[("Stock-take / correction", "adjustment"),
                                                          ("Lost, damaged or discarded", "discarded")]),
             Field("note", "Note", required=True)],
            validator=lambda v: "The change cannot be zero." if v["delta"] == 0 else None,
            ok_text="Apply",
            intro=f"{row['vaccine']} batch {row['batch_number']} at {row['facility']}: {row['quantity']} doses now.")
        if vals is None:
            return
        new_qty = self.backend.stock.adjust(row["batch_id"], vals["delta"], vals["reason"], vals["note"])
        self.status(f"Batch now holds {new_qty} doses.")
        self.refresh()

    def write_off(self) -> None:
        if not ask(self, "Write off ALL expired doses" +
                   (" at the selected facility" if self.facility.currentData() else "") +
                   "?\nThis sets every expired batch to zero and records the loss in the ledger."):
            return
        total = self.backend.stock.discard_expired(self.facility.currentData())
        info(self, f"{total} expired dose(s) written off.")
        self.refresh()


# =====================================================================
# REPORTS
# =====================================================================
class ReportsPage(Page):
    def __init__(self, win):
        super().__init__(win)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.addLayout(self.header("Reports"))
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)

        # 1. coverage
        cov = QWidget()
        cl = QVBoxLayout(cov)
        bar = QHBoxLayout()
        self.cov_district = QComboBox()
        self.cov_district.setMinimumWidth(190)
        self.cov_district.currentIndexChanged.connect(lambda _i: self.run(self.load_coverage))
        bar.addWidget(QLabel("District"))
        bar.addWidget(self.cov_district)
        bar.addStretch(1)
        bar.addWidget(self.button("Export CSV", lambda: self.export_table(self.cov_table, "coverage")))
        cl.addLayout(bar)
        note = QLabel("Coverage = patients who completed the series / patients eligible for it "
                      "(old enough, within the start-age limit, or already started). Archived patients are excluded.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        cl.addWidget(note)
        self.cov_chart = BarChart("Series completed (%)", horizontal=True, max_value=100, suffix="%")
        self.cov_chart.setMinimumHeight(230)
        cl.addWidget(self.cov_chart)
        self.cov_table = self.table()
        cl.addWidget(self.cov_table)
        self.tabs.addTab(cov, "Coverage")

        # 2. monthly activity
        mon = QWidget()
        ml = QVBoxLayout(mon)
        bar = QHBoxLayout()
        self.months = QComboBox()
        for label, n in (("Last 6 months", 6), ("Last 12 months", 12), ("Last 24 months", 24)):
            self.months.addItem(label, n)
        self.months.setCurrentIndex(1)
        self.months.currentIndexChanged.connect(lambda _i: self.run(self.load_monthly))
        bar.addWidget(self.months)
        bar.addStretch(1)
        bar.addWidget(self.button("Export CSV", lambda: self.export_table(self.mon_table, "monthly_doses")))
        ml.addLayout(bar)
        self.mon_chart = BarChart("Doses administered per month")
        ml.addWidget(self.mon_chart, 2)
        self.mon_table = self.table()
        ml.addWidget(self.mon_table, 1)
        self.tabs.addTab(mon, "Monthly activity")

        # 3. activity by facility / vaccine
        act = QWidget()
        al = QVBoxLayout(act)
        bar = QHBoxLayout()
        self.period = QComboBox()
        for label, n in (("Last 30 days", 30), ("Last 90 days", 90), ("Last 12 months", 365), ("Last 5 years", 1825)):
            self.period.addItem(label, n)
        self.period.setCurrentIndex(2)
        self.period.currentIndexChanged.connect(lambda _i: self.run(self.load_activity))
        bar.addWidget(self.period)
        bar.addStretch(1)
        al.addLayout(bar)
        grid = QHBoxLayout()
        left, right = QVBoxLayout(), QVBoxLayout()
        self.fac_chart = BarChart("Doses by facility", horizontal=True)
        self.vac_chart = BarChart("Doses by vaccine", horizontal=True)
        self.fac_table, self.vac_table = self.table(), self.table()
        left.addWidget(self.fac_chart, 2)
        left.addWidget(self.fac_table, 1)
        left.addWidget(self.button("Export CSV", lambda: self.export_table(self.fac_table, "doses_by_facility")))
        right.addWidget(self.vac_chart, 2)
        right.addWidget(self.vac_table, 1)
        right.addWidget(self.button("Export CSV", lambda: self.export_table(self.vac_table, "doses_by_vaccine")))
        grid.addLayout(left)
        grid.addLayout(right)
        al.addLayout(grid)
        self.tabs.addTab(act, "Activity")

        # 4. adverse events
        adv = QWidget()
        vl = QVBoxLayout(adv)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(self.button("Export CSV", lambda: self.export_table(self.adv_table, "adverse_events")))
        vl.addLayout(bar)
        self.adv_table = self.table()
        vl.addWidget(self.adv_table)
        self.tabs.addTab(adv, "Adverse events")

        # 5. tools
        tools = QWidget()
        tl = QVBoxLayout(tools)
        verify = QGroupBox("Verify an immunization certificate")
        vf = QHBoxLayout(verify)
        self.code = QLineEdit()
        self.code.setPlaceholderText("Verification code printed on the certificate, e.g. IC-ABCDE12345")
        vf.addWidget(self.code, 1)
        vf.addWidget(self.button("Verify", self.verify))
        tl.addWidget(verify)
        data = QGroupBox("Data export and backup")
        dl = QVBoxLayout(data)
        text = QLabel("Export every table to CSV files inside one ZIP (administrators only). "
                      "For a complete database backup use PostgreSQL's own tool, for example:\n"
                      "    pg_dump -U postgres -F c -f immunocore_backup.dump immunocore\n"
                      "and restore with pg_restore. Schedule it - patient records are irreplaceable.")
        text.setWordWrap(True)
        dl.addWidget(text)
        self.btn_export_all = self.button("Export all data (ZIP)...", self.export_all)
        dl.addWidget(self.btn_export_all)
        tl.addWidget(data)
        tl.addStretch(1)
        self.tabs.addTab(tools, "Tools")
        self.tabs.currentChanged.connect(lambda _i: self.run(self.refresh))

    def refresh(self) -> None:
        index = self.tabs.currentIndex()
        if index == 0:
            self.load_coverage_filters()
            self.load_coverage()
        elif index == 1:
            self.load_monthly()
        elif index == 2:
            self.load_activity()
        elif index == 3:
            self.load_adverse()
        self.btn_export_all.setVisible(self.can("admin.settings"))

    def load_coverage_filters(self) -> None:
        keep = self.cov_district.currentData()
        self.cov_district.blockSignals(True)
        self.cov_district.clear()
        self.cov_district.addItem("All districts", None)
        for d in self.backend.patients.districts():
            self.cov_district.addItem(d, d)
        index = self.cov_district.findData(keep)
        self.cov_district.setCurrentIndex(index if index >= 0 else 0)
        self.cov_district.blockSignals(False)

    def load_coverage(self) -> None:
        rows = self.backend.reports.coverage(self.cov_district.currentData())
        self.cov_chart.set_theme(self.theme, "bar2")
        self.cov_chart.set_data([(r["vaccine"], r["coverage_pct"]) for r in rows if r["eligible"]])
        self.cov_table.set_theme(self.theme)
        self.cov_table.set_data([("vaccine", "Vaccine"), ("eligible", "Eligible"), ("completed", "Completed"),
                                 ("in_progress", "In progress"), ("not_started", "Not started"),
                                 ("coverage_pct", "Coverage %")], rows)

    def load_monthly(self) -> None:
        data = self.backend.reports.monthly_trend(self.months.currentData())
        self.mon_chart.set_theme(self.theme, "bar")
        self.mon_chart.set_data([(m[2:4] + "-" + m[5:], n) if len(data) > 12 else (m[5:] + "/" + m[2:4], n)
                                 for m, n in data])
        self.mon_table.set_theme(self.theme)
        self.mon_table.set_data([("month", "Month"), ("doses", "Doses")],
                                [{"month": m, "doses": n} for m, n in reversed(data)])

    def load_activity(self) -> None:
        days = self.period.currentData()
        fac, vac = self.backend.reports.by_facility(days), self.backend.reports.by_vaccine(days)
        self.fac_chart.set_theme(self.theme, "bar")
        self.vac_chart.set_theme(self.theme, "bar2")
        self.fac_chart.set_data([(r["facility"], r["doses"]) for r in fac])
        self.vac_chart.set_data([(r["vaccine"], r["doses"]) for r in vac])
        for table, cols, rows in ((self.fac_table, [("facility", "Facility"), ("doses", "Doses")], fac),
                                  (self.vac_table, [("vaccine", "Vaccine"), ("doses", "Doses")], vac)):
            table.set_theme(self.theme)
            table.set_data(cols, rows)

    def load_adverse(self) -> None:
        self.adv_table.set_theme(self.theme)
        self.adv_table.set_data(
            [("reported_at", "Reported"), ("patient_name", "Patient"), ("vaccine", "Vaccine"),
             ("dose_number", "Dose"), ("date_administered", "Given"), ("onset_date", "Onset"),
             ("severity", "Severity"), ("outcome", "Outcome"), ("description", "Description")],
            self.backend.vaccinations.adverse_events())

    def verify(self) -> None:
        code = self.code.text().strip()
        if not code:
            return
        found = self.backend.vaccinations.verify_certificate(code)
        if found:
            info(self, f"VALID certificate {found['code']}\n\nPatient: {found['patient_name']}\n"
                       f"Date of birth: {found['date_of_birth']}\nIssued: {found['issued_at']:%Y-%m-%d %H:%M}")
        else:
            warn(self, "No certificate with this code was issued by this system.")

    def export_all(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export all data", f"immunocore_export_{date.today()}.zip",
                                              "ZIP files (*.zip)")
        if not path:
            return
        counts = self.backend.reports.export_all(path)
        info(self, "Exported:\n" + "\n".join(f"  {name}: {n} row(s)" for name, n in counts.items()))


# =====================================================================
# ADMINISTRATION
# =====================================================================
class CrudTab(Page):
    """Generic table + Add / Edit for small catalogue tables."""

    def __init__(self, win, noun: str, columns: list, loader, fields_fn, save_fn, id_key: str):
        super().__init__(win)
        self.noun, self.columns, self.loader = noun, columns, loader
        self.fields_fn, self.save_fn, self.id_key = fields_fn, save_fn, id_key
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        bar = QHBoxLayout()
        bar.addWidget(self.button(f"Add {noun}...", self.add, primary=True))
        bar.addWidget(self.button("Edit selected...", self.edit))
        bar.addStretch(1)
        bar.addWidget(self.button("Export CSV", lambda: self.export_table(self.grid, noun.replace(" ", "_") + "s")))
        layout.addLayout(bar)
        self.grid = self.table()
        self.grid.itemDoubleClicked.connect(lambda _i: self.run(self.edit))
        layout.addWidget(self.grid)

    def refresh(self) -> None:
        self.grid.set_theme(self.theme)
        self.grid.set_data(self.columns, self.loader())

    def add(self) -> None:
        vals = choose_dialog(self, f"Add {self.noun}", self.fields_fn(), None, ok_text="Add")
        if vals is not None:
            self.save_fn(vals, None)
            self.status(f"{self.noun.capitalize()} added.")
            self.refresh()

    def edit(self) -> None:
        row = self.grid.selected_row()
        if row is None:
            info(self, f"Select a {self.noun} first.")
            return
        vals = choose_dialog(self, f"Edit {self.noun}", self.fields_fn(), row, ok_text="Save changes")
        if vals is not None:
            self.save_fn(vals, row[self.id_key])
            self.status(f"{self.noun.capitalize()} updated.")
            self.refresh()


class UsersTab(Page):
    COLS = [("username", "Username"), ("full_name", "Full name"), ("role", "Role"), ("facility", "Facility"),
            ("state", "State"), ("last_login", "Last sign-in")]

    def __init__(self, win):
        super().__init__(win)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        roles = "   |   ".join(f"<b>{r}</b>: {d}" for r, d in ROLE_DESCRIPTIONS.items())
        note = QLabel(roles)
        note.setWordWrap(True)
        note.setObjectName("muted")
        layout.addWidget(note)
        bar = QHBoxLayout()
        bar.addWidget(self.button("Add user...", self.add, primary=True))
        bar.addWidget(self.button("Edit selected...", self.edit))
        bar.addWidget(self.button("Reset password...", self.reset))
        bar.addWidget(self.button("Unlock", self.unlock))
        bar.addStretch(1)
        layout.addLayout(bar)
        self.grid = self.table()
        self.grid.itemDoubleClicked.connect(lambda _i: self.run(self.edit))
        layout.addWidget(self.grid)

    def facility_choices(self) -> list:
        return [("(no facility)", None)] + [(f.name, f.facility_id) for f in self.backend.vaccinations.facilities()]

    def refresh(self) -> None:
        rows = self.backend.admin.list_users()
        for r in rows:
            r["state"] = "Locked" if r["is_locked"] else ("Active" if r["is_active"] else "Inactive")
        self.grid.set_theme(self.theme)
        self.grid.set_data(self.COLS, rows)

    def add(self) -> None:
        vals = choose_dialog(
            self, "Add user",
            [Field("username", "Username", required=True, placeholder="letters, numbers . _ -"),
             Field("full_name", "Full name", required=True),
             Field("role", "Role", "choice", choices=list(ROLES), default="Vaccinator"),
             Field("facility_id", "Facility", "choice", choices=self.facility_choices())]
            + password_fields(), validator=password_validator, ok_text="Create user",
            intro="The person must choose a new password the first time they sign in.")
        if vals is None:
            return
        self.backend.admin.create_user(vals["username"], vals["full_name"], vals["role"], vals["new"],
                                       vals["facility_id"])
        self.status("User created.")
        self.refresh()

    def _row(self) -> dict | None:
        row = self.grid.selected_row()
        if row is None:
            info(self, "Select a user first.")
        return row

    def edit(self) -> None:
        row = self._row()
        if row is None:
            return
        vals = choose_dialog(
            self, f"Edit {row['username']}",
            [Field("full_name", "Full name", required=True),
             Field("role", "Role", "choice", choices=list(ROLES)),
             Field("facility_id", "Facility", "choice", choices=self.facility_choices()),
             Field("is_active", "Account", "bool", placeholder="Active (can sign in)")], row)
        if vals is None:
            return
        self.backend.admin.update_user(row["user_id"], vals["full_name"], vals["role"], vals["facility_id"],
                                       vals["is_active"])
        self.status("User updated.")
        self.refresh()

    def reset(self) -> None:
        row = self._row()
        if row is None:
            return
        vals = choose_dialog(self, f"Reset password - {row['username']}", password_fields(),
                             validator=password_validator, ok_text="Reset",
                             intro="The user must choose a new password at the next sign-in.")
        if vals is not None:
            self.backend.admin.reset_password(row["user_id"], vals["new"])
            self.status("Password reset.")
            self.refresh()

    def unlock(self) -> None:
        row = self._row()
        if row is not None:
            self.backend.admin.unlock_user(row["user_id"])
            self.status("Account unlocked.")
            self.refresh()


SETTING_LABELS = {
    "org_name": "Organisation name (certificates)",
    "guardian_required_under_age": "Guardian required under age (0 = never)",
    "enforce_schedule": "Enforce dose order and minimum interval",
    "allow_without_stock": "Allow doses without stock batch",
    "low_stock_threshold": "Low-stock threshold (doses)",
    "expiry_warning_days": "Expiry warning (days)",
    "due_soon_days": "'Due soon' window (days)",
    "idle_timeout_minutes": "Auto-lock after idle minutes (0 = never)",
}


class SettingsTab(Page):
    def __init__(self, win):
        super().__init__(win)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        note = QLabel("These rules are applied by the database itself. Clinical safety rules are ON by default; "
                      "relax them only when your programme's policy allows it.")
        note.setWordWrap(True)
        note.setObjectName("muted")
        layout.addWidget(note)
        bar = QHBoxLayout()
        bar.addWidget(self.button("Change selected...", self.change, primary=True))
        bar.addStretch(1)
        layout.addLayout(bar)
        self.grid = self.table()
        self.grid.itemDoubleClicked.connect(lambda _i: self.run(self.change))
        layout.addWidget(self.grid)

    def refresh(self) -> None:
        rows = []
        for r in self.backend.admin.settings():
            kind = SETTING_SPECS.get(r["key"], ("text",))[0]
            shown = ("Yes" if r["value"] == "true" else "No") if kind == "bool" else r["value"]
            rows.append({**r, "label": SETTING_LABELS.get(r["key"], r["key"]), "shown": shown})
        self.grid.set_theme(self.theme)
        self.grid.set_data([("label", "Setting"), ("shown", "Value"), ("description", "What it does")], rows)

    def change(self) -> None:
        row = self.grid.selected_row()
        if row is None:
            info(self, "Select a setting first.")
            return
        kind, low, high = SETTING_SPECS[row["key"]]
        if kind == "int":
            field = Field("value", SETTING_LABELS[row["key"]], "int", minimum=low, maximum=high)
            current = int(row["value"])
        elif kind == "bool":
            field = Field("value", SETTING_LABELS[row["key"]], "bool", placeholder="Enabled")
            current = row["value"] == "true"
        else:
            field = Field("value", SETTING_LABELS[row["key"]], "text", required=True)
            current = row["value"]
        vals = choose_dialog(self, "Change setting", [field], {"value": current}, intro=row["description"] or "")
        if vals is None:
            return
        self.backend.admin.set_setting(row["key"], vals["value"])
        self.backend.refresh_runtime_settings()
        self.win.apply_settings()
        self.status("Setting saved.")
        self.refresh()


class AuditTab(Page):
    COLS = [("created_at", "When"), ("username", "User"), ("table_name", "Area"), ("action", "Action"),
            ("row_id", "Row"), ("detail", "Details")]

    def __init__(self, win):
        super().__init__(win)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        bar = QHBoxLayout()
        self.area = QComboBox()
        self.area.setMinimumWidth(170)
        self.area.currentIndexChanged.connect(lambda _i: self.run(self.load))
        self.text = QLineEdit()
        self.text.setPlaceholderText("Filter by user, action or content...")
        self.text.returnPressed.connect(lambda: self.run(self.load))
        bar.addWidget(self.area)
        bar.addWidget(self.text, 1)
        bar.addWidget(self.button("Search", self.load))
        bar.addWidget(self.button("Export CSV", lambda: self.export_table(self.grid, "audit_log")))
        layout.addLayout(bar)
        self.grid = self.table()
        layout.addWidget(self.grid)
        note = QLabel("Every change to patients, vaccinations, catalogue and settings is recorded by the database, "
                      "together with sign-ins and exports. Showing the latest 500 entries.")
        note.setObjectName("muted")
        layout.addWidget(note)

    def refresh(self) -> None:
        keep = self.area.currentData()
        self.area.blockSignals(True)
        self.area.clear()
        self.area.addItem("All areas", None)
        for name in self.backend.admin.audit_tables():
            self.area.addItem(name, name)
        index = self.area.findData(keep)
        self.area.setCurrentIndex(index if index >= 0 else 0)
        self.area.blockSignals(False)
        self.load()

    def load(self) -> None:
        rows = self.backend.admin.audit_log(500, self.area.currentData(), self.text.text())
        for r in rows:
            r["detail"] = r["new_data"] or r["old_data"]
        self.grid.set_theme(self.theme)
        self.grid.set_data(self.COLS, rows)


class AdminPage(Page):
    def __init__(self, win):
        super().__init__(win)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.addLayout(self.header("Administration"))
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        admin, vax = self.backend.admin, self.backend.vaccinations
        self.sub: list[Page] = []

        def add(page: Page, title: str) -> None:
            self.sub.append(page)
            self.tabs.addTab(page, title)

        if self.can("admin.catalog"):
            add(CrudTab(win, "facility", [("name", "Name"), ("district", "District"), ("address", "Address"),
                                          ("phone", "Phone"), ("is_active", "Active")],
                        admin.list_facilities,
                        lambda: [Field("name", "Name", required=True), Field("district", "District", required=True),
                                 Field("address", "Address"), Field("phone", "Phone"),
                                 Field("is_active", "Status", "bool", placeholder="Active", default=True)],
                        lambda v, i: admin.save_facility(v, i), "facility_id"), "Facilities")
            add(CrudTab(win, "vaccine", [("name", "Name"), ("disease", "Protects against"),
                                         ("doses_required", "Doses"), ("max_doses", "Max doses"),
                                         ("min_interval_days", "Min interval (d)"),
                                         ("recommended_interval_days", "Recommended interval (d)"),
                                         ("first_dose_age_days", "First dose at age (d)"),
                                         ("max_start_age_days", "Start by age (d)"),
                                         ("is_routine", "Routine"), ("is_active", "Active")],
                        admin.list_vaccines, self.vaccine_fields,
                        lambda v, i: admin.save_vaccine(v, i), "vaccine_id"), "Vaccines")
            add(CrudTab(win, "health worker", [("full_name", "Name"), ("role", "Role"), ("facility", "Facility"),
                                               ("phone", "Phone"), ("license_number", "Licence no."),
                                               ("is_active", "Active")],
                        admin.list_workers, self.worker_fields,
                        lambda v, i: admin.save_worker(v, i), "worker_id"), "Health workers")
        if self.can("admin.users"):
            add(UsersTab(win), "Users")
        if self.can("admin.settings"):
            add(SettingsTab(win), "Settings")
        if self.can("audit.view"):
            add(AuditTab(win), "Audit log")
        self.tabs.currentChanged.connect(lambda _i: self.run(self.refresh))

    def vaccine_fields(self) -> list[Field]:
        return [Field("name", "Name", required=True), Field("disease", "Protects against"),
                Field("manufacturer", "Manufacturer"), Field("route", "Route", placeholder="e.g. Intramuscular"),
                Field("doses_required", "Doses in the series", "int", minimum=1, maximum=20, default=1),
                Field("max_doses", "Maximum doses (boosters)", "int", minimum=1, maximum=50, default=1),
                Field("min_interval_days", "Minimum days between doses", "int", maximum=3650, default=28),
                Field("recommended_interval_days", "Recommended days between doses", "int", maximum=3650, default=28),
                Field("first_dose_age_days", "Recommended age at dose 1 (days)", "int", maximum=36500, default=0),
                Field("max_start_age_days", "Latest age to start (days)", "int_opt", maximum=36500,
                      placeholder="leave 'not set' for no limit"),
                Field("is_routine", "Routine schedule", "bool", placeholder="List in Due & Overdue"),
                Field("is_active", "Status", "bool", placeholder="Active", default=True),
                Field("notes", "Notes")]

    def worker_fields(self) -> list[Field]:
        facilities = [(f.name, f.facility_id) for f in self.backend.vaccinations.facilities()]
        return [Field("full_name", "Full name", required=True),
                Field("role", "Role", required=True, placeholder="Nurse, Doctor, Vaccinator, Midwife..."),
                Field("facility_id", "Facility", "choice", choices=facilities, required=True),
                Field("phone", "Phone"), Field("license_number", "Licence number"),
                Field("is_active", "Status", "bool", placeholder="Active", default=True)]

    def refresh(self) -> None:
        index = self.tabs.currentIndex()
        if 0 <= index < len(self.sub):
            self.sub[index].refresh()


# =====================================================================
# SIGN-IN FLOW
# =====================================================================
def first_run_setup(backend: ImmunoCoreBackend) -> bool:
    """No users exist yet: create the first administrator. No default passwords are ever shipped."""
    while True:
        vals = choose_dialog(
            None, f"Welcome to {APP_NAME} - create the administrator",
            [Field("username", "Username", required=True, default="admin"),
             Field("full_name", "Full name", required=True)] + password_fields(),
            validator=password_validator, ok_text="Create account",
            intro="This is the first start. Create the administrator account that will manage "
                  "users, facilities, vaccines and settings.")
        if vals is None:
            return False
        try:
            backend.auth.create_first_admin(vals["username"], vals["full_name"], vals["new"])
            backend.prefs.set("last_username", vals["username"])
            return True
        except (ImmunoError, ValueError) as exc:
            warn(None, str(exc))


def force_password_change(backend: ImmunoCoreBackend) -> bool:
    while True:
        vals = choose_dialog(None, "Choose a new password", password_fields(with_old=True),
                             validator=password_validator, ok_text="Change password",
                             intro="Your password was set by an administrator. Please choose your own.")
        if vals is None:
            return False
        try:
            backend.auth.change_password(vals["old"], vals["new"])
            return True
        except (ImmunoError, ValueError) as exc:
            warn(None, str(exc))


def login_flow(backend: ImmunoCoreBackend, prefs, message: str = ""):
    """Returns the signed-in UserAccount, or None if the user cancelled."""
    if backend.auth.needs_first_admin() and not first_run_setup(backend):
        return None
    while True:
        dialog = LoginDialog(backend, prefs.get("last_username", ""))
        if message:
            dialog.error.setText(message)
            message = ""
        if not dialog.exec():
            return None
        user = dialog.user
        if user.must_change_password and not force_password_change(backend):
            backend.auth.logout()
            continue
        prefs.set("last_username", user.username)
        return user


# =====================================================================
# MAIN WINDOW
# =====================================================================
class MainWindow(QMainWindow):
    NAV = [("Dashboard", DashboardPage, ("reports.view",)),
           ("Patients", PatientsPage, ("patients.view",)),
           ("Vaccinations", VaccinationsPage, ("vax.view",)),
           ("Due & Overdue", DuePage, ("vax.view",)),
           ("Stock", StockPage, ("stock.view",)),
           ("Reports", ReportsPage, ("reports.view",)),
           ("Administration", AdminPage, ("admin.catalog", "admin.users", "admin.settings", "audit.view"))]

    def __init__(self, backend: ImmunoCoreBackend, app: QApplication, theme_name: str):
        super().__init__()
        self.backend, self.app = backend, app
        self.theme_name = theme_name
        self.theme = THEMES[theme_name]
        self.pages: list[Page] = []
        self.idle_minutes = 0
        self.last_activity = time.monotonic()
        self._locking = False
        self.setWindowTitle(APP_TITLE)
        self.resize(1320, 800)

        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(220)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 12)
        brand = QLabel(APP_NAME)
        brand.setObjectName("brand")
        sub = QLabel("Immunization Management")
        sub.setObjectName("brandSub")
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.user_label = QLabel("")
        self.user_label.setObjectName("userBox")
        lock_btn = QPushButton("Lock screen")
        lock_btn.setObjectName("sideButton")
        lock_btn.clicked.connect(lambda _=False: self.lock())
        theme_btn = QPushButton("Light / dark")
        theme_btn.setObjectName("sideButton")
        theme_btn.clicked.connect(lambda _=False: self.toggle_theme())
        sl.addWidget(brand)
        sl.addWidget(sub)
        sl.addWidget(self.nav, 1)
        sl.addWidget(self.user_label)
        for b in (lock_btn, theme_btn):
            row = QHBoxLayout()
            row.setContentsMargins(12, 0, 12, 4)
            row.addWidget(b)
            sl.addLayout(row)
        self.stack = QStackedWidget()
        root.addWidget(side)
        root.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.nav.currentRowChanged.connect(self.on_nav)

        cfg = backend.config
        self.db_label = QLabel(f"{cfg.user}@{cfg.host}:{cfg.port}/{cfg.dbname}  |  schema v{backend.schema_version}")
        self.statusBar().addPermanentWidget(self.db_label)
        self.statusBar().showMessage(backend.status, 8000)
        self.build_menus()

        self.idle_timer = QTimer(self)
        self.idle_timer.setInterval(15000)
        self.idle_timer.timeout.connect(self.check_idle)
        app.installEventFilter(self)
        self.apply_user()

    # -- menus ---------------------------------------------------------------
    def action(self, menu, text: str, slot, shortcut: str | None = None) -> QAction:
        act = QAction(text, self)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        act.triggered.connect(lambda _checked=False: guarded(self, slot))
        menu.addAction(act)
        return act

    def build_menus(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("&File")
        self.action(file_menu, "New patient", self.new_patient, "Ctrl+N")
        self.action(file_menu, "Find patient", self.find_patient, "Ctrl+F")
        file_menu.addSeparator()
        self.action(file_menu, "Change my password...", self.change_password)
        self.action(file_menu, "Lock screen / switch user", self.lock, "Ctrl+L")
        file_menu.addSeparator()
        self.action(file_menu, "Quit", self.close, "Ctrl+Q")
        view_menu = bar.addMenu("&View")
        self.action(view_menu, "Refresh page", self.refresh_current, "F5")
        self.action(view_menu, "Switch light / dark theme", self.toggle_theme, "Ctrl+Shift+D")
        help_menu = bar.addMenu("&Help")
        self.action(help_menu, "Keyboard shortcuts", self.show_shortcuts)
        self.action(help_menu, "About ImmunoCore", self.show_about)

    def show_shortcuts(self) -> None:
        info(self, "Ctrl+N   New patient\nCtrl+F   Find patient\nF5   Refresh the current page\n"
                   "Ctrl+L   Lock screen / switch user\nCtrl+Shift+D   Light / dark theme\nCtrl+Q   Quit",
             "Keyboard shortcuts")

    def show_about(self) -> None:
        QMessageBox.about(self, f"About {APP_NAME}",
                          f"<h3>{APP_TITLE}</h3><p>Version {APP_VERSION}</p>"
                          "<p>Patient registry, vaccination records, stock and expiry tracking, due and overdue "
                          "worklists, coverage reports, certificates, user roles and a full audit trail.</p>"
                          "<p>Data is stored in your PostgreSQL database.</p>")

    # -- users / pages -------------------------------------------------------
    def apply_user(self) -> None:
        auth = self.backend.auth
        user = auth.current_user
        while self.stack.count():
            widget = self.stack.widget(0)
            self.stack.removeWidget(widget)
            widget.deleteLater()
        self.pages = []
        self.nav.blockSignals(True)
        self.nav.clear()
        for label, cls, permissions in self.NAV:
            if any(auth.can(p) for p in permissions):
                page = cls(self)
                self.pages.append(page)
                self.stack.addWidget(page)
                self.nav.addItem(QListWidgetItem(label))
        self.nav.blockSignals(False)
        self.user_label.setText(f"{user.full_name}\n{user.role}" if user else "")
        self.apply_settings()
        self.nav.setCurrentRow(0)                  # emits currentRowChanged -> on_nav -> refresh

    def apply_settings(self) -> None:
        self.idle_minutes = self.backend.setting_int("idle_timeout_minutes", 15)
        if self.idle_minutes > 0:
            self.idle_timer.start()
        else:
            self.idle_timer.stop()

    def on_nav(self, row: int) -> None:
        if 0 <= row < len(self.pages):
            self.stack.setCurrentIndex(row)
            guarded(self, self.pages[row].refresh)

    def refresh_current(self) -> None:
        row = self.nav.currentRow()
        if 0 <= row < len(self.pages):
            self.pages[row].refresh()

    def page_of(self, cls) -> Page | None:
        return next((p for p in self.pages if isinstance(p, cls)), None)

    def navigate(self, cls) -> Page | None:
        page = self.page_of(cls)
        if page is not None:
            self.nav.setCurrentRow(self.pages.index(page))
        return page

    def open_record(self, patient_id: int, vaccine_id: int | None = None) -> None:
        """Jump to the Vaccinations page with a patient (and vaccine) ready to go."""
        page = self.navigate(VaccinationsPage)
        if page is None:
            info(self, "Your role is not allowed to record vaccinations.")
            return
        guarded(self, page.preselect, patient_id, vaccine_id)

    def new_patient(self) -> None:
        page = self.navigate(PatientsPage)
        if page is not None and self.backend.auth.can("patients.edit"):
            page.add_patient()

    def find_patient(self) -> None:
        page = self.navigate(PatientsPage)
        if page is not None:
            page.search.setFocus()
            page.search.selectAll()

    # -- password / theme ----------------------------------------------------
    def change_password(self) -> None:
        vals = choose_dialog(self, "Change my password", password_fields(with_old=True),
                             validator=password_validator, ok_text="Change password")
        if vals is not None:
            self.backend.auth.change_password(vals["old"], vals["new"])
            info(self, "Your password was changed.")

    def toggle_theme(self) -> None:
        self.theme_name = "dark" if self.theme_name == "light" else "light"
        self.theme = THEMES[self.theme_name]
        self.backend.prefs.set("theme", self.theme_name)
        self.app.setStyleSheet(build_stylesheet(self.theme))
        self.refresh_current()

    # -- locking ---------------------------------------------------------------
    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress, QEvent.Type.Wheel):
            self.last_activity = time.monotonic()
        return False

    def check_idle(self) -> None:
        if (self.idle_minutes > 0 and self.isVisible()
                and time.monotonic() - self.last_activity > self.idle_minutes * 60):
            self.lock("Locked after a period of inactivity.")

    def lock(self, message: str = "") -> None:
        """Sign out, hide the data, and ask for a login again (possibly a different user)."""
        if self._locking:
            return
        self._locking = True
        try:
            self.idle_timer.stop()
            for _ in range(10):                                  # close any open dialog first
                modal = QApplication.activeModalWidget()
                if modal is None:
                    break
                modal.close()
            self.backend.auth.logout()
            self.hide()
            user = login_flow(self.backend, self.backend.prefs, message)
            if user is None:
                QApplication.quit()
                return
            self.last_activity = time.monotonic()
            self.apply_user()
            self.show()
            self.raise_()
            self.activateWindow()
        finally:
            self._locking = False

    def closeEvent(self, event) -> None:
        self.backend.close()
        event.accept()
        QApplication.quit()


# =====================================================================
# ENTRY POINT
# =====================================================================
def install_excepthook() -> None:
    """PyQt6 aborts the program on unhandled exceptions; show a message and keep going instead."""
    def hook(exc_type, exc, tb):
        bk.log.error("Unhandled exception", exc_info=(exc_type, exc, tb))
        try:
            QMessageBox.critical(None, APP_NAME, f"An unexpected error occurred:\n{exc}\n\n"
                                                 "Details were written to the log file.")
        except Exception:
            pass
    sys.excepthook = hook


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    install_excepthook()
    backend = ImmunoCoreBackend()
    theme_name = backend.prefs.get("theme", "light")
    if theme_name not in THEMES:
        theme_name = "light"
    app.setStyleSheet(build_stylesheet(THEMES[theme_name]))

    while True:                                   # connect; ask for details if PostgreSQL says no
        try:
            QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))
            try:
                backend.start()                   # creates the database + tables when needed
            finally:
                QApplication.restoreOverrideCursor()
            break
        except DatabaseError as exc:
            dialog = ConnectionDialog(backend.config, str(exc))
            if not dialog.exec():
                return 1
            backend.configure(dialog.config())

    user = guarded(None, login_flow, backend, backend.prefs)
    if user is None:
        backend.close()
        return 0
    window = MainWindow(backend, app, theme_name)
    window.show()
    code = app.exec()
    backend.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
