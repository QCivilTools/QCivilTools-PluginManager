"""Rebuild plugins.xml and discovered.json from the QCivilTools repos.

Run from the repo root:  python tools/build_plugins_xml.py
Needs Python 3.9+ and git. Takes the highest version of each plugin, read
from metadata.txt inside the ZIP. A test build newer than the approved one
is listed as well, marked experimental.

It also scans every public repo of the QCivilTools account. A repo holding
a QGIS plugin (a folder with metadata.txt and __init__.py, or a plugin ZIP)
that is not in the bundled list is written to discovered.json, which the
Plugin Manager reads to offer new plugins to its users, and is added to
plugins.xml if it has a ZIP.

Environment (all optional):
  GITHUB_TOKEN     token for the GitHub API (set by GitHub Actions)
  QCT_REPO_LIST    comma-separated repo names, instead of asking the API
  QCT_LOCAL_REPOS  folder holding local clones, used instead of cloning
"""
import configparser
import html
import json
import os
import pathlib
import re
import subprocess  # nosec B404
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIBRARY = ROOT / "qct_pluginmanager" / "qct_pluginmanager_library.json"
OWN_REPO = "QCivilTools-PluginManager"
OWNER = "QCivilTools"
DISCOVERED = ROOT / "discovered.json"
FIELDS = [("description", "description"), ("about", "about"),
          ("qgis_minimum_version", "qgisMinimumVersion"),
          ("qgis_maximum_version", "qgisMaximumVersion"),
          ("homepage", "homepage"), ("tracker", "tracker"),
          ("repository", "repository"), ("author_name", "author"),
          ("author_email", "email"), ("category", "category"),
          ("tags", "tags"), ("changelog", "changelog")]


def parse_metadata(text):
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    try:
        parser.read_string(text)
        return dict(parser["general"])
    except (configparser.Error, KeyError):
        return None


def read_zip(path, folder):
    """metadata.txt of the plugin in this ZIP, or None."""
    try:
        with zipfile.ZipFile(path) as archive:
            text = archive.read(f"{folder}/metadata.txt").decode("utf-8-sig")
    except (KeyError, zipfile.BadZipFile):
        return None
    return parse_metadata(text)


def zip_folders(path):
    """Plugin folders at the top of a ZIP (folder/metadata.txt + __init__.py)."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
    except zipfile.BadZipFile:
        return []
    return sorted({n.split("/")[0] for n in names if n.count("/") == 1
                   and n.endswith("/metadata.txt")
                   and n.split("/")[0] + "/__init__.py" in names})


def list_repos():
    """Public, non-archived repos of the QCivilTools account."""
    if os.environ.get("QCT_REPO_LIST"):
        return [r.strip() for r in os.environ["QCT_REPO_LIST"].split(",") if r.strip()]
    # QCivilTools may be an organisation or a personal account.
    for kind, query in (("orgs", "type=public"), ("users", "type=owner")):
        try:
            return _list_repos(f"https://api.github.com/{kind}/{OWNER}/repos?{query}")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
    raise OSError(f"no GitHub organisation or account called {OWNER}")


def _list_repos(base):
    repos, page = [], 1
    while True:
        request = urllib.request.Request(f"{base}&per_page=100&page={page}",
                                         headers={"Accept": "application/vnd.github+json"})
        if os.environ.get("GITHUB_TOKEN"):
            request.add_header("Authorization", "Bearer " + os.environ["GITHUB_TOKEN"])
        with urllib.request.urlopen(request, timeout=30) as reply:  # nosec B310
            batch = json.loads(reply.read().decode("utf-8"))
        repos += [r["name"] for r in batch if not r.get("archived") and not r.get("fork")
                  and not r.get("private")]
        if len(batch) < 100:
            return repos
        page += 1


def get_repo(name, tmp):
    """A local copy of a QCivilTools repo."""
    if name == OWN_REPO:
        return ROOT
    local = os.environ.get("QCT_LOCAL_REPOS")
    if local and (pathlib.Path(local) / name).is_dir():
        return pathlib.Path(local) / name
    repo_dir = pathlib.Path(tmp) / name
    if not repo_dir.is_dir():
        subprocess.run(["git", "clone", "-q", "--depth", "1",  # nosec B603 B607
                        f"https://github.com/{OWNER}/{name}", str(repo_dir)], check=True)
    return repo_dir


def find_plugin(repo_dir, repo):
    """(folder, metadata) of the QGIS plugin in a repo, or None.

    A plugin ZIP decides the folder name; otherwise the source folder does.
    A repo that is itself the plugin gets a folder name made from its name.
    """
    for path in sorted(repo_dir.rglob("*.zip"), reverse=True):
        for folder in zip_folders(path):
            meta = read_zip(path, folder)
            if meta and meta.get("name") and meta.get("version"):
                return folder, meta
    found = []
    for path in repo_dir.rglob("metadata.txt"):
        if ".git" in path.parts or not (path.parent / "__init__.py").is_file():
            continue
        meta = parse_metadata(path.read_text(encoding="utf-8-sig", errors="replace"))
        if meta and meta.get("name") and meta.get("version"):
            found.append((len(path.parts), path.parent, meta))
    if not found:
        return None
    _depth, folder, meta = min(found, key=lambda f: f[0])
    name = folder.name if folder != repo_dir else re.sub(r"\W+", "_", repo).lower()
    return name, meta


def purpose(meta):
    """Short 'what it does' text from the plugin's description."""
    text = re.sub(r"\s*Part of the QCivilTools suite\.?", "", meta.get("description", ""))
    text = re.split(r"(?<=\.)\s", text.strip())[0].rstrip(".")
    return text if len(text) <= 70 else text[:67].rsplit(" ", 1)[0] + "..."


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
    library = json.loads(LIBRARY.read_text(encoding="utf-8"))["plugins"]
    known = {e["repo"].lower() for e in library}
    items, discovered = [], []
    with tempfile.TemporaryDirectory() as tmp:
        entries = list(library)
        try:
            repos = list_repos()
        except OSError as e:
            print(f"WARNING: could not list the {OWNER} repos ({e}); no discovery")
            repos = []
        for repo in repos:
            if repo.lower() in known:
                continue
            try:
                plugin = find_plugin(get_repo(repo, tmp), repo)
            except subprocess.CalledProcessError:
                print(f"WARNING: could not read {repo}; skipped")
                continue
            if not plugin:
                continue
            folder, meta = plugin
            entry = {"owner": OWNER, "repo": repo, "folder": folder,
                     "name": meta["name"], "purpose": purpose(meta)}
            discovered.append(entry)
            entries.append(entry)
            print(f"DISCOVERED {meta['name']} ({repo}, folder {folder})")
        for entry in entries:
            repo_dir = get_repo(entry["repo"], tmp)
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
    discovered.sort(key=lambda e: e["name"].lower())
    DISCOVERED.write_text(json.dumps({"plugins": discovered}, indent=2) + "\n",
                          encoding="utf-8")


if __name__ == "__main__":
    main()
