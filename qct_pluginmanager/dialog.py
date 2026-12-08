"""
dialog.py

QCT Plugin Manager window (non-modal). Left: plugin table, actions,
progress and log. Right: release notes and help. All GitHub and file
work goes through core.py.
"""
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import core

COLUMNS = ["Plugin", "Installed", "Latest", "Status", ""]

HELP_HTML = """
<h3>QCT Plugin Manager __VERSION__</h3>
<p>Installs and updates QCivilTools plugins straight from GitHub.</p>
<h4>Where versions come from</h4>
<p>QCT plugins: the highest version in <code>plugins.xml</code> (rebuilt
from the ZIPs in the repos) or in the repo's source code. This has no
hourly limit. GitHub can take about 5 minutes to show a new upload.</p>
<p>Repos you added, or all repos once a token is set: GitHub Releases,
ZIP files with the version in their name, and source code.</p>
<h4>Test builds</h4>
<p>A version ending above 0 (1.1.<b>1</b>), a GitHub pre-release or an
experimental plugin is a test build. These are hidden unless
<b>Include test builds</b> is ticked.</p>
<h4>Install, Update, Reinstall</h4>
<p>The download is checked before anything changes. The plugin is then
swapped and reloaded without restarting QGIS; its open window closes.
If a new version fails to start, the old one is put back. The manager
itself needs a QGIS restart after its own update.</p>
<h4>Backups</h4>
<p>The previous copy of each plugin is kept in:<br><code>__BACKUP__</code></p>
<h4>GitHub token</h4>
<p>Not needed for QCT plugins. It is for private repos, or if you added
many repos and reach GitHub's limit of 60 requests an hour (each added
repo uses 2 per check). It is stored encrypted
by QGIS, which asks for your master password. Use a fine-grained,
read-only token (Contents: read). Enter nothing to clear it.</p>
"""


class PluginManagerDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.rows = []
        self.token = None
        self.busy = False
        self.setWindowTitle("QCT Plugin Manager")
        self.resize(1080, 640)
        self.setMinimumSize(720, 420)
        self._build_ui()
        self._center_on_main_window()
        QTimer.singleShot(0, self.check)

    def _center_on_main_window(self):
        main_window = self.iface.mainWindow()
        if main_window is not None:
            frame = self.frameGeometry()
            frame.moveCenter(main_window.frameGeometry().center())
            self.move(frame.topLeft())

    # ------------------------------------------------------------------ UI

    def _build_ui(self):
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(True)
        header = self.table.horizontalHeader()
        for column in range(len(COLUMNS)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._selection_changed)

        self.check_button = self._button("Check for updates", self.check)
        self.update_all_button = self._button("Update all", self.update_all)
        self.tests_box = QCheckBox("Include test builds")
        self.tests_box.toggled.connect(self._compare_all)
        self.add_button = self._button("Add repo...", self.add_repo)
        self.remove_button = self._button("Remove repo", self.remove_repo)
        self.token_button = self._button("GitHub token...", self.set_token)

        plugins = QGroupBox("Plugins")
        layout = QVBoxLayout(plugins)
        layout.addWidget(self.table)
        layout.addLayout(self._bar(self.check_button, self.update_all_button,
                                   self.tests_box))
        layout.addLayout(self._bar(self.add_button, self.remove_button,
                                   self.token_button))

        self.progress = QProgressBar()
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(120)
        status = QGroupBox("Progress")
        layout = QVBoxLayout(status)
        layout.addWidget(self.progress)
        layout.addWidget(self.log_view)

        left = QWidget()
        layout = QVBoxLayout(left)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(plugins, 1)
        layout.addWidget(status)

        self.notes_view = QPlainTextEdit()
        self.notes_view.setReadOnly(True)
        self.notes_view.setPlaceholderText("Select a plugin to see its release notes.")
        help_view = QTextBrowser()
        own = core.installed_version(core.SELF_FOLDER)
        help_view.setHtml(HELP_HTML.replace("__VERSION__", core.version_text(own))
                          .replace("__BACKUP__", core.backup_dir()))
        tabs = QTabWidget()
        tabs.addTab(self.notes_view, "Release notes")
        tabs.addTab(help_view, "Help")

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(tabs)
        splitter.setSizes([740, 340])
        splitter.setChildrenCollapsible(False)
        QVBoxLayout(self).addWidget(splitter)
        self._selection_changed()

    def _button(self, text, slot):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.clicked.connect(lambda _checked=False: slot())
        return button

    @staticmethod
    def _bar(*widgets):
        bar = QHBoxLayout()
        for widget in widgets:
            bar.addWidget(widget)
        bar.addStretch()
        return bar

    def _compare_all(self, *_args):
        for row in self.rows:
            core.compare(row, self.tests_box.isChecked())
        self._fill_table()

    def _fill_table(self):
        selected = self.table.currentRow()
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.rows))
        for index, row in enumerate(self.rows):
            latest = core.version_text(row["latest"])
            if row["build"] and row["build"]["test"]:
                latest += " (test)"
            values = [row["name"], core.version_text(row["installed"]) or "-",
                      latest or "-", row["status"]]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if row["action"] == "Update":
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.table.setItem(index, column, item)
            if row["action"]:
                self.table.setCellWidget(index, 4, self._button(
                    row["action"], lambda r=row: self.run_installs([r])))
        self.table.resizeRowsToContents()
        if 0 <= selected < len(self.rows):
            self.table.selectRow(selected)
        self._selection_changed()

    def _selected(self):
        index = self.table.currentRow()
        return self.rows[index] if 0 <= index < len(self.rows) else None

    def _selection_changed(self):
        row = self._selected()
        self.notes_view.setPlainText(
            (row["notes"] or "No release notes found.") if row else "")
        self.remove_button.setEnabled(bool(row and row["entry"].get("user")))
        self.update_all_button.setEnabled(
            any(r["action"] == "Update" for r in self.rows))

    def log(self, text):
        self.log_view.appendPlainText(text)

    def _set_busy(self, busy, steps=1):
        self.busy = busy
        for widget in (self.table, self.check_button, self.update_all_button,
                       self.tests_box, self.add_button, self.remove_button,
                       self.token_button):
            widget.setEnabled(not busy)
        if busy:
            self.progress.setRange(0, steps)
            self.progress.setValue(0)
        else:
            self._selection_changed()

    def _step(self, item_id, ok, message):
        """progress_callback(item_id, ok, message)"""
        self.progress.setValue(self.progress.value() + 1)
        if message:
            self.log(f"{'' if ok else 'FAILED - '}{item_id}: {message}")
        QApplication.processEvents()

    # ------------------------------------------------------------- actions

    def check(self, *_args):
        if self.busy:
            return
        entries = core.load_library()
        self._set_busy(True, len(entries))
        try:
            if self.token is None:
                self.token = core.load_token()
            rows = []
            feed = {}
            if not self.token:
                try:
                    feed = core.load_feed()
                except core.ManagerError as e:
                    self.log(f"WARNING - plugins.xml: {e} Versions may be out of date.")
            for entry in entries:
                row = core.check_plugin(entry, feed, self.token)
                rows.append(row)
                self._step(row["name"], True, "")
            self.rows = rows
            self._compare_all()
            updates = sum(r["action"] == "Update" for r in rows)
            self.log(f"Checked {len(rows)} repos, {updates} update(s) available.")
            for name, folder in core.find_duplicates(rows):
                self.log(f"WARNING - {name} is also installed in folder '{folder}'. "
                         "Uninstall that copy in Plugins > Manage and Install Plugins.")
        finally:
            self._set_busy(False)

    def update_all(self):
        # The manager goes last: its own update needs a restart.
        rows = [r for r in self.rows if r["action"] == "Update"]
        self.run_installs(sorted(rows, key=lambda r: r["folder"] == core.SELF_FOLDER))

    def run_installs(self, rows):
        if self.busy or not rows:
            return
        notes = [f"{r['name']}: {r['entry']['update_note']}" for r in rows
                 if r["installed"] and r["entry"].get("update_note")]
        if notes and QMessageBox.question(
                self, "QCT Plugin Manager", "\n\n".join(notes) + "\n\nContinue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self._set_busy(True, len(rows))
        try:
            for row in rows:
                try:
                    message, ok = core.install(row, self.token), True
                except (core.ManagerError, OSError) as e:
                    message, ok = str(e), False
                # No second GitHub check: only the installed version changed.
                row["folder"] = row["folder"] or core.QgsSettings().value(
                    f"{core.SETTINGS}folders/{row['entry']['owner']}_"
                    f"{row['entry']['repo']}", "")
                row["installed"] = core.installed_version(row["folder"])
                if row["installed"] == row["latest"]:
                    row["status"], row["action"] = "Up to date", "Reinstall"
                self._step(row["name"], ok, message)
        finally:
            self._set_busy(False)
        # Later, because this runs from a button inside the table.
        QTimer.singleShot(0, self._fill_table)

    def add_repo(self):
        text, ok = QInputDialog.getText(
            self, "Add repo", "GitHub repo (owner/repo or link):")
        if ok and text.strip():
            try:
                core.add_user_repo(text)
            except core.ManagerError as e:
                QMessageBox.warning(self, "Add repo", str(e))
                return
            self.check()

    def remove_repo(self):
        row = self._selected()
        if row and row["entry"].get("user"):
            core.remove_user_repo(row["entry"])
            self.rows.remove(row)
            self._fill_table()

    def set_token(self):
        text, ok = QInputDialog.getText(
            self, "GitHub token", "Read-only token (leave empty to clear):",
            QLineEdit.EchoMode.Password)
        if ok:
            try:
                core.save_token(text.strip())
            except core.ManagerError as e:
                QMessageBox.warning(self, "GitHub token", str(e))
                return
            self.token = text.strip()
            self.check()

    def closeEvent(self, event):
        if self.busy:
            event.ignore()
        else:
            super().closeEvent(event)

    def reject(self):
        if not self.busy:
            super().reject()
