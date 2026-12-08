#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Zenit Linux – moduł Calamares „zenitblue”: Blue Environment w systemie docelowym.
#
# Działa po zenitdesktopjob/zenitapps (repozytoria i DNS w chroocie są gotowe) i TYLKO gdy wśród wybranych środowisk
# (/etc/zenit/desktops) jest „blue”. Pakiety (labwc, Wayland-owe narzędzia, biblioteki WebKitGTK) instaluje zenitdesktopjob
# z katalogu środowisk; ten moduł robi resztę — woła w chroocie /usr/bin/zenit-blue-update install, który:
#   * pobiera NAJNOWSZE wydanie binarki z GitHub Releases (bez wpisanego numeru wersji — nowe wydania są brane automatycznie;
#     późniejsza aktualizacja: `sudo zenit-blue-update update` albo `blue update`),
#   * pobiera launcher `blue` i konfigurację labwc z repozytorium Blue Environment (migawka z instalatora jako zapas) do
#     /etc/skel/.config/labwc, a stamtąd kopiuje ją do konta utworzonego w instalatorze (~/.config/labwc — tam szuka jej Blue;
#     systemowe pliki pakietu labwc w /etc/xdg/labwc zostają nietknięte, więc zwykła sesja labwc działa jak dotąd),
#   * instaluje sesję SDDM „Blue Environment” (wayland-sessions) i systemowy config.hk z kompozytorem labwc.
# Gdy Blue jest PIERWSZYM (domyślnym) środowiskiem, a binarki nie udało się pobrać, instalacja kończy się błędem — w przeciwnym
# razie system miałby domyślną sesję, która nie startuje. Dla Blue wybranego dodatkowo to tylko ostrzeżenie (sesja jest wtedy
# ukryta przez TryExec, a `sudo zenit-blue-update install` można powtórzyć później).
# execute(root) nie zależy od Calamaresa (testy: tests/test_bridge.zsharp).

import os
import shutil
import subprocess

try:
    import libcalamares
except ImportError:          # testy poza Calamaresem
    libcalamares = None

TOOL = "/usr/bin/zenit-blue-update"
SNAPSHOT = "/usr/share/zenit/blue"
BIN = "/usr/share/Blue-Environment/blue-environment"
ZYPPER = ["zypper", "--non-interactive", "--gpg-auto-import-keys"]
ZYPPER_OK = (0, 100, 101, 102, 103, 106)


def _t(s):
    return s


def pretty_name():
    return _t("Blue Environment")


def _log(level, msg):
    if libcalamares is not None:
        getattr(libcalamares.utils, level)("zenitblue: " + msg)


def chroot_rc(root, cmd, log=False):
    try:
        p = subprocess.Popen(["chroot", root] + list(cmd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             universal_newlines=True, errors="replace")
    except OSError as e:
        _log("warning", "chroot %s: %s" % (" ".join(cmd), e))
        return 127
    for line in p.stdout:
        if log and line.strip():
            _log("debug", line.rstrip("\n"))
    p.stdout.close()
    return p.wait()


def chosen_desktops(root):
    try:
        with open(root + "/etc/zenit/desktops", encoding="utf-8") as f:
            return [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    except OSError:
        return []


def ensure_tool(root, live_root="/"):
    """Narzędzie i migawka plików są w obrazie (dist/); gdyby ich zabrakło — dokopiowanie z systemu live."""
    live = live_root.rstrip("/")
    pairs = ((TOOL, False), (SNAPSHOT, True))
    for rel, is_dir in pairs:
        dst, src = root + rel, live + rel
        if os.path.exists(dst) or not os.path.exists(src):
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if is_dir:
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
    if os.path.isfile(root + TOOL):
        os.chmod(root + TOOL, 0o755)
    return os.path.isfile(root + TOOL)


def ensure_helpers(root):
    """curl (pobieranie) i Lua (launcher `blue`) — opcjonalne: bez Lua narzędzie ustawi launcher zapasowy w sh."""
    if chroot_rc(root, ["sh", "-c", "command -v curl >/dev/null 2>&1"]) != 0:
        chroot_rc(root, ZYPPER + ["install", "--no-recommends", "curl"])
    if not any(os.path.exists(root + p) for p in ("/usr/bin/lua", "/usr/bin/lua5.4", "/usr/bin/lua5.3")):
        for pkg in ("lua54", "lua53", "lua"):
            if chroot_rc(root, ZYPPER + ["install", "--no-recommends", pkg]) in ZYPPER_OK:
                break


SKEL_LABWC = "/etc/skel/.config/labwc"


def user_entry(root, name):
    """(uid, gid, home) konta z /etc/passwd systemu docelowego albo None."""
    try:
        with open(root + "/etc/passwd", encoding="utf-8", errors="replace") as f:
            for ln in f:
                p = ln.rstrip("\n").split(":")
                if len(p) >= 6 and p[0] == name:
                    return int(p[2]), int(p[3]), p[5]
    except (OSError, ValueError):
        pass
    return None


def copy_config_to_user(root, user):
    """Kopiuje konfigurację labwc ze /etc/skel do ~user/.config/labwc (konto powstało PRZED tym modułem, więc skel go nie dotyczył).
    Istniejącej konfiguracji użytkownika nie nadpisuje. Zwraca True, gdy skopiowano."""
    src = root + SKEL_LABWC
    ent = user_entry(root, user) if user else None
    if not ent or not os.path.isdir(src):
        return False
    uid, gid, home = ent
    cfg = root + home + "/.config"
    dst = cfg + "/labwc"
    if os.path.exists(dst):
        return False
    os.makedirs(cfg, exist_ok=True)
    shutil.copytree(src, dst)
    for base, dirs, files in os.walk(dst):
        for n in dirs + files:
            os.chown(os.path.join(base, n), uid, gid, follow_symlinks=False)
    os.chown(dst, uid, gid)
    try:
        if os.stat(cfg).st_uid == 0:
            os.chown(cfg, uid, gid)                    # .config utworzony przez nas — ma należeć do użytkownika
    except OSError:
        pass
    return True


def execute(root, live_root="/", user=""):
    """Zwraca None albo (tytuł, opis) — dokładnie to, czego Calamares oczekuje od run()."""
    if not root:
        return (_t("Błąd konfiguracji"), _t("Calamares nie podał rootMountPoint."))
    ids = chosen_desktops(root)
    if "blue" not in ids:
        _log("debug", "Blue Environment nie wybrany — pomijam")
        return None
    if not ensure_tool(root, live_root):
        msg = _t("Brak %s w systemie docelowym (ani w obrazie live).") % TOOL
        return (_t("Blue Environment"), msg) if ids[0] == "blue" else _warn_only(msg)
    ensure_helpers(root)
    rc = chroot_rc(root, [TOOL, "install", "--config-dir", SKEL_LABWC], log=True)
    ok = os.path.isfile(root + BIN) and rc == 0
    if os.path.isfile(root + BIN) and rc != 0:
        _log("warning", "zenit-blue-update zakończył się kodem %d (binarka jest — część konfiguracji mogła się nie udać)" % rc)
        ok = True
    if ok:
        try:
            if copy_config_to_user(root, user):
                _log("debug", "konfiguracja labwc skopiowana do konta %s" % user)
        except OSError as e:
            _log("warning", "kopiowanie konfiguracji labwc do konta %s: %s (Blue wygeneruje własną przy pierwszym starcie)" % (user, e))
        return None
    msg = _t("Nie udało się pobrać Blue Environment z GitHuba (sprawdź połączenie z internetem). "
             "Po instalacji można to powtórzyć: sudo zenit-blue-update install")
    if ids[0] == "blue":
        return (_t("Blue Environment"), msg)
    return _warn_only(msg)


def _warn_only(msg):
    _log("warning", msg)
    return None


def run():
    gs = libcalamares.globalstorage
    root = gs.value("rootMountPoint") if gs.contains("rootMountPoint") else None
    user = gs.value("username") if gs.contains("username") else ""
    return execute(root, "/", str(user or ""))
