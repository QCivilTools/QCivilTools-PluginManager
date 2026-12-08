"""Rebuild plugins.xml from the ZIPs stored in the QCT repos.

Run from the repo root:  python tools/build_plugins_xml.py
Needs Python 3.9+ and git. Takes the highest version of each plugin, read
from metadata.txt inside the ZIP. A test build (C above 0) newer than the
approved one is listed as well, marked experimental.
"""
import configparser
import html
import json
import pathlib
import re
import subprocess
import tempfile
import urllib.parse
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIBRARY = ROOT / "qct_pluginmanager" / "qct_pluginmanager_library.json"
OWN_REPO = "QCivilTools-PluginManager"
FIELDS = [("description", "description"), ("about", "about"),
          ("qgis_minimum_version", "qgisMinimumVersion"),
          ("qgis_maximum_version", "qgisMaximumVersion"),
          ("homepage", "homepage"), ("tracker", "tracker"),
          ("repository", "repository"), ("author_name", "author"),
          ("author_email", "email"), ("category", "category"),
          ("tags", "tags"), ("changelog", "changelog")]


def read_zip(path, folder):
    """metadata.txt of the plugin in this ZIP, or None."""
    try:
        with zipfile.ZipFile(path) as archive:
            text = archive.read(f"{folder}/metadata.txt").decode("utf-8-sig")
    except (KeyError, zipfile.BadZipFile):
        return None
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    parser.read_string(text)
    return dict(parser["general"])


def newest(repo_dir, folder, released):
    builds = []
    for path in repo_dir.rglob("*.zip"):
        meta = read_zip(path, folder)
        if meta:
            version = tuple(int(n) for n in re.findall(r"\d+", meta["version"])[:3])
            test = (len(version) > 2 and version[2] > 0) or (
                meta.get("experimental", "").lower() in ("true", "yes"))
            test = test and meta["version"] != released
            builds.append((not test, version, path.relative_to(repo_dir).as_posix(), meta))
    best = max(builds, key=lambda b: b[1:3], default=None)
    approved = max((b for b in builds if b[0]), key=lambda b: b[1:3], default=None)
    return [b for b in (approved, best if best != approved else None) if b]


def to_xml(entry, build, icon):
    approved, _version, path, meta = build
    raw = f"https://raw.githubusercontent.com/{entry['owner']}/{entry['repo']}/HEAD/"
    tags = [(tag, meta.get(key, "")) for tag, key in FIELDS]
    # QGIS takes the plugin ID from file_name up to the first dot, so it
    # must start with the plugin folder, not with the real ZIP name.
    tags += [("file_name", f"{entry['folder']}.{meta['version']}.zip"),
             ("download_url", raw + urllib.parse.quote(path)),
             ("icon", raw + icon if icon else ""),
             ("experimental", str(not approved)), ("deprecated", "False")]
    name, version = html.escape(meta["name"]), html.escape(meta["version"])
    lines = [f'  <pyqgis_plugin name="{name}" version="{version}">',
             f"    <version>{version}</version>"]
    lines += [f"    <{t}>{html.escape(v)}</{t}>" for t, v in tags if v]
    return "\n".join(lines + ["  </pyqgis_plugin>"])


def main():
    items = []
    with tempfile.TemporaryDirectory() as tmp:
        for entry in json.loads(LIBRARY.read_text(encoding="utf-8"))["plugins"]:
            repo_dir = ROOT
            if entry["repo"] != OWN_REPO:
                repo_dir = pathlib.Path(tmp) / entry["repo"]
                url = f"https://github.com/{entry['owner']}/{entry['repo']}"
                subprocess.run(["git", "clone", "-q", "--depth", "1", url,
                                str(repo_dir)], check=True)
            builds = newest(repo_dir, entry["folder"], entry.get("released"))
            if not builds:
                print(f"SKIPPED {entry['name']}: no plugin ZIP in {entry['repo']}")
                continue
            icon = f"{entry['folder']}/icon.png"
            if not (repo_dir / icon).is_file():
                icon = ""
            for build in builds:
                items.append(to_xml(entry, build, icon))
                print(f"{entry['name']} {build[3]['version']}  <-  {build[2]}")
    text = '<?xml version="1.0" encoding="UTF-8"?>\n<plugins>\n%s\n</plugins>\n'
    (ROOT / "plugins.xml").write_text(text % "\n".join(items), encoding="utf-8")


if __name__ == "__main__":
    main()
