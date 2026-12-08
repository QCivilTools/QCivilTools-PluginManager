"""
__init__.py

classFactory() ONLY. Evicts stale cached submodules from sys.modules
first, so a reinstalled ZIP never runs old bytecode.
"""


def classFactory(iface):
    import sys
    for mod_name in [m for m in sys.modules if m.startswith("qct_pluginmanager.")]:
        del sys.modules[mod_name]
    from .plugin import PluginManagerPlugin
    return PluginManagerPlugin(iface)
