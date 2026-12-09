# QCivilTools GitHub Plugin Manager and plugin repository

QCivilTools (QCT) is a free suite of QGIS plugins for civil and hydraulic
engineering design, made by Dat Vu (datmast@gmail.com) from everyday civil
design work.

Two ways to install and update QCivilTools plugins in QGIS.

## Option 1: QGIS plugin repository

In QGIS: **Plugins > Manage and Install Plugins > Settings > Add**, then
paste this URL:

    https://raw.githubusercontent.com/QCivilTools/QCivilTools-PluginManager/main/plugins.xml

`plugins.xml` is rebuilt every day by GitHub Actions. To rebuild it right
after a release: **Actions > Rebuild plugins.xml > Run workflow**, or run
`python tools/build_plugins_xml.py` and upload the result.

## Option 2: QCivilTools GitHub Plugin Manager

Install the newest `QCT-Plugin-Manager` ZIP with **Install from ZIP**, then open
**QCivilTools > QCivilTools GitHub Plugin Manager**.

## Releasing a plugin

Upload the ZIP to the plugin's own repo with the version in its name, for
example `QCT-RasterTools-1_2_0.zip`. Then rebuild `plugins.xml`
(see Option 1); both options read it.
A new plugin must first be added to
`qct_pluginmanager/qct_pluginmanager_library.json`.

Licence: GPL-3.0-or-later.
