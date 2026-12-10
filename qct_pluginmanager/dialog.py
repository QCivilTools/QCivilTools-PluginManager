"""
dialog.py

QCivilTools GitHub Plugin Manager window (non-modal). Left: two tabs, one for
the QCivilTools plugins and one for other GitHub repos the user adds,
then progress and log. Right: release notes and help. All GitHub and
file work goes through core.py.
"""
import html
import os

from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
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

TITLE = "QCivilTools GitHub Plugin Manager"

QCT_INTRO = """
<b>QCivilTools (QCT)</b> is a free, open-source suite of QGIS plugins for
civil and hydraulic engineering design. Each tool adds itself to the
<b>QCivilTools</b> menu. To install plugins from any other GitHub repo,
use the <b>Other GitHub plugins</b> tab.<br>
Made by <b>__AUTHOR__</b>, based on everyday civil design work.
Contact: <a href="mailto:__EMAIL__">__EMAIL__</a> &middot; Source code and issues:
<a href="https://github.com/QCivilTools">github.com/QCivilTools</a>
"""

OTHER_INTRO = """
Install QGIS plugins straight from GitHub, including ones that are
<b>not on the official QGIS plugin repository</b>.
<b>How:</b> click <b>Add repo...</b>, paste the plugin's GitHub address
(e.g. <code>https://github.com/owner/repo</code> or <code>owner/repo</code>),
then click <b>Install</b>. Later, <b>Check for updates</b> shows new
versions. These plugins are <b>not part of QCivilTools</b> and are not
checked by it: only add repos you trust. See <b>Help</b> for details.
"""

HELP_HTML = """
<h3>QCivilTools GitHub Plugin Manager __VERSION__</h3>
<p>Installs and updates QGIS plugins straight from GitHub, without
restarting QGIS.</p>
<h4>QCivilTools tab</h4>
<p>Lists every QCivilTools plugin with the version you have and the
newest version available. Click <b>Install</b>, <b>Update</b> or
<b>Reinstall</b> on a row, or <b>Update all</b>.</p>
<p>A version marked <b>(test)</b> is a preview that is still being
tested. You can install it like any other version.</p>
<p>A new release can take a few minutes to appear after it is
published.</p>
<p>When a new QCivilTools plugin is published, the manager asks if you
want to add it to the list. If you chose <b>No</b> and change your mind,
use <b>Add repo...</b> on the Other GitHub plugins tab with the plugin's
GitHub address; it is then added to the QCivilTools tab.</p>
<h4>Add a plugin from GitHub</h4>
<ol>
<li>Open the <b>Other GitHub plugins</b> tab.</li>
<li>Click <b>Add repo...</b> and paste the repo's address, for example
<code>https://github.com/owner/repo</code> or just
<code>owner/repo</code>. Copy it from the browser's address bar on
the repo's GitHub page.</li>
<li>The plugin appears in the list with its newest version. Click
<b>Install</b>.</li>
<li>Later, click <b>Check for updates</b>; an <b>Update</b> button
appears when a newer version is out. <b>Update all</b> updates every
plugin on the tab.</li>
<li>To stop following a repo, select it and click <b>Remove repo</b>.
This does not uninstall the plugin; use
<b>Plugins &gt; Manage and Install Plugins</b> for that.</li>
</ol>
<p><b>Which repos work:</b> any GitHub repo that holds a QGIS plugin.
The plugin does not need to be on the official QGIS plugin
repository.</p>
<p><b>Private repos:</b> click <b>GitHub token...</b> and enter a
read-only token from your GitHub account (Settings &gt; Developer
settings &gt; Fine-grained tokens, Contents: read).</p>
<p><b>"GitHub hourly limit reached":</b> GitHub limits how often it can
be checked. Wait up to an hour, or set a GitHub token.</p>
<p><b>Safety:</b> a plugin runs with the same rights as QGIS. Only add
repos from authors you trust. The download is checked, and the old
version kept as a backup, but the code itself is not reviewed.</p>
<h4>Install, Update, Reinstall</h4>
<p>The download is checked before anything changes. The plugin is then
replaced and reloaded; its open window closes. If a new version fails
to start, the old one is put back. This manager itself needs a QGIS
restart after its own update.</p>
<h4>Backups</h4>
<p>The previous copy of each plugin is kept in:<br><code>__BACKUP__</code></p>
<h4>GitHub token</h4>
<p>Not needed for QCivilTools plugins. It is stored encrypted by QGIS,
which asks for your master password. Enter nothing to clear it.</p>
"""


def fill_author(html):
    """Author and email come from metadata.txt, never typed twice."""
    own = core.read_installed(core.SELF_FOLDER) or {}
    return (html.replace("__AUTHOR__", own.get("author", ""))
            .replace("__EMAIL__", own.get("email", "")))


def about_html():
    """About tab: author, the QCivilTools suite with links, licence.
    Everything comes from metadata.txt, the plugin list and LICENSE."""
    own = core.read_installed(core.SELF_FOLDER) or {}
    copyright_line = ""
    try:
        with open(os.path.join(core.PLUGIN_DIR, "LICENSE"), encoding="utf-8") as f:
            copyright_line = next((ln.strip() for ln in f if "Copyright" in ln), "")
    except OSError:
        pass
    tools = "".join(
        f'<li><a href="https://github.com/{e["owner"]}/{e["repo"]}">'
        f'{html.escape(e["name"])}</a> &ndash; {html.escape(e.get("purpose", ""))}</li>'
        for e in core.qct_library())
    home = own.get("homepage", "")
    tracker = own.get("tracker", "")
    return f"""
<h3>{html.escape(own.get("name", TITLE))} {html.escape(own.get("version", ""))}</h3>
<p>{html.escape(own.get("description", ""))}</p>
<h4>Author</h4>
<p><b>{html.escape(own.get("author", ""))}</b><br>
<a href="mailto:{own.get("email", "")}">{html.escape(own.get("email", ""))}</a></p>
<p>QCivilTools grew out of everyday civil design work: each tool does a
job the author needed in real projects, inside QGIS.</p>
<h4>The QCivilTools suite</h4>
<p>Free, open-source QGIS plugins for civil and hydraulic engineering
design, all under the <b>QCivilTools</b> menu.
<a href="https://github.com/QCivilTools">github.com/QCivilTools</a></p>
<ul>{tools}</ul>
<h4>Links</h4>
<p><a href="{home}">Source code</a> &middot;
<a href="{tracker}">Report a problem or suggest a feature</a></p>
<h4>Licence</h4>
<p>{html.escape(copyright_line)}<br>
Free software under the
<a href="https://www.gnu.org/licenses/gpl-3.0.html">GNU General Public
License, version 3 or later</a> (GPL-3.0-or-later). You may use, share
and change it. It comes with no warranty.</p>
"""


def _button(text, slot):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.clicked.connect(lambda _checked=False: slot())
    return button


def _bar(*widgets):
    bar = QHBoxLayout()
    for widget in widgets:
        bar.addWidget(widget)
    bar.addStretch()
    return bar


class PluginPage(QWidget):
    """One tab: a list of repos with its own table and buttons."""

    def __init__(self, owner, third_party):
        super().__init__()
        self.owner = owner
        self.third_party = third_party
        self.rows = []
        self.columns = (["Plugin", "Repo", "Installed", "Latest", "Status", ""]
                        if third_party else
                        ["Plugin", "What it does", "Installed", "Latest", "Status", ""])

        intro = QLabel(OTHER_INTRO if third_party else fill_author(QCT_INTRO))
        intro.setWordWrap(True)
        intro.setOpenExternalLinks(True)
        intro.setTextFormat(Qt.TextFormat.RichText)

        self.table = QTableWidget(0, len(self.columns))
        self.table.setHorizontalHeaderLabels(self.columns)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(True)
        header = self.table.horizontalHeader()
        for column in range(len(self.columns)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        # Status may hold an error message on the other tab; here it is short.
        header.setSectionResizeMode(4 if third_party else 1, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(owner.selection_changed)

        self.check_button = _button("Check for updates", self.check)
        self.update_all_button = _button("Update all", self.update_all)
        self.controls = [self.table, self.check_button, self.update_all_button]

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.table, 1)
        layout.addLayout(_bar(self.check_button, self.update_all_button))
        if third_party:
            self.add_button = _button("Add repo...", self.add_repo)
            self.remove_button = _button("Remove repo", self.remove_repo)
            self.token_button = _button("GitHub token...", owner.set_token)
            self.controls += [self.add_button, self.remove_button, self.token_button]
            layout.addLayout(_bar(self.add_button, self.remove_button,
                                  self.token_button))

    # --------------------------------------------------------------- table

    def entries(self):
        return core.third_party_library() if self.third_party else core.qct_library()

    def compare_all(self, *_args):
        for row in self.rows:
            core.compare(row, include_tests=True)
        self.fill_table()

    def fill_table(self):
        selected = self.table.currentRow()
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.rows))
        for index, row in enumerate(self.rows):
            latest = core.version_text(row["latest"])
            # Test-build marks are for QCivilTools plugins only.
            if row["build"] and row["build"]["test"] and not self.third_party:
                latest += " (test)"
            entry = row["entry"]
            second = (f"{entry['owner']}/{entry['repo']}" if self.third_party
                      else entry.get("purpose", ""))
            values = [row["name"], second, core.version_text(row["installed"]) or "-",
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
                self.table.setCellWidget(index, 5, _button(
                    row["action"], lambda r=row: self.run_installs([r])))
        self.table.resizeRowsToContents()
        if 0 <= selected < len(self.rows):
            self.table.selectRow(selected)
        self.owner.selection_changed()

    def selected(self):
        index = self.table.currentRow()
        return self.rows[index] if 0 <= index < len(self.rows) else None

    def refresh_buttons(self):
        self.update_all_button.setEnabled(
            any(r["action"] == "Update" for r in self.rows))
        if self.third_party:
            self.remove_button.setEnabled(self.selected() is not None)

    # ------------------------------------------------------------- actions

    def check(self, *_args):
        owner = self.owner
        entries = self.entries()
        if owner.busy or not entries:
            self.rows = [] if not entries else self.rows
            self.fill_table()
            return
        owner.set_busy(True, len(entries))
        try:
            token = owner.get_token()
            feed = {}
            if not self.third_party and not token:
                try:
                    feed = core.load_feed()
                except core.ManagerError as e:
                    owner.log(f"WARNING - could not read the QCivilTools plugin list: {e} "
                              "Versions may be out of date.")
            rows = []
            for entry in entries:
                row = core.check_plugin(entry, feed, token)
                rows.append(row)
                owner.step(row["name"], True, "")
            self.rows = rows
            self.compare_all()
            updates = sum(r["action"] == "Update" for r in rows)
            label = "other GitHub plugins" if self.third_party else "QCivilTools plugins"
            owner.log(f"Checked {len(rows)} {label}, {updates} update(s) available.")
            if not self.third_party:
                for name, folder, by in core.find_duplicates(rows):
                    what = ("is also installed" if name == by
                            else f"is replaced by {by}, and is still installed")
                    owner.log(f"WARNING - {name} {what} in folder '{folder}'. Uninstall "
                              "that copy in Plugins > Manage and Install Plugins.")
        finally:
            owner.set_busy(False)
        if not self.third_party:
            # After the window has updated, so the question appears over it.
            QTimer.singleShot(0, owner.offer_new_plugins)

    def update_all(self):
        # The manager goes last: its own update needs a restart.
        rows = [r for r in self.rows if r["action"] == "Update"]
        self.run_installs(sorted(rows, key=lambda r: r["folder"] == core.SELF_FOLDER))

    def run_installs(self, rows):
        owner = self.owner
        if owner.busy or not rows:
            return
        notes = [f"{r['name']}: {r['entry']['update_note']}" for r in rows
                 if r["installed"] and r["entry"].get("update_note")]
        if self.third_party and any(r["installed"] is None for r in rows):
            notes.append("This plugin is not from QCivilTools and has not been checked "
                         "by it. Install it only if you trust its author.")
        if notes and QMessageBox.question(
                owner, TITLE, "\n\n".join(notes) + "\n\nContinue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        owner.set_busy(True, len(rows))
        try:
            token = owner.get_token()
            for row in rows:
                try:
                    message, ok = core.install(row, token), True
                except (core.ManagerError, OSError) as e:
                    message, ok = str(e), False
                # No second GitHub check: only the installed version changed.
                row["folder"] = row["folder"] or core.QgsSettings().value(
                    f"{core.SETTINGS}folders/{row['entry']['owner']}_"
                    f"{row['entry']['repo']}", "")
                row["installed"] = core.installed_version(row["folder"])
                if row["installed"] == row["latest"]:
                    row["status"], row["action"] = "Up to date", "Reinstall"
                owner.step(row["name"], ok, message)
        finally:
            owner.set_busy(False)
        # Later, because this runs from a button inside the table.
        QTimer.singleShot(0, self.fill_table)

    def add_repo(self):
        text, ok = QInputDialog.getText(
            self.owner, "Add repo", "GitHub repo (owner/repo or link):")
        if ok and text.strip():
            try:
                where = core.add_user_repo(text)
            except core.ManagerError as e:
                QMessageBox.warning(self.owner, "Add repo", str(e))
                return
            if where == "qct":
                self.owner.log("Added to the QCivilTools tab.")
                self.owner.qct_page.check()
                return
            self.check()

    def remove_repo(self):
        row = self.selected()
        if row:
            core.remove_user_repo(row["entry"])
            self.rows.remove(row)
            self.fill_table()


class PluginManagerDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.token = None
        self.busy = False
        self.setWindowTitle(TITLE)
        self.resize(1180, 660)
        self.setMinimumSize(760, 440)
        self._build_ui()
        self._center_on_main_window()
        QTimer.singleShot(0, self.check_all)

    def _center_on_main_window(self):
        main_window = self.iface.mainWindow()
        if main_window is not None:
            frame = self.frameGeometry()
            frame.moveCenter(main_window.frameGeometry().center())
            self.move(frame.topLeft())

    def _build_ui(self):
        self.qct_page = PluginPage(self, third_party=False)
        self.other_page = PluginPage(self, third_party=True)
        self.pages = QTabWidget()
        self.pages.addTab(self.qct_page, "QCivilTools")
        self.pages.addTab(self.other_page, "Other GitHub plugins")
        self.pages.currentChanged.connect(self.selection_changed)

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
        layout.addWidget(self.pages, 1)
        layout.addWidget(status)

        self.notes_view = QPlainTextEdit()
        self.notes_view.setReadOnly(True)
        self.notes_view.setPlaceholderText("Select a plugin to see its release notes.")
        help_view = QTextBrowser()
        own = core.installed_version(core.SELF_FOLDER)
        help_view.setOpenExternalLinks(True)
        help_view.setHtml(fill_author(HELP_HTML).replace("__VERSION__", core.version_text(own))
                          .replace("__BACKUP__", core.backup_dir()))
        about_view = QTextBrowser()
        about_view.setOpenExternalLinks(True)
        about_view.setHtml(about_html())
        tabs = QTabWidget()
        tabs.addTab(self.notes_view, "Release notes")
        tabs.addTab(help_view, "Help")
        tabs.addTab(about_view, "About")

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(tabs)
        splitter.setSizes([840, 340])
        splitter.setChildrenCollapsible(False)
        QVBoxLayout(self).addWidget(splitter)
        self.selection_changed()

    # -------------------------------------------------------------- shared

    def current_page(self):
        return self.pages.currentWidget()

    def selection_changed(self, *_args):
        page = self.current_page()
        row = page.selected() if page else None
        self.notes_view.setPlainText(
            (row["notes"] or "No release notes found.") if row else "")
        for each in (self.qct_page, self.other_page):
            if not self.busy:
                each.refresh_buttons()

    def log(self, text):
        self.log_view.appendPlainText(text)

    def get_token(self):
        if self.token is None:
            self.token = core.load_token()
        return self.token

    def set_busy(self, busy, steps=1):
        self.busy = busy
        for page in (self.qct_page, self.other_page):
            for widget in page.controls:
                widget.setEnabled(not busy)
        if busy:
            self.progress.setRange(0, steps)
            self.progress.setValue(0)
        else:
            self.selection_changed()

    def step(self, item_id, ok, message):
        """progress_callback(item_id, ok, message)"""
        self.progress.setValue(self.progress.value() + 1)
        if message:
            self.log(f"{'' if ok else 'FAILED - '}{item_id}: {message}")
        QApplication.processEvents()

    def offer_new_plugins(self):
        """Ask whether to add QCivilTools plugins published since this list."""
        if self.busy:
            return
        try:
            new = core.new_discoveries(core.load_discovered())
        except core.ManagerError:
            return  # nothing to offer; the normal check still works
        if not new:
            return
        lines = "\n".join(f"\u2022 {e['name']}" + (f" \u2013 {e['purpose']}"
                                                   if e["purpose"] else "")
                          for e in new)
        many = len(new) > 1
        answer = QMessageBox.question(
            self, TITLE,
            f"New QCivilTools plugin{'s' if many else ''} found:\n\n{lines}\n\n"
            f"Add {'them' if many else 'it'} to the QCivilTools list?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            core.add_discovered(new)
            self.log("Added: " + ", ".join(e["name"] for e in new))
            self.qct_page.check()
        else:
            core.dismiss_discovered(new)

    def check_all(self):
        self.qct_page.check()
        self.other_page.check()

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
            self.check_all()

    def closeEvent(self, event):
        if self.busy:
            event.ignore()
        else:
            super().closeEvent(event)

    def reject(self):
        if not self.busy:
            super().reject()
