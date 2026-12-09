"""
plugin.py

QCivilTools GitHub Plugin Manager — Plugin class: initGui/unload, menu + toolbar
registration under the shared QCivilTools menu (see
qct_menu_helper.py).
"""
import os

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction, QToolBar

from .qct_menu_helper import (
    find_qct_menu,
    get_or_create_qct_menu,
    remove_action_from_qct_menu,
)

PLUGIN_DIR = os.path.dirname(__file__)
TOOLBAR_OBJECT_NAME = "QCivilToolsToolbar"


def _get_or_create_qct_toolbar(iface):
    main_window = iface.mainWindow()
    for toolbar in main_window.findChildren(QToolBar):
        if toolbar.objectName() == TOOLBAR_OBJECT_NAME:
            return toolbar
    toolbar = iface.addToolBar("QCivilTools")
    toolbar.setObjectName(TOOLBAR_OBJECT_NAME)
    return toolbar


def _put_first(widget, action):
    """Insert action as the first item of a menu or toolbar, followed by a
    separator. Returns the separator so unload() can remove it."""
    existing = widget.actions()
    if existing:
        widget.insertAction(existing[0], action)
        return widget.insertSeparator(existing[0])
    widget.addAction(action)
    return widget.addSeparator()


class PluginManagerPlugin:
    """QCivilTools GitHub Plugin Manager — install and update QCT plugins from GitHub."""

    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.toolbar = None
        self.dialog = None
        self.menu_separator = None
        self.toolbar_separator = None

    def initGui(self):
        icon_path = os.path.join(PLUGIN_DIR, "icon.png")
        self.action = QAction(
            QIcon(icon_path), "QCivilTools GitHub Plugin Manager", self.iface.mainWindow()
        )
        self.action.setStatusTip(
            "Install and update QCivilTools plugins from GitHub"
        )
        self.action.triggered.connect(self.run)

        # Shared QCivilTools menu — finds the existing menu if another
        # QCT plugin created it first; never assume load order.
        # The manager goes first, with a separator line before the tools,
        # whichever QCT plugin loaded first. A separator at the end of a
        # menu is hidden by Qt until other tools are added below it.
        menu = get_or_create_qct_menu(self.iface)
        self.menu_separator = _put_first(menu, self.action)

        # Shared QCivilTools toolbar, same find-or-create pattern.
        self.toolbar = _get_or_create_qct_toolbar(self.iface)
        self.toolbar_separator = _put_first(self.toolbar, self.action)

        self.iface.addPluginToMenu("QCivilTools", self.action)

    def unload(self):
        for widget, separator in ((find_qct_menu(self.iface), self.menu_separator),
                                  (self.toolbar, self.toolbar_separator)):
            if widget is not None and separator is not None:
                widget.removeAction(separator)
        remove_action_from_qct_menu(self.iface, self.action)
        self.iface.removePluginMenu("QCivilTools", self.action)
        if self.toolbar:
            self.toolbar.removeAction(self.action)
        if self.dialog:
            self.dialog.close()
            self.dialog = None

    def run(self):
        # Re-use a single non-modal dialog instance so re-clicking the
        # menu action raises the existing window instead of opening
        # duplicates.
        if self.dialog is None:
            from .dialog import PluginManagerDialog
            self.dialog = PluginManagerDialog(self.iface, parent=self.iface.mainWindow())
            self.dialog.destroyed.connect(self._on_dialog_destroyed)
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def _on_dialog_destroyed(self):
        self.dialog = None
