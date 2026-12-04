#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Zenit Linux – moduł Calamares „zenitdesktopjob”.
#
# Instaluje wybrane środowiska graficzne w docelowym systemie (zypper) i konfiguruje display manager.
# Wybór pochodzi z wbudowanego modułu packagechooser@zenitdesktop (Global Storage: packagechooser_zenitdesktop –
# id środowisk rozdzielone przecinkami; pierwsze = domyślne); awaryjnie czytany jest też klucz zenit_desktops. Katalog środowisk (pakiety, DM, bazy) to desktops.json obok tego pliku
# (generowany z data/desktops.yaml przez build.zsharp; w dist/ jest już gotowy).
#
# Całość działa w Pythonie – bez żadnych zewnętrznych interpreterów.
# Funkcja execute() nie zależy od Calamaresa, dzięki czemu da się ją testować (tests/test_bridge.py).

import json
import os
import re
import subprocess

try:
    import libcalamares
except ImportError:          # testy poza Calamaresem
    libcalamares = None

HERE = os.path.dirname(os.path.abspath(__file__))
CATALOGUE = os.path.join(HERE, "desktops.json")
DISTRO_CONF = "/etc/zenit/distro.conf"

# zypper: 100-103 = sukces z uwagami (restart, nowe repo itp.)
ZYPPER_OK = (0, 100, 101, 102, 103)


def _t(s):
    return s


def pretty_name():
    return _t("Instalacja środowisk graficznych")


def _log(level, msg):
    if libcalamares is not None:
        getattr(libcalamares.utils, level)(msg)


def warning(msg):
    _log("warning", "zenitdesktopjob: " + msg)


def debug(msg):
    _log("debug", "zenitdesktopjob: " + msg)


def target_call(root, cmd):
    """Wywołanie polecenia w chroocie docelowego systemu. Zwraca kod wyjścia (127 gdy nie ma `chroot`).
    Wyjście polecenia trafia do logu Calamaresa."""
    argv = ["chroot", root] + list(cmd)
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                universal_newlines=True, errors="replace")
    except OSError as e:
        warning("nie można uruchomić %s: %s" % (" ".join(argv), e))
        return 127
    for line in proc.stdout:
        line = line.rstrip("\n")
        if line.strip():
            _log("debug", line)
    proc.stdout.close()
    return proc.wait()


def read_distro_conf(path=None):
    """Czyta /etc/zenit/distro.conf (linie NAZWA="wartość") do słownika."""
    path = path or DISTRO_CONF
    conf = {}
    if not os.path.isfile(path):
        warning("Brak %s – zakładam BASE=tumbleweed" % path)
        return conf
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            ln = raw.strip()
            eq = ln.find("=")
            if ln == "" or ln.startswith("#") or eq <= 0:
                continue
            name = ln[:eq]
            if not re.fullmatch(r"[A-Z_]+", name):
                continue
            val = ln[eq + 1:].strip()
            if val.startswith('"'):
                val = val[1:]
            if val.endswith('"'):
                val = val[:-1]
            conf[name] = val
    return conf


def zypper_install(root, pkgs, recommends=False):
    if not pkgs:
        return 0
    cmd = ["zypper", "--non-interactive", "install", "--auto-agree-with-licenses", "--ignore-unknown"]
    if not recommends:
        cmd.append("--no-recommends")
    cmd.extend(pkgs)
    rc = target_call(root, cmd)
    if rc not in ZYPPER_OK:
        warning("zypper zwrócił %d dla: %s" % (rc, " ".join(pkgs)))
    return rc


def uses_zenitd(root):
    """Czy w docelowym systemie działa zenitd (zamiast systemd)? Wtedy usługi włączamy przez zenitctl."""
    return (os.path.isfile(root + "/usr/lib/zenit/zenitd")
            and os.path.isfile(root + "/usr/bin/zenitctl"))


def enable_service(root, dm):
    if uses_zenitd(root):
        if target_call(root, ["/usr/bin/zenitctl", "enable", dm + ".service"]) == 0:
            return True
        warning("zenitctl enable %s.service nie powiodło się" % dm)
        return False
    if target_call(root, ["systemctl", "enable", "display-manager.service"]) == 0:
        return True
    return target_call(root, ["systemctl", "enable", dm + ".service"]) == 0


def set_zenitd_graphical_target(root):
    """zenitd: cel domyślny graphical.target (jeśli zenitd go dostarcza), żeby display manager wystartował."""
    t = "/usr/lib/zenit/system/graphical.target"
    if not os.path.isfile(root + t):
        warning("zenitd nie dostarcza graphical.target – display manager może nie wystartować")
        return
    os.makedirs(root + "/etc/zenit/system", exist_ok=True)
    target_call(root, ["ln", "-sfn", t, "/etc/zenit/system/default.target"])


def configure_display_manager(root, dm):
    # openSUSE: alternatywa + sysconfig + unit display-manager.service
    target_call(root, ["update-alternatives", "--set", "default-displaymanager",
                       "/usr/lib/X11/displaymanagers/" + dm])
    path = root + "/etc/sysconfig/displaymanager"
    try:
        lines = []
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        found = False
        out = []
        for ln in lines:
            if ln.startswith("DISPLAYMANAGER="):
                out.append('DISPLAYMANAGER="%s"' % dm)
                found = True
            else:
                out.append(ln)
        if not found:
            out.extend(["", 'DISPLAYMANAGER="%s"' % dm])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
    except (OSError, UnicodeError) as e:
        warning("Nie udało się zapisać %s: %s" % (path, e))
    if not enable_service(root, dm):
        warning("Nie udało się włączyć usługi display managera " + dm)


def execute(root, desktops, set_progress=lambda p: None):
    """Rdzeń modułu (bez Calamaresa, żeby dało się go testować).
    Zwraca None albo (tytuł, opis) – dokładnie to, czego Calamares oczekuje od run()."""
    if not root:
        return (_t("Błąd konfiguracji"), _t("Calamares nie podał rootMountPoint."))

    wanted = [x.strip() for x in str(desktops or "").split(",") if x.strip()] or ["plasma"]

    if not os.path.isfile(CATALOGUE):
        return (_t("Błąd konfiguracji"),
                _t("Brak %s (katalog środowisk; generuje go build.zsharp z desktops.yaml).") % CATALOGUE)
    try:
        with open(CATALOGUE, encoding="utf-8") as f:
            data = json.load(f)
        catalogue = {d["id"]: d for d in data["desktops"]}
    except (OSError, ValueError, KeyError, TypeError) as e:
        return (_t("Błąd konfiguracji"), "desktops.json: %s" % e)

    base = read_distro_conf().get("BASE") or "tumbleweed"

    chosen = []
    for did in wanted:
        d = catalogue.get(did)
        if d is None or d.get("placeholder"):
            warning("Pomijam %s (nieznane lub placeholder)" % did)
            continue
        bases = d.get("bases")
        if bases and base not in bases:
            warning("Pomijam %s – niedostępne w bazie %s" % (did, base))
            continue
        chosen.append(d)
    if not chosen:
        return (_t("Brak środowiska graficznego"),
                _t("Nie wybrano żadnego dostępnego środowiska graficznego dla bazy %s.") % base)

    # DNS wewnątrz chroota (zypper potrzebuje internetu)
    try:
        with open("/etc/resolv.conf", "rb") as src, open(root + "/etc/resolv.conf", "wb") as dst:
            dst.write(src.read())
    except OSError as e:
        warning("resolv.conf: %s" % e)

    set_progress(0.02)
    target_call(root, ["zypper", "--non-interactive", "refresh"])

    # Wspólne pakiety dla typów sesji
    types = " ".join(d.get("type", "") for d in chosen)
    common_cfg = data.get("common", {})
    common = []
    if "X11" in types:
        common.extend(common_cfg.get("x11", []))
    if "Wayland" in types:
        common.extend(common_cfg.get("wayland", []))
    zypper_install(root, common)

    n = len(chosen)
    for i, d in enumerate(chosen):
        debug("Instaluję środowisko: %s" % d.get("name", d["id"]))
        rc = zypper_install(root, d.get("packages", []), bool(d.get("recommends", False)))
        if rc not in ZYPPER_OK and i == 0:
            return (_t("Błąd instalacji środowiska %s") % d.get("name", d["id"]),
                    _t("zypper zakończył się kodem %d. Sprawdź połączenie z internetem i repozytoria.") % rc)
        set_progress(0.05 + 0.85 * (i + 1) / n)

    dm = chosen[0].get("dm") or "sddm"
    zypper_install(root, data.get("dm_packages", {}).get(dm) or [dm])
    configure_display_manager(root, dm)
    if uses_zenitd(root):
        set_zenitd_graphical_target(root)

    # Zapamiętaj wybór (informacyjnie)
    try:
        os.makedirs(root + "/etc/zenit", exist_ok=True)
        with open(root + "/etc/zenit/desktops", "w", encoding="utf-8") as f:
            f.write("# Środowiska wybrane podczas instalacji (pierwsze = domyślne)\n"
                    + "\n".join(d["id"] for d in chosen) + "\n")
    except OSError as e:
        warning("Nie udało się zapisać /etc/zenit/desktops: %s" % e)

    set_progress(1.0)
    return None


CHOICE_KEYS = ("packagechooser_zenitdesktop", "zenit_desktops")


def _gs_get(gs, key):
    """Wartość z Global Storage albo None (bez ostrzeżeń Calamaresa o nieznanym kluczu)."""
    try:
        if not gs.contains(key):
            return None
    except AttributeError:
        pass
    return gs.value(key)


def run():
    gs = libcalamares.globalstorage
    root = _gs_get(gs, "rootMountPoint")
    desktops = ""
    for key in CHOICE_KEYS:
        desktops = _gs_get(gs, key)
        if desktops:
            break
    return execute(root, str(desktops or "plasma"), libcalamares.job.setprogress)
