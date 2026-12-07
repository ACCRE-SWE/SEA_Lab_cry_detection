"""Qt GUI: submit files for processing and watch job status.

Run: uv run python -m transcription.ui   (needs TRANSCRIBE_DB pointing at the shared DB)
"""

import getpass
import os
from pathlib import Path

from PySide6.QtCore import QUrl, Qt, QTimer
from PySide6.QtGui import QDesktopServices, QColor, QFont, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import config, db, slurm

REFRESH_MS = 3000

# Columns for the jobs table — participant_id and project derived from input_path
COLUMNS = (
    "id",
    "participant_id",
    "project",
    "status",
    "slurm_job_id",
    "submitted_at",
    "finished_at",
    "error",
)

# Status badge styling — (text colour, background colour)
STATUS_STYLE = {
    "pending":    ("#6b5b00", "#fef3c7"),
    "processing": ("#7c4a03", "#ffedd5"),
    "finished":  ("#065f46", "#d1fae5"),
    "failed":    ("#991b1b", "#fee2e2"),
}

# ── Stylesheet ──────────────────────────────────────────────────────
STYLESHEET = """
QMainWindow {
    background-color: #f8fafc;
}
QTabWidget::pane {
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    background: #ffffff;
    padding: 8px;
}
QTabBar::tab {
    font-size: 13px;
    font-weight: 600;
    padding: 10px 24px;
    margin-right: 4px;
    border: none;
    border-bottom: 3px solid transparent;
    background: transparent;
    color: #64748b;
}
QTabBar::tab:selected {
    color: #0f172a;
    border-bottom: 3px solid #3b82f6;
}
QTabBar::tab:hover:!selected {
    color: #334155;
    border-bottom: 3px solid #cbd5e1;
}
QTableWidget {
    background: #ffffff;
    alternate-background-color: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    gridline-color: #f1f5f9;
    font-size: 12px;
    color: #1e293b;
    selection-background-color: #dbeafe;
    selection-color: #1e293b;
}
QTableWidget::item {
    padding: 6px 10px;
    color: #1e293b;
}
QHeaderView::section {
    background: #f1f5f9;
    color: #475569;
    font-weight: 700;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    border: none;
    border-bottom: 2px solid #e2e8f0;
    padding: 8px 10px;
}
QHeaderView::section:first {
    border-top-left-radius: 6px;
}
QHeaderView::section:last {
    border-top-right-radius: 6px;
}
QPushButton {
    background: #3b82f6;
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 8px 18px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton:hover {
    background: #2563eb;
}
QPushButton:pressed {
    background: #1d4ed8;
}
QPushButton[class="secondary"] {
    background: #e2e8f0;
    color: #334155;
}
QPushButton[class="secondary"]:hover {
    background: #cbd5e1;
}
QPushButton[class="danger"] {
    background: #ef4444;
    color: #ffffff;
}
QPushButton[class="danger"]:hover {
    background: #dc2626;
}
QComboBox {
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 6px 12px;
    font-size: 12px;
    background: #ffffff;
    color: #1e293b;
    min-width: 120px;
}
QComboBox::drop-down {
    border: none;
    padding-right: 8px;
}
QComboBox QAbstractItemView {
    background: #ffffff;
    color: #1e293b;
    selection-background-color: transparent;
    selection-color: #1e293b;
    outline: none;
}
QComboBox QAbstractItemView::item:hover {
    background: transparent;
}
QComboBox QAbstractItemView::item:selected {
    background: transparent;
}
QListWidget {
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    font-size: 12px;
    padding: 4px;
    color: #1e293b;
}
QListWidget::item {
    padding: 6px 10px;
    border-radius: 4px;
    color: #1e293b;
}
QListWidget::item:hover {
    background: #f1f5f9;
}
QListWidget::item:selected {
    background: #dbeafe;
    color: #1e40af;
}
QLabel {
    color: #334155;
    font-size: 12px;
}
QLabel[class="heading"] {
    font-size: 16px;
    font-weight: 700;
    color: #0f172a;
}
QLabel[class="subheading"] {
    font-size: 12px;
    color: #64748b;
}
QLabel[class="badge-count"] {
    font-size: 11px;
    font-weight: 700;
    color: #ffffff;
    background: #3b82f6;
    border-radius: 10px;
    padding: 2px 8px;
}
"""


def _extract_participant_id(input_path: str) -> str:
    """Get participant ID (last path component) from an input path."""
    return Path(input_path).name if input_path else ""


def _extract_project(input_path: str) -> str:
    """Get project name (parent directory name) from an input path."""
    p = Path(input_path)
    return p.parent.name if input_path and p.parent.name != p.name else ""


class _StatusItem(QTableWidgetItem):
    """A table cell rendered as a coloured status badge."""

    def __init__(self, status: str):
        super().__init__(status)
        fg, bg = STATUS_STYLE.get(status, ("#334155", "#f1f5f9"))
        self.setForeground(QColor(fg))
        self.setBackground(QColor(bg))
        font = self.font()
        font.setWeight(QFont.Weight.DemiBold)
        font.setPointSize(11)
        self.setFont(font)
        self.setTextAlignment(Qt.AlignmentFlag.AlignCenter)


class _Separator(QFrame):
    """Thin horizontal rule."""

    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.Shape.HLine)
        self.setFrameShadow(QFrame.Shadow.Plain)
        self.setStyleSheet("color: #e2e8f0;")
        self.setFixedHeight(1)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        db.init()
        self.setWindowTitle("Transcription + Cry Detection Pipeline")
        self.setStyleSheet(STYLESHEET)

        tabs = QTabWidget()
        tabs.addTab(self._build_submit_tab(), "⬆  Submit")
        tabs.addTab(self._build_jobs_tab(), "📋  Jobs")
        self.setCentralWidget(tabs)
        self.resize(1080, 560)

        self.refresh_inbox()
        self.refresh()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(REFRESH_MS)

    # ── Submit tab ──────────────────────────────────────────────────

    def _build_submit_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(14)

        # Header
        heading = QLabel("Submit Subjects")
        heading.setProperty("class", "heading")
        lay.addWidget(heading)

        sub = QLabel("Select participants from the inbox and submit them as SLURM jobs.")
        sub.setProperty("class", "subheading")
        lay.addWidget(sub)

        lay.addWidget(_Separator())

        # Inbox directory row
        row2 = QHBoxLayout()
        row2.setSpacing(10)
        dir_lbl = QLabel("Inbox directory")
        dir_lbl.setFixedWidth(100)
        row2.addWidget(dir_lbl)
        self.dir_label = QLabel()
        self.dir_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.dir_label.setStyleSheet("color: #64748b; font-family: Menlo, Courier; font-size: 11px;")
        row2.addWidget(self.dir_label)
        row2.addStretch(1)
        lay.addLayout(row2)

        lay.addWidget(_Separator())

        # Inbox header
        row3 = QHBoxLayout()
        row3.setSpacing(10)
        inbox_label = QLabel("Unsubmitted Subjects")
        inbox_label.setStyleSheet("font-weight: 600; font-size: 13px; color: #0f172a;")
        row3.addWidget(inbox_label)
        self.inbox_count_label = QLabel("0")
        self.inbox_count_label.setProperty("class", "badge-count")
        row3.addWidget(self.inbox_count_label)
        row3.addStretch(1)
        refresh_inbox = QPushButton("↻  Refresh")
        refresh_inbox.setProperty("class", "secondary")
        refresh_inbox.clicked.connect(self.refresh_inbox)
        row3.addWidget(refresh_inbox)
        lay.addLayout(row3)

        self.inbox_list = QListWidget()
        self.inbox_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.inbox_list.setAlternatingRowColors(True)
        lay.addWidget(self.inbox_list)

        self.inbox_hint = QLabel()
        self.inbox_hint.setProperty("class", "subheading")
        lay.addWidget(self.inbox_hint)

        submit = QPushButton("Submit Selected")
        submit.setCursor(Qt.CursorShape.PointingHandCursor)
        submit.clicked.connect(self._submit_selected)
        lay.addWidget(submit, alignment=Qt.AlignLeft)

        return w

    def refresh_inbox(self) -> None:
        d = config.get("TRANSCRIBE_INPUT_DIR", "")
        self.dir_label.setText(d or "(not set in config.txt)")
        self.inbox_list.clear()
        if not d:
            self.inbox_hint.setText("Edit config.txt on the login node to set TRANSCRIBE_INPUT_DIR.")
            self.inbox_count_label.setText("0")
            return
        subjects = db.pending_subjects(d)
        for p in subjects:
            item = QListWidgetItem(os.path.basename(p))
            item.setData(Qt.ItemDataRole.UserRole, p)
            self.inbox_list.addItem(item)
        self.inbox_count_label.setText(str(len(subjects)))
        self.inbox_hint.setText(
            f"{len(subjects)} unsubmitted subject(s) in {os.path.basename(d)}"
        )

    def _submit_selected(self) -> None:
        items = self.inbox_list.selectedItems()
        if not items:
            QMessageBox.warning(self, "Submit", "Select subject(s) from the inbox list first.")
            return
        user = getpass.getuser()
        failed = []
        for item in items:
            path = item.data(Qt.ItemDataRole.UserRole)
            try:
                job_id = db.add_job(user, path)
                slurm_job_id = slurm.submit(job_id, path)
                db.set_slurm_job_id(job_id, slurm_job_id)
            except Exception as e:
                failed.append(f"{path}: {e}")
        if failed:
            QMessageBox.critical(self, "Some jobs failed", "\n".join(failed))
        self.refresh_inbox()
        self.refresh()

    # ── Jobs tab ────────────────────────────────────────────────────

    def _build_jobs_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(14)

        # Header
        heading = QLabel("Job Status")
        heading.setProperty("class", "heading")
        lay.addWidget(heading)

        sub = QLabel("Track the progress of submitted transcription jobs.")
        sub.setProperty("class", "subheading")
        lay.addWidget(sub)

        lay.addWidget(_Separator())

        # Summary cards row
        self.summary_frame = QHBoxLayout()
        self.summary_frame.setSpacing(12)
        self.summary_cards = {}
        for label, key, bg, fg in [
            ("Total", "all", "#f1f5f9", "#334155"),
            ("Pending", "pending", "#fef3c7", "#92400e"),
            ("Processing", "processing", "#ffedd5", "#9a3412"),
            ("Finished", "finished", "#d1fae5", "#065f46"),
            ("Failed", "failed", "#fee2e2", "#991b1b"),
        ]:
            card = self._make_summary_card(label, "0", bg, fg)
            self.summary_cards[key] = card
            self.summary_frame.addWidget(card)
        self.summary_frame.addStretch(1)
        lay.addLayout(self.summary_frame)

        lay.addWidget(_Separator())

        # Filter / action bar
        bar = QHBoxLayout()
        bar.setSpacing(10)
        filter_label = QLabel("Filter")
        filter_label.setStyleSheet("font-weight: 600;")
        bar.addWidget(filter_label)
        self.filter = QComboBox()
        self.filter.addItems(["all", "pending", "processing", "finished", "failed"])
        bar.addWidget(self.filter)
        self.filter.currentTextChanged.connect(self.refresh)
        bar.addStretch(1)
        reconcile_btn = QPushButton("⟳  Reconcile")
        reconcile_btn.setProperty("class", "secondary")
        reconcile_btn.setToolTip("Ask sacct about pending/processing jobs and mark stale rows")
        reconcile_btn.clicked.connect(self._reconcile)
        bar.addWidget(reconcile_btn)
        refresh_btn = QPushButton("↻  Refresh")
        refresh_btn.setProperty("class", "secondary")
        refresh_btn.clicked.connect(self.refresh)
        bar.addWidget(refresh_btn)
        lay.addLayout(bar)

        # Table
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(
            [c.replace("_", " ").title() for c in COLUMNS]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.setShowGrid(False)

        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.Interactive)
        # Let participant_id and project stretch nicely
        header.setSectionResizeMode(COLUMNS.index("participant_id"), QHeaderView.Stretch)
        header.setSectionResizeMode(COLUMNS.index("project"), QHeaderView.Stretch)
        # Reasonable defaults for narrow columns
        self.table.setColumnWidth(COLUMNS.index("id"), 50)
        self.table.setColumnWidth(COLUMNS.index("status"), 100)
        self.table.setColumnWidth(COLUMNS.index("slurm_job_id"), 90)
        self.table.setColumnWidth(COLUMNS.index("submitted_at"), 170)
        self.table.setColumnWidth(COLUMNS.index("finished_at"), 170)

        lay.addWidget(self.table)
        return w

    @staticmethod
    def _make_summary_card(title: str, value: str, bg: str, fg: str) -> QFrame:
        card = QFrame()
        card.setFixedSize(130, 70)
        card.setObjectName("summary_card")
        card.setStyleSheet(
            f"QFrame#summary_card {{ background: {bg}; border-radius: 8px; }}\n"
            f"QLabel#card_value {{ font-size: 20px; font-weight: 800; color: {fg}; background: transparent; }}\n"
            f"QLabel#card_title {{ font-size: 10px; font-weight: 600; color: {fg}; background: transparent; }}"
        )
        inner = QVBoxLayout(card)
        inner.setContentsMargins(10, 8, 10, 8)
        inner.setSpacing(2)
        val = QLabel(value)
        val.setObjectName("card_value")
        val.setAlignment(Qt.AlignmentFlag.AlignLeft)
        inner.addWidget(val)
        lbl = QLabel(title)
        lbl.setObjectName("card_title")
        lbl.setAlignment(Qt.AlignmentFlag.AlignLeft)
        inner.addWidget(lbl)
        return card

    def _update_summary_cards(self, jobs_all: list) -> None:
        counts = {"all": 0, "pending": 0, "processing": 0, "finished": 0, "failed": 0}
        for j in jobs_all:
            counts["all"] += 1
            s = j["status"]
            if s in counts:
                counts[s] += 1
        for key, card in self.summary_cards.items():
            val_label = card.findChild(QLabel, "card_value")
            if val_label:
                val_label.setText(str(counts.get(key, 0)))

    def _context_menu(self, pos) -> None:
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        job_id_item = self.table.item(row, COLUMNS.index("id"))
        if job_id_item is None:
            return
        j = db.get_job(int(job_id_item.text()))
        if j is None:
            return
        status, path = j["status"], j["input_path"] or ""
        menu = QMenu(self)

        if status == "failed" and j["error"]:
            menu.addAction("View Error", lambda: QMessageBox.critical(self, f"Job {j['id']} error", j["error"]))
        if status in ("pending", "processing") and j["slurm_job_id"]:
            menu.addAction("Cancel Job", lambda: self._cancel(j))
        if status in ("pending", "processing"):
            menu.addAction("Mark as Finished", lambda: self._mark_finished(j))
        if status == "failed":
            menu.addAction("Resubmit job", lambda: self._resubmit(j))
        menu.addSeparator()
        menu.addAction("Open Input Folder", lambda: self._open_path(path))
        if status == "finished" and path:
            out_dir = str(Path(os.environ.get("TRANSCRIBE_OUT", "outputs")) / Path(path).name)
            menu.addAction("Open Output Folder", lambda: self._open_path(out_dir))
        if j["slurm_job_id"]:
            log = str(Path(os.environ.get("SLURM_LOGS", "slurm_logs")) / f"transcribe_{j['slurm_job_id']}.out")
            menu.addAction("View Slurm Log", lambda: self._open_path(log))
        menu.addSeparator()
        menu.addAction("Copy Participant ID", lambda: QApplication.clipboard().setText(Path(path).name))
        menu.addAction("Copy Input Path", lambda: QApplication.clipboard().setText(path))
        menu.addSeparator()
        menu.addAction("Delete job", lambda: self._delete(j))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _open_path(self, p: str) -> None:
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(p)):
            QMessageBox.warning(self, "Open failed", f"Could not open:\n{p}")

    def _cancel(self, j) -> None:
        try:
            slurm.cancel(j["slurm_job_id"])
        except Exception as e:
            QMessageBox.critical(self, "Cancel failed", str(e))
            return
        db.finish_job(j["id"], False, f"cancelled via UI (slurm {j['slurm_job_id']})")
        self.refresh_inbox()
        self.refresh()

    def _mark_finished(self, j) -> None:
        db.finish_job(j["id"], True)
        self.refresh()

    def _resubmit(self, j) -> None:
        try:
            new_id = db.add_job(j["user"], j["input_path"])
            slurm_job_id = slurm.submit(new_id, j["input_path"])
            db.set_slurm_job_id(new_id, slurm_job_id)
        except Exception as e:
            QMessageBox.critical(self, "Resubmit failed", str(e))
            return
        self.refresh_inbox()
        self.refresh()

    def _delete(self, j) -> None:
        confirm = QMessageBox.question(
            self,
            "Delete Job",
            f"Delete job {j['id']} ({_extract_participant_id(j['input_path'])})?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        try:
            db.delete_job(j["id"])
        except Exception as e:
            QMessageBox.critical(self, "Delete failed", str(e))
            return
        self.refresh_inbox()
        self.refresh()

    def _reconcile(self) -> None:
        try:
            changed = slurm.reconcile()
        except Exception as e:
            QMessageBox.critical(self, "Reconcile failed", str(e))
            return
        if changed:
            QMessageBox.information(self, "Reconcile", "\n".join(changed))
        else:
            QMessageBox.information(self, "Reconcile", "Nothing to reconcile — all rows match Slurm.")
        self.refresh()

    def refresh(self) -> None:
        # Update summary cards with totals (unfiltered)
        all_jobs = db.list_jobs()
        self._update_summary_cards(all_jobs)

        # Filtered list for the table
        status = self.filter.currentText()
        jobs = all_jobs if status == "all" else db.list_jobs(status)

        self.table.setRowCount(len(jobs))
        for r, j in enumerate(jobs):
            input_path = j["input_path"] or ""
            row_data = {
                "id": str(j["id"]),
                "participant_id": _extract_participant_id(input_path),
                "project": _extract_project(input_path),
                "status": j["status"],
                "slurm_job_id": j["slurm_job_id"] or "—",
                "submitted_at": j["submitted_at"] or "",
                "finished_at": j["finished_at"] or "",
                "error": j["error"] or "",
            }

            for c, col in enumerate(COLUMNS):
                if col == "status":
                    item = _StatusItem(row_data[col])
                else:
                    item = QTableWidgetItem(row_data[col])

                # Store the full input_path on the participant_id cell for resubmit
                if col == "participant_id":
                    item.setData(Qt.ItemDataRole.UserRole, input_path)

                # Bold participant ID for visual emphasis
                if col == "participant_id":
                    font = item.font()
                    font.setWeight(QFont.Weight.DemiBold)
                    item.setFont(font)

                self.table.setItem(r, c, item)

        # Auto-adjust row heights
        self.table.resizeRowsToContents()


def main() -> None:
    app = QApplication([])

    # Use system default font with antialiasing
    font = app.font()
    font.setPointSize(12)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)

    w = MainWindow()
    w.show()
    app.exec()


if __name__ == "__main__":
    main()
