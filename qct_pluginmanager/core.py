"""
core.py

QCivilTools GitHub Plugin Manager logic, no widgets: find the newest build of each
plugin on GitHub, compare it with the installed metadata.txt, and
install it safely (validate, stage, swap, reload, roll back).
"""
import configparser
import importlib
import json
import os
import re
import shutil
import sys
import traceback
import uuid
import zipfile
from urllib.parse import quote, urljoin, urlparse

import qgis.utils
from qgis.core import Qgis, QgsApplication, QgsNetworkAccessManager, QgsSettings
from qgis.PyQt.QtCore import QEventLoop, QUrl, QXmlStreamReader
from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest

PLUGIN_DIR = os.path.dirname(__file__)
SELF_FOLDER = "qct_pluginmanager"
LIBRARY_FILENAME = "qct_pluginmanager_library.json"
SETTINGS = "qct_pluginmanager/"
AUTH_SETTING = "qct_pluginmanager/github"
API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
FEED_URL = RAW + "/QCivilTools/QCivilTools-PluginManager/HEAD/plugins.xml"
DISCOVERED_URL = RAW + "/QCivilTools/QCivilTools-PluginManager/HEAD/discovered.json"
QCT_OWNER = "QCivilTools"
TRUSTED_DOMAINS = ("github.com", "githubusercontent.com")
MAX_REDIRECTS = 5
MAX_UNPACKED_BYTES = 500 * 1024 * 1024
ZIP_VERSION = re.compile(r"(\d+)[._](\d+)[._](\d+)\.zip$", re.IGNORECASE)
TEXT_VERSION = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")


class ManagerError(Exception):
    """A problem to show to the user as it is."""


class NotFound(ManagerError):
    """HTTP 404."""


# ---------------------------------------------------------------- versions

def parse_version(text):
    """'v1.2.3' -> (1, 2, 3); None when there is no version."""
    match = TEXT_VERSION.search(text or "")
    return tuple(int(g or 0) for g in match.groups()) if match else None


def version_text(version):
    return ".".join(str(n) for n in version) if version else ""


def parse_metadata(text):
    """Return the [general] section of a metadata.txt as a dict."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    try:
        parser.read_string(text.lstrip("﻿"))
        return dict(parser["general"])
    except (configparser.Error, KeyError) as e:
        raise ManagerError(f"metadata.txt cannot be read: {e}") from e


def is_test_build(version, metadata=None):
    """QCT rule: C above 0 is a test build; so is experimental=True."""
    flag = (metadata or {}).get("experimental", "").strip().lower()
    return version[2] > 0 or flag in ("true", "yes", "1")


def is_compatible(metadata, qgis_int=None):
    """Check qgisMinimumVersion / qgisMaximumVersion like QGIS does."""
    current = (qgis_int or Qgis.QGIS_VERSION_INT) // 100
    low = parse_version(metadata.get("qgisMinimumVersion")) or (3, 0, 0)
    high = parse_version(metadata.get("qgisMaximumVersion")) or (low[0], 99, 0)
    return low[0] * 100 + low[1] <= current <= high[0] * 100 + high[1]


# ----------------------------------------------------------- list of repos

def bundled_library():
    """The QCivilTools plugins listed in the manager itself."""
    with open(os.path.join(PLUGIN_DIR, LIBRARY_FILENAME), encoding="utf-8") as f:
        return json.load(f)["plugins"]


def qct_library():
    """Bundled QCivilTools plugins plus new ones the user chose to add."""
    entries = bundled_library()
    known = {e["repo"].lower() for e in entries}
    for entry in _stored(SETTINGS + "qct_added"):
        if entry["repo"].lower() not in known:
            entries.append(dict(entry, discovered=True))
            known.add(entry["repo"].lower())
    return entries


# ------------------------------------------------- new QCivilTools plugins

def _stored(key):
    try:
        value = json.loads(QgsSettings().value(key, "[]"))
    except (TypeError, ValueError):
        return []
    return [e for e in value if isinstance(e, dict) and _valid_entry(e)]


def _store(key, entries):
    QgsSettings().setValue(key, json.dumps(entries))


def _valid_entry(entry):
    """Only plugins of the QCivilTools account, with safe names."""
    return (entry.get("owner") == QCT_OWNER
            and re.fullmatch(r"[\w.-]+", str(entry.get("repo", "")))
            and re.fullmatch(r"\w[\w.-]*", str(entry.get("folder", "")))
            and isinstance(entry.get("name"), str) and entry["name"].strip())


def load_discovered():
    """QCivilTools plugins found on GitHub: one plain download, no API."""
    try:
        data = json.loads(fetch(DISCOVERED_URL).decode("utf-8"))
    except (ValueError, AttributeError) as e:
        raise ManagerError(f"List of new plugins cannot be read: {e}") from e
    keys = ("owner", "repo", "folder", "name", "purpose")
    return [{k: str(e.get(k, "")) for k in keys}
            for e in data.get("plugins", []) if isinstance(e, dict) and _valid_entry(e)]


def new_discoveries(found):
    """Found plugins that are neither listed nor turned down before."""
    seen = {e["repo"].lower() for e in qct_library()}
    seen |= {e["repo"].lower() for e in _stored(SETTINGS + "qct_dismissed")}
    return [e for e in found if e["repo"].lower() not in seen]


def add_discovered(entries):
    _store(SETTINGS + "qct_added", _stored(SETTINGS + "qct_added") + list(entries))
    names = {e["repo"].lower() for e in entries}
    _store(SETTINGS + "qct_dismissed", [e for e in _stored(SETTINGS + "qct_dismissed")
                                        if e["repo"].lower() not in names])


def dismiss_discovered(entries):
    _store(SETTINGS + "qct_dismissed", _stored(SETTINGS + "qct_dismissed") + list(entries))


def third_party_library():
    """Other GitHub repos the user added (kept in QGIS settings)."""
    entries = []
    for item in user_repos():
        owner, repo = item.split("/")
        entries.append({"owner": owner, "repo": repo, "folder": "", "name": repo,
                        "purpose": "", "user": True})
    return entries


def user_repos():
    try:
        return json.loads(QgsSettings().value(SETTINGS + "repos", "[]"))
    except (TypeError, ValueError):
        return []


def add_user_repo(text):
    """Add 'owner/repo' or a github.com link."""
    text = re.sub(r"^https://github\.com/", "", text.strip())
    text = re.sub(r"(\.git)?/?$", "", text)
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", text):
        raise ManagerError("Enter owner/repo or a https://github.com/ link.")
    if text.lower().startswith("qciviltools/"):
        repo = text.split("/")[1].lower()
        later = [e for e in _stored(SETTINGS + "qct_dismissed") if e["repo"].lower() == repo]
        if later:
            add_discovered(later)
            return "qct"
        raise ManagerError("QCivilTools plugins are listed in the QCivilTools tab.")
    if text.lower() in {r.lower() for r in user_repos()}:
        raise ManagerError(f"{text} is already in the list.")
    QgsSettings().setValue(SETTINGS + "repos", json.dumps(user_repos() + [text]))


def remove_user_repo(entry):
    name = f"{entry['owner']}/{entry['repo']}"
    QgsSettings().setValue(
        SETTINGS + "repos", json.dumps([r for r in user_repos() if r != name]))


# ------------------------------------------------------------------- token

def load_token():
    """Read the token from the encrypted QGIS authentication database."""
    if not QgsSettings().value(SETTINGS + "has_token", False, type=bool):
        return ""
    return QgsApplication.authManager().authSetting(AUTH_SETTING, "", True) or ""


def save_token(token):
    manager = QgsApplication.authManager()
    if token:
        if manager.isDisabled() or not manager.storeAuthSetting(AUTH_SETTING, token, True):
            raise ManagerError("QGIS could not store the token (authentication "
                               "database disabled or master password not given).")
    else:
        manager.removeAuthSetting(AUTH_SETTING)
    QgsSettings().setValue(SETTINGS + "has_token", bool(token))


# ----------------------------------------------------------------- network

def _send(url, headers):
    """One GET without redirects: (status, headers, body)."""
    request = QNetworkRequest(QUrl.fromEncoded(url.encode("ascii")))
    request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                         QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
    request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute,
                         QNetworkRequest.CacheLoadControl.AlwaysNetwork)
    request.setAttribute(QNetworkRequest.Attribute.CacheSaveControlAttribute, False)
    for key, value in headers.items():
        request.setRawHeader(key.encode(), value.encode())
    reply = QgsNetworkAccessManager.instance().get(request)
    loop = QEventLoop()
    reply.finished.connect(loop.quit)
    if not reply.isFinished():
        loop.exec()
    status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
    failed = reply.error() != QNetworkReply.NetworkError.NoError
    error = reply.errorString()
    received = {bytes(k).decode("latin-1").lower(): bytes(v).decode("latin-1")
                for k, v in reply.rawHeaderPairs()}
    body = bytes(reply.readAll())
    reply.deleteLater()
    if status is None or (failed and int(status) < 300):
        if "ssl" in error.lower() or "certificate" in error.lower():
            host = urlparse(url).hostname
            raise ManagerError(f"Your PC does not trust the security certificate of {host}"
                               f" ({error}). Open https://{host} once in Edge or Chrome, "
                               "then try again.")
        raise ManagerError(f"Network error: {error}")
    return int(status), received, body


def fetch(url, token=None, accept=""):
    """GET over HTTPS from GitHub only. The token goes to the API host only."""
    for _ in range(MAX_REDIRECTS):
        parts = urlparse(url)
        host = parts.hostname or ""
        if parts.scheme != "https" or not any(
                host == d or host.endswith("." + d) for d in TRUSTED_DOMAINS):
            raise ManagerError(f"Refused address (not HTTPS on GitHub): {url}")
        headers = {}
        if host == "api.github.com":
            headers["Accept"] = accept or "application/vnd.github+json"
            if token:
                headers["Authorization"] = "Bearer " + token
        status, received, body = _send(url, headers)
        if status in (301, 302, 303, 307, 308) and received.get("location"):
            url = urljoin(url, received["location"])
            continue
        if status == 200:
            return body
        if status == 401:
            raise ManagerError("GitHub rejected the token. Set a new one or clear it.")
        if status == 404:
            raise NotFound("Not found on GitHub (or private).")
        if status == 429 or (status == 403 and received.get("x-ratelimit-remaining") == "0"):
            raise ManagerError("GitHub hourly limit reached. Try again within an "
                               "hour, or set a GitHub token.")
        raise ManagerError(f"GitHub answered HTTP {status}.")
    raise ManagerError("Too many redirects.")


def fetch_json(url, token=None):
    try:
        return json.loads(fetch(url, token).decode("utf-8"))
    except ValueError as e:
        raise ManagerError(f"Unexpected answer from GitHub: {e}") from e


# ------------------------------------------------------ find newest build

def _file_url(entry, path, token):
    """Address of one file on the default branch."""
    base = f"{entry['owner']}/{entry['repo']}"
    if token:
        return f"{API}/repos/{base}/contents/{quote(path)}"
    return f"{RAW}/{base}/HEAD/{quote(path)}"


def _source_build(entry, metadata, token):
    """Build made from the repo's source code, as a list of 0 or 1."""
    version = parse_version(metadata.get("version"))
    if not version:
        return []
    base = f"{entry['owner']}/{entry['repo']}"
    url = (f"{API}/repos/{base}/zipball" if token
           else f"https://codeload.github.com/{base}/zip/HEAD")
    return [{"version": version, "rank": 1, "source": "source code", "url": url,
             "test": is_test_build(version, metadata), "notes": ""}]


def parse_feed(data):
    """plugins.xml -> {plugin folder: [build, ...]}."""
    feed = {}
    reader = QXmlStreamReader(data)
    reader.readNextStartElement()
    while reader.readNextStartElement():
        item = {}
        while reader.readNextStartElement():
            item[str(reader.name())] = reader.readElementText()
        version = parse_version(item.get("version"))
        if version and item.get("download_url"):
            metadata = {"version": item["version"],
                        "changelog": item.get("changelog", ""),
                        "experimental": item.get("experimental", ""),
                        "qgisMinimumVersion": item.get("qgis_minimum_version"),
                        "qgisMaximumVersion": item.get("qgis_maximum_version")}
            feed.setdefault(item.get("file_name", "").partition(".")[0], []).append({
                "version": version, "rank": 2, "source": "plugins.xml", "notes": "",
                "test": is_test_build(version, metadata),
                "url": item["download_url"], "metadata": metadata})
    if reader.hasError() or not feed:
        raise ManagerError("plugins.xml on GitHub cannot be read.")
    return feed


def load_feed():
    """Fetch plugins.xml: one plain download, no GitHub API limit."""
    return parse_feed(fetch(FEED_URL))


def feed_builds(entry, feed):
    """Like find_builds, but from plugins.xml and the repo's metadata.txt."""
    builds, metadata = list(feed.get(entry["folder"], [])), {}
    path = entry["folder"] + "/metadata.txt"
    try:
        metadata = parse_metadata(
            fetch(_file_url(entry, path, None)).decode("utf-8", "replace"))
    except NotFound:
        if not builds:
            raise
    source = _source_build(entry, metadata, None)
    builds += source + _repo_zips_if_behind(entry, builds, source)
    builds.sort(key=lambda b: (b["version"], b["rank"]), reverse=True)
    return builds, metadata


def _repo_zips_if_behind(entry, builds, source):
    """ZIPs stored in the repo, when plugins.xml has not caught up yet.

    Uses one GitHub API request, only in that case. These ZIPs download
    from raw.githubusercontent.com, like plugins.xml; the source-code ZIP
    comes from codeload.github.com, which some PCs do not trust.
    """
    if not source or any(b["version"] >= source[0]["version"] for b in builds):
        return []
    base = f"{API}/repos/{entry['owner']}/{entry['repo']}"
    try:
        tree = fetch_json(f"{base}/git/trees/HEAD?recursive=1")
    except ManagerError:
        return []
    found = []
    for item in tree.get("tree", []):
        match = ZIP_VERSION.search(item.get("path", ""))
        if item.get("type") == "blob" and match:
            version = tuple(int(n) for n in match.groups())
            found.append({"version": version, "rank": 2, "source": "ZIP in repo",
                          "test": is_test_build(version), "notes": "",
                          "url": _file_url(entry, item["path"], None)})
    return found


def _release_builds(entry, releases, token):
    builds = []
    for release in releases:
        zips = [a for a in release.get("assets", [])
                if a["name"].lower().endswith(".zip")]
        named = [a for a in zips if ZIP_VERSION.search(a["name"])]
        tag = parse_version(release.get("tag_name"))
        if release.get("draft"):
            continue
        for asset in named or (zips if len(zips) == 1 and tag else []):
            match = ZIP_VERSION.search(asset["name"])
            version = tuple(int(n) for n in match.groups()) if match else tag
            builds.append({
                "version": version, "rank": 3, "source": "release",
                "test": is_test_build(version) or bool(release.get("prerelease")),
                "prerelease": bool(release.get("prerelease")),
                "url": asset["url"] if token else asset["browser_download_url"],
                "notes": release.get("body") or ""})
    return builds


def _source_path(entry, paths):
    """Path of the plugin's metadata.txt in the repo, or None."""
    found = [p for p in paths if p.split("/")[-1] == "metadata.txt"
             and p[:-len("metadata.txt")] + "__init__.py" in paths]
    for path in found:
        if entry["folder"] and path.split("/")[-2:-1] == [entry["folder"]]:
            return path
    if entry["folder"]:
        return "metadata.txt" if "metadata.txt" in found else None
    return found[0] if len(found) == 1 else None


def find_builds(entry, token=None):
    """Return (builds, metadata) for one repo, newest build first."""
    base = f"{API}/repos/{entry['owner']}/{entry['repo']}"
    tree = fetch_json(f"{base}/git/trees/HEAD?recursive=1", token)
    paths = {i["path"] for i in tree.get("tree", []) if i.get("type") == "blob"}
    builds = _release_builds(
        entry, fetch_json(f"{base}/releases?per_page=10", token), token)
    for path in paths:
        match = ZIP_VERSION.search(path)
        if match:
            version = tuple(int(n) for n in match.groups())
            builds.append({"version": version, "rank": 2, "source": "ZIP in repo",
                           "test": is_test_build(version), "notes": "",
                           "url": _file_url(entry, path, token)})
    metadata = {}
    meta_path = _source_path(entry, paths)
    if meta_path:
        raw = fetch(_file_url(entry, meta_path, token), token,
                    "application/vnd.github.raw+json")
        metadata = parse_metadata(raw.decode("utf-8", "replace"))
        builds += _source_build(entry, metadata, token)
    builds.sort(key=lambda b: (b["version"], b["rank"]), reverse=True)
    return builds, metadata


def check_plugin(entry, feed, token=None):
    """Look up one plugin on GitHub; never raises ManagerError.

    The API (60 requests an hour without a token) is used only with a
    token, or for repos the user added.
    """
    row = {"entry": entry, "name": entry["name"], "folder": entry["folder"],
           "installed": None, "latest": None, "build": None, "notes": "",
           "status": "", "action": "", "builds": [], "metadata": {}, "error": ""}
    try:
        if token or entry.get("user"):
            row["builds"], row["metadata"] = find_builds(entry, token)
        else:
            row["builds"], row["metadata"] = feed_builds(entry, feed)
    except ManagerError as e:
        row["error"] = str(e)
    for build in row["builds"]:
        # Published before the A.B.0 rule, so not a test build.
        if version_text(build["version"]) == entry.get("released"):
            build["test"] = False
    if entry.get("user"):
        # The A.B.C test-build rule is QCT's own. For other authors only a
        # GitHub pre-release or experimental=True counts as a test build.
        flag = row["metadata"].get("experimental", "").strip().lower()
        for build in row["builds"]:
            build["test"] = build.get("prerelease", False) or (
                build["rank"] == 1 and flag in ("true", "yes", "1"))
    metadata = row["metadata"]
    if entry.get("user") and metadata:
        row["name"] = metadata.get("name", row["name"])
    if not row["folder"]:
        row["folder"] = QgsSettings().value(
            f"{SETTINGS}folders/{entry['owner']}_{entry['repo']}", "") or ""
    return row


def compare(row, include_tests=False):
    """Fill in latest, status and action. No network, so it is free to repeat."""
    builds, metadata = row["builds"], row["metadata"]
    row.update(build=None, latest=None, notes="", action="", status=row["error"],
               installed=installed_version(row["folder"]))
    if row["error"]:
        return row
    usable = [b for b in builds if include_tests or not b["test"]]
    if not usable:
        row["status"] = ("Test builds only" if builds
                         else "No plugin ZIP with a version in its name")
        return row
    build = usable[0]
    row["build"], row["latest"] = build, build["version"]
    # The repo's metadata.txt speaks for this build only if versions match;
    # otherwise the ZIP's own metadata.txt is checked after the download.
    same = parse_version(metadata.get("version")) == build["version"]
    own = build.get("metadata") or (metadata if same else {})
    # One paragraph per version, without the line breaks of metadata.txt.
    changelog = re.sub(r"\s*\n\s*(?!v?\d+\.\d+(\.\d+)?\s*[-:])", " ",
                       (own or metadata).get("changelog", "").strip())
    changelog = re.sub(r"\s*\n\s*", "\n\n", changelog)
    notes = [build["notes"].strip(), changelog]
    row["notes"] = "\n\n".join(n for n in notes if n)
    if own and not is_compatible(own):
        row["status"] = "Not for this QGIS version"
    elif row["installed"] is None:
        row["status"], row["action"] = "Not installed", "Install"
    elif row["installed"] < build["version"]:
        row["status"], row["action"] = "Update available", "Update"
    elif row["installed"] == build["version"]:
        row["status"], row["action"] = "Up to date", "Reinstall"
    else:
        row["status"] = "Installed is newer"
    return row


# --------------------------------------------------------- installed copies

def plugins_dir():
    """The user's python/plugins folder (the name changed in QGIS 4)."""
    path = (getattr(qgis.utils, "HOME_PLUGIN_PATH", None)
            or getattr(qgis.utils, "home_plugin_path", None))
    return os.path.normpath(path)


def backup_dir():
    """Next to python/plugins, so a backup is never loaded as a plugin."""
    return os.path.join(os.path.dirname(plugins_dir()), "qct_plugin_backups")


def read_installed(folder):
    path = os.path.join(plugins_dir(), folder, "metadata.txt")
    if not folder or not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        try:
            return parse_metadata(f.read())
        except ManagerError:
            return {}


def installed_version(folder):
    metadata = read_installed(folder)
    if metadata is None:
        return None
    return parse_version(metadata.get("version")) or (0, 0, 0)


def find_duplicates(rows):
    """Copies to remove: the same plugin in another folder (old builds had
    versioned folders), or an old plugin that a QCT plugin replaces.
    Returns (installed name, folder, name of the plugin that supersedes it)."""
    wanted = {}
    for row in rows:
        if row["folder"]:
            wanted[row["name"]] = (row["folder"], row["name"])
            for old in row["entry"].get("replaces", []):
                wanted[old] = ("", row["name"])
    found = []
    if not os.path.isdir(plugins_dir()):
        return found
    for folder in sorted(os.listdir(plugins_dir())):
        name = (read_installed(folder) or {}).get("name")
        if name in wanted and folder.lower() != wanted[name][0].lower():
            found.append((name, folder, wanted[name][1]))
    return found


# ----------------------------------------------------------------- install

def _unpack(zip_path, target, folder):
    """Validate the ZIP and unpack only the plugin folder. Returns its name."""
    try:
        with zipfile.ZipFile(zip_path) as archive:
            infos = [i for i in archive.infolist() if not i.is_dir()]
            names = {i.filename for i in infos}
            if sum(i.file_size for i in infos) > MAX_UNPACKED_BYTES:
                raise ManagerError("ZIP is too large.")
            roots = [n[:-len("metadata.txt")] for n in names
                     if n.endswith("/metadata.txt")
                     and n[:-len("metadata.txt")] + "__init__.py" in names]
            matching = [r for r in roots if r.split("/")[-2] == folder]
            if folder and not matching:
                # GitHub source ZIP of a repo that is itself the plugin:
                # its only top folder is repo-main, which is renamed.
                matching = [r for r in roots if r.count("/") == 1
                            and re.search(r"-(HEAD|main|master|[0-9a-f]{7,40})/$", r)]
            chosen = matching if folder else roots
            if len(chosen) != 1:
                raise ManagerError(
                    f"ZIP does not contain the plugin folder {folder or ''}".strip() + ".")
            root = chosen[0]
            # A source ZIP's top folder is "<repo>-main"; drop the suffix.
            folder = folder or re.sub(r"-(HEAD|main|master|[0-9a-f]{7,40})$", "",
                                      root.split("/")[-2])
            if not re.fullmatch(r"\w[\w.-]*", folder):
                raise ManagerError(f"Bad plugin folder name: {folder}")
            base = os.path.realpath(os.path.join(target, folder))
            for info in infos:
                if not info.filename.startswith(root):
                    continue
                relative = info.filename[len(root):]
                path = os.path.realpath(os.path.join(base, relative))
                if not path.startswith(base + os.sep):
                    raise ManagerError(f"Unsafe path in ZIP: {info.filename}")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with archive.open(info) as src, open(path, "wb") as dst:
                    shutil.copyfileobj(src, dst)
    except (zipfile.BadZipFile, OSError, RuntimeError) as e:
        raise ManagerError(f"ZIP cannot be unpacked: {e}") from e
    return folder


def _forget_modules(folder):
    """Drop every cached module of a plugin, so Python reads the new files.

    QGIS only drops modules it tracked. An empty namespace module, left by
    a failed import, would otherwise block the plugin until a restart.
    """
    for name in [m for m in sys.modules if m == folder or m.startswith(folder + ".")]:
        del sys.modules[name]
    importlib.invalidate_caches()


def _start(folder):
    """Load and start a plugin. Returns "" or the reason it failed.

    Only the outcome counts, not what the QGIS functions return: plugins
    such as QPIP replace loadPlugin with one that also starts the plugin,
    and startPlugin then returns False for "already running".
    """
    reasons = []
    show = qgis.utils.showException

    def record(kind, value, tb, *args, **kwargs):
        frames = traceback.extract_tb(tb)
        where = (f" ({os.path.basename(frames[-1].filename)} line {frames[-1].lineno})"
                 if frames else "")
        reasons.append(f"{kind.__name__}: {value}{where}")
        show(kind, value, tb, *args, **kwargs)

    _forget_modules(folder)
    qgis.utils.updateAvailablePlugins()
    qgis.utils.showException = record
    try:
        loaded = qgis.utils.loadPlugin(folder)
        started = None
        if folder not in qgis.utils.active_plugins and not reasons:
            started = qgis.utils.startPlugin(folder)
    finally:
        qgis.utils.showException = show
    if folder in qgis.utils.active_plugins:
        return ""
    detail = (f"QGIS gave no reason (load={loaded}, start={started}, "
              f"imported={folder in sys.modules}, "
              f"loader={getattr(qgis.utils.loadPlugin, '__module__', '?')})")
    _forget_modules(folder)
    return reasons[-1] if reasons else detail


def _swap(staged, target, backup):
    """Move the old copy to backup and the new one into place, or undo."""
    had_old = os.path.isdir(target)
    if had_old:
        os.makedirs(os.path.dirname(backup), exist_ok=True)
        if os.path.isdir(backup):
            shutil.rmtree(backup)
        os.rename(target, backup)
    try:
        os.rename(staged, target)
    except OSError:
        if had_old:
            os.rename(backup, target)
        raise
    return had_old


def install(row, token=None):
    """Download, check, swap and reload one plugin. Returns a message."""
    entry, build = row["entry"], row["build"]
    api_accept = ("application/vnd.github.raw+json" if "/contents/" in build["url"]
                  else "application/octet-stream" if "/releases/assets/" in build["url"]
                  else "")
    data = fetch(build["url"], token, api_accept)
    os.makedirs(plugins_dir(), exist_ok=True)
    # Staging is on the same drive as the plugins, so the swap is a rename.
    # Not tempfile.mkdtemp: on Windows (Python 3.12.4+) it restricts access to
    # the folder, and the plugin would keep those permissions after the move.
    staging = os.path.join(os.path.dirname(plugins_dir()), f"qct_staging_{uuid.uuid4().hex}")
    os.makedirs(staging)
    try:
        zip_path = os.path.join(staging, "download.zip")
        with open(zip_path, "wb") as f:
            f.write(data)
        folder = _unpack(zip_path, os.path.join(staging, "new"), row["folder"])
        return _install_staged(os.path.join(staging, "new", folder), folder, entry, build)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _install_staged(staged, folder, entry, build):
    with open(os.path.join(staged, "metadata.txt"), encoding="utf-8",
              errors="replace") as f:
        metadata = parse_metadata(f.read())
    if parse_version(metadata.get("version")) != build["version"]:
        raise ManagerError(f"Download is labelled {version_text(build['version'])} but "
                           f"contains {metadata.get('version')}. Nothing was changed.")
    if not is_compatible(metadata):
        raise ManagerError("This build does not support your QGIS version. "
                           "Nothing was changed.")
    target = os.path.join(plugins_dir(), folder)
    if (os.path.realpath(target) != os.path.join(os.path.realpath(plugins_dir()), folder)
            or os.path.exists(os.path.join(target, ".git"))):
        raise ManagerError("Installed folder is a link or a git checkout. "
                           "Nothing was changed.")

    is_self = folder == SELF_FOLDER
    was_active = folder in qgis.utils.active_plugins
    if was_active and not is_self:
        qgis.utils.unloadPlugin(folder)
        if folder in qgis.utils.active_plugins:
            raise ManagerError("QGIS could not unload the plugin. Nothing was changed.")
    backup = os.path.join(backup_dir(), folder)
    try:
        had_old = _swap(staged, target, backup)
    except OSError as e:
        if was_active and not is_self:
            _start(folder)
        raise ManagerError(f"Files are in use, old version kept: {e}") from e

    if entry.get("user"):
        QgsSettings().setValue(
            f"{SETTINGS}folders/{entry['owner']}_{entry['repo']}", folder)
    done = f"{version_text(build['version'])} installed"
    if is_self:
        return done + ". Restart QGIS to use it."
    if had_old and not was_active:
        qgis.utils.updateAvailablePlugins()
        return done + " (plugin is switched off in QGIS)."
    problem = _start(folder)
    if not problem:
        QgsSettings().setValue("PythonPlugins/" + folder, True)
        return done + "."
    if not had_old:
        raise ManagerError(f"{done}, but it failed to start. {problem}")
    qgis.utils.unloadPlugin(folder)
    try:
        shutil.rmtree(target)
        os.rename(backup, target)
    except OSError as e:
        raise ManagerError(f"New version failed to start and the old one could not "
                           f"be put back: {e}. Old copy: {backup}") from e
    still_off = _start(folder)
    raise ManagerError(
        f"New version failed to start. {problem}. Old version put back"
        + (f", but it needs a QGIS restart. {still_off}" if still_off else "."))
