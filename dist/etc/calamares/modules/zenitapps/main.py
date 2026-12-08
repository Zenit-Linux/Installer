#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Zenit Linux – moduł Calamares „zenitapps”.
#
# Uruchamiany PO zenitdesktopjob (repozytoria i DNS w chroocie są gotowe). Dla każdej aplikacji z katalogu "apps":
#   1. pakiet rpm z repozytoriów (pierwszy zainstalowalny z listy "packages"; "install_all": wszystkie z listy),
#   2. gdy brak — Flatpak z Flathub ("flatpak"),
#   3. Monitorix: pakiet, a gdy go nie ma — tarball z monitorix.org (zgodnie z https://www.monitorix.org/doc-opensuse.html).
# Przed aplikacjami: Flatpak i Snap (od Canonical) — doinstalowywane, jeśli ich nie ma w systemie docelowym (ensure_package_managers).
# Błąd pojedynczej aplikacji NIE przerywa instalacji systemu (ostrzeżenie w logu; lista wyników: /etc/zenit/apps).
# Potem: zdejmuje blokadę Firefoksa i usuwa go, jeśli mimo blokady trafił do systemu, i ustawia domyślne aplikacje:
#   /etc/xdg/mimeapps.list, /etc/xdg/kdeglobals (BrowserApplication/TerminalApplication), /etc/xdg/xdg-terminals.list,
#   /etc/profile.d/zenit-defaults.sh (BROWSER, TERMINAL).
# execute(root) nie zależy od Calamaresa (testy: tests/test_bridge.zsharp).

import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request

try:
    import libcalamares
except ImportError:          # testy poza Calamaresem
    libcalamares = None

HERE = os.path.dirname(os.path.abspath(__file__))
CATALOGUE = os.path.join(HERE, "..", "zenitdesktopjob", "desktops.json")
ZYPPER_OK = (0, 100, 101, 102, 103, 106)
ZYPPER = ["zypper", "--non-interactive", "--gpg-auto-import-keys"]
FLATHUB = "https://dl.flathub.org/repo/flathub.flatpakrepo"
APP_DIRS = ["/usr/share/applications", "/usr/local/share/applications", "/var/lib/flatpak/exports/share/applications"]


def _t(s):
    return s


def pretty_name():
    return _t("Aplikacje domyślne")


def _log(level, msg):
    if libcalamares is not None:
        getattr(libcalamares.utils, level)("zenitapps: " + msg)


def chroot_rc(root, cmd):
    try:
        return subprocess.call(["chroot", root] + list(cmd), stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    except OSError as e:
        _log("warning", "chroot %s: %s" % (" ".join(cmd), e))
        return 127


def uses_zenitd(root):
    return os.path.isfile(root + "/usr/lib/zenit/zenitd") and os.path.isfile(root + "/usr/bin/zenitctl")


def enable_unit(root, unit):
    name = unit if "." in unit else unit + ".service"
    if uses_zenitd(root):
        return chroot_rc(root, ["/usr/bin/zenitctl", "enable", name]) == 0
    return chroot_rc(root, ["systemctl", "enable", name]) == 0


def rpm_installed(root, pkg):
    return chroot_rc(root, ["rpm", "-q", pkg]) == 0


def zypper_install(root, pkgs):
    return chroot_rc(root, ZYPPER + ["install", "--no-recommends", "--auto-agree-with-licenses"] + list(pkgs)) in ZYPPER_OK


def zypper_install_each(root, pkgs):
    """Wszystkie naraz; gdy się nie uda — po jednym (jedna brakująca nazwa nie psuje reszty). Zwraca listę zainstalowanych."""
    if zypper_install(root, pkgs):
        return list(pkgs)
    return [p for p in pkgs if zypper_install(root, [p])]


SNAP_REPO_BASE = "https://download.opensuse.org/repositories/system:/snappy/"


def read_os_release(root):
    """/etc/os-release docelowego systemu → słownik (ID, VERSION_ID…)."""
    out = {}
    try:
        with open(root + "/etc/os-release", encoding="utf-8", errors="replace") as f:
            for raw in f:
                ln = raw.strip()
                if "=" in ln and not ln.startswith("#"):
                    k, v = ln.split("=", 1)
                    out[k] = v.strip().strip('"')
    except OSError:
        pass
    return out


def snap_repo_url(root):
    """Adres repozytorium system:snappy dla bazy docelowego systemu (Tumbleweed / Slowroll / Leap) albo None."""
    osr = read_os_release(root)
    oid = osr.get("ID", "")
    if "tumbleweed" in oid:
        return SNAP_REPO_BASE + "openSUSE_Tumbleweed"
    if "slowroll" in oid:
        return SNAP_REPO_BASE + "openSUSE_Slowroll"
    if "leap" in oid and osr.get("VERSION_ID"):
        return SNAP_REPO_BASE + "openSUSE_Leap_" + osr["VERSION_ID"]
    return None


def ensure_flatpak(root):
    """Flatpak w systemie docelowym: pakiet (jeśli go nie ma) + zdalne repozytorium Flathub. Zwraca opis albo None."""
    if not os.path.isfile(root + "/usr/bin/flatpak") and not rpm_installed(root, "flatpak"):
        if not zypper_install(root, ["flatpak"]):
            _log("warning", "nie udało się zainstalować flatpak")
            return None
    if not os.path.isfile(root + "/usr/bin/flatpak"):
        return None
    chroot_rc(root, ["flatpak", "remote-add", "--system", "--if-not-exists", "flathub", FLATHUB])
    return "rpm:flatpak"


def ensure_snap(root):
    """Snap (snapd od Canonical): pakiet z repozytoriów, a gdy go tam nie ma — z repozytorium system:snappy dla danej bazy.
    Włącza usługi (snapd.socket/service/apparmor — tylko tam, gdzie jest init, który je zna) i dowiązanie /snap
    (snapy w trybie classic). Zwraca opis albo None. Błąd nie przerywa instalacji systemu."""
    have = rpm_installed(root, "snapd")
    if not have:
        have = zypper_install(root, ["snapd"]) and rpm_installed(root, "snapd")
    if not have:
        url = snap_repo_url(root)
        if url:
            chroot_rc(root, ZYPPER + ["addrepo", "--refresh", "--check", url, "snappy"])
            chroot_rc(root, ZYPPER + ["refresh", "snappy"])
            have = zypper_install(root, ["snapd"]) and rpm_installed(root, "snapd")
    if not have:
        _log("warning", "nie udało się zainstalować snapd (ani z repozytoriów bazy, ani z system:snappy)")
        return None
    for unit in ("snapd.socket", "snapd.service", "snapd.apparmor.service"):
        if not enable_unit(root, unit):
            _log("warning", "nie udało się włączyć %s (snapd wymaga systemd — przy init=zenitd może nie działać)" % unit)
    snapdir = root + "/var/lib/snapd/snap"
    os.makedirs(snapdir, exist_ok=True)
    if not os.path.lexists(root + "/snap"):
        try:
            os.symlink("/var/lib/snapd/snap", root + "/snap")
        except OSError as e:
            _log("warning", "dowiązanie /snap: %s" % e)
    return "rpm:snapd"


def ensure_package_managers(root):
    """Flatpak + Snap w zainstalowanym systemie, jeśli ich nie ma. Zwraca {'flatpak': opis|'brak', 'snap': opis|'brak'}."""
    return {"flatpak": ensure_flatpak(root) or "brak", "snap": ensure_snap(root) or "brak"}


def install_flatpak(root, app_id):
    if not app_id or not os.path.isfile(root + "/usr/bin/flatpak"):
        return False
    chroot_rc(root, ["flatpak", "remote-add", "--system", "--if-not-exists", "flathub", FLATHUB])
    return chroot_rc(root, ["flatpak", "install", "--system", "-y", "--noninteractive", "flathub", app_id]) == 0


def latest_monitorix_version(page, fallback):
    try:
        with urllib.request.urlopen(page, timeout=20) as r:
            m = re.search(r"monitorix-(\d+\.\d+\.\d+)\.tar\.gz", r.read().decode("utf-8", "replace"))
            if m:
                return m.group(1)
    except Exception as e:                      # brak sieci/DNS: wersja zapasowa
        _log("warning", "monitorix: nie można odczytać wersji z %s (%s) — używam %s" % (page, e, fallback))
    return fallback


def install_tarball(root, app):
    """Monitorix ze źródeł wg dokumentacji projektu: wymagane moduły Perla + rrdtool, potem `make install-systemd-all`."""
    t = app["tarball"]
    zypper_install_each(root, t.get("requires", []))
    ver = latest_monitorix_version(t["page"], t["fallback_version"])
    url = t["url"].format(version=ver)
    work = tempfile.mkdtemp(prefix="zenit-tarball-", dir=root + "/tmp" if os.path.isdir(root + "/tmp") else None)
    try:
        tgz = os.path.join(work, "src.tar.gz")
        with urllib.request.urlopen(url, timeout=120) as r, open(tgz, "wb") as f:
            shutil.copyfileobj(r, f)
        with tarfile.open(tgz) as tf:
            tf.extractall(work, filter="data") if hasattr(tarfile, "data_filter") else tf.extractall(work)
        srcs = [d for d in os.listdir(work) if os.path.isdir(os.path.join(work, d))]
        if not srcs:
            return None
        rel = "/tmp/" + os.path.basename(work) + "/" + srcs[0]
        if chroot_rc(root, ["sh", "-c", "cd %s && make install-systemd-all" % rel]) != 0:
            return None
        return ver
    except Exception as e:
        _log("warning", "monitorix: instalacja z tarballa nie powiodła się: %s" % e)
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)


def install_app(root, app):
    """Zwraca opis sposobu instalacji ('rpm:pkg', 'flatpak:id', 'tarball:wersja') albo None."""
    pkgs = app.get("packages", [])
    if app.get("install_all"):
        done = zypper_install_each(root, pkgs)
        if done:
            return "rpm:" + ",".join(done)
    else:
        for p in pkgs:
            if rpm_installed(root, p) or zypper_install(root, [p]):
                return "rpm:" + p
    if app.get("tarball"):
        ver = install_tarball(root, app)
        if ver:
            return "tarball:" + ver
    if install_flatpak(root, app.get("flatpak", "")):
        return "flatpak:" + app["flatpak"]
    return None


def find_desktop(root, candidates):
    for c in candidates:
        for d in APP_DIRS:
            if os.path.isfile(root + d + "/" + c):
                return c
    return None


# ── pliki ini (zachowują resztę pliku) ──
def ini_set(path, section, values):
    """Ustawia klucze w sekcji pliku ini (tworzy plik/sekcję; istniejące klucze podmienia, resztę zostawia)."""
    lines = []
    if os.path.isfile(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    head = "[%s]" % section
    start = next((i for i, l in enumerate(lines) if l.strip() == head), None)
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(head)
        start = len(lines) - 1
    end = start + 1
    while end < len(lines) and not lines[end].lstrip().startswith("["):
        end += 1
    body = lines[start + 1:end]
    for key, val in values.items():
        pat = re.compile(r"^\s*%s(\[\$e\])?\s*=" % re.escape(key))
        body = [l for l in body if not pat.match(l)]
        while body and body[-1] == "":
            body.pop()
        body.append("%s=%s" % (key, val))
    lines[start + 1:end] = body + ([""] if end < len(lines) else [])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def write_defaults(root, apps):
    """Domyślne aplikacje wg zainstalowanych .desktop. Zwraca słownik rola → plik .desktop."""
    chosen = {}
    assoc = {}
    for app in apps:
        dt = find_desktop(root, app.get("desktop", []))
        if dt is None:
            continue
        chosen[app["id"]] = dt
        for m in app.get("mimes", []):
            assoc[m] = dt
    for app in apps:                      # LibreOffice: osobny program na typ dokumentu
        for dt, mimes in (app.get("mime_desktops") or {}).items():
            real = find_desktop(root, [dt, dt.replace("libreoffice-", "org.libreoffice.LibreOffice.")])
            if real:
                for m in mimes:
                    assoc[m] = real
    if assoc:
        ini_set(root + "/etc/xdg/mimeapps.list", "Default Applications", assoc)
    kde = {}
    if "browser" in chosen:
        kde["BrowserApplication"] = chosen["browser"]
    if "terminal" in chosen:
        kde["TerminalApplication"] = "kitty"
        kde["TerminalService"] = chosen["terminal"]
    if kde:
        ini_set(root + "/etc/xdg/kdeglobals", "General", kde)
    if "terminal" in chosen:
        os.makedirs(root + "/etc/xdg", exist_ok=True)
        with open(root + "/etc/xdg/xdg-terminals.list", "w", encoding="utf-8") as f:
            f.write("# Zenit Linux — domyślny terminal\n%s\n" % chosen["terminal"])
    lines = ["# Zenit Linux — domyślne aplikacje (generowane przez instalator)"]
    if "browser" in chosen:
        lines.append('[ -n "${BROWSER:-}" ] || export BROWSER="xdg-open"')      # xdg-open → przeglądarka z mimeapps.list
    if "terminal" in chosen:
        lines.append('[ -n "${TERMINAL:-}" ] || export TERMINAL=kitty')
    os.makedirs(root + "/etc/profile.d", exist_ok=True)
    with open(root + "/etc/profile.d/zenit-defaults.sh", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return chosen


def drop_firefox(root, patterns):
    """Zdejmuje blokadę (założoną na czas instalacji środowisk) i usuwa Firefoksa, jeśli mimo niej trafił do systemu."""
    if patterns:
        chroot_rc(root, ZYPPER + ["removelock"] + list(patterns))
    for pkg in ("MozillaFirefox", "firefox"):
        if rpm_installed(root, pkg):
            chroot_rc(root, ZYPPER + ["remove", pkg])


def execute(root, catalogue=None):
    if not root:
        return (_t("Błąd konfiguracji"), _t("Calamares nie podał rootMountPoint."))
    try:
        with open(catalogue or CATALOGUE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        _log("warning", "brak katalogu aplikacji (%s) — pomijam" % e)
        return None
    apps = data.get("apps") or []

    drop_firefox(root, data.get("lock_packages") or [])

    pkgmgrs = ensure_package_managers(root)       # PRZED aplikacjami: część z nich ma Flatpaka jako zapas

    results = {}
    for app in apps:
        how = install_app(root, app)
        results[app["id"]] = how or "brak"
        if how is None:
            _log("warning", "nie udało się zainstalować: %s (%s)" % (app.get("name", app["id"]), ", ".join(app.get("packages", []))))
        elif app.get("service"):
            if not enable_unit(root, app["service"]):
                _log("warning", "nie udało się włączyć usługi %s" % app["service"])

    chosen = write_defaults(root, apps)
    try:
        os.makedirs(root + "/etc/zenit", exist_ok=True)
        with open(root + "/etc/zenit/apps", "w", encoding="utf-8") as f:
            f.write("# Aplikacje domyślne: rola = sposób instalacji; domyślny plik .desktop w nawiasie\n")
            for name, how in pkgmgrs.items():
                f.write("%s = %s\n" % (name, how))
            for app in apps:
                f.write("%s = %s%s\n" % (app["id"], results[app["id"]], " (%s)" % chosen[app["id"]] if app["id"] in chosen else ""))
    except OSError as e:
        _log("warning", "/etc/zenit/apps: %s" % e)
    return None


def run():
    gs = libcalamares.globalstorage
    root = gs.value("rootMountPoint") if gs.contains("rootMountPoint") else None
    return execute(root)
