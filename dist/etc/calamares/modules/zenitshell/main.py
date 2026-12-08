#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Zenit Linux – moduł Calamares „zenitshell”.
#
# Fish jako domyślna powłoka zainstalowanego systemu + fastfetch:
#   1. upewnia się, że `fish` i `fastfetch` są w systemie docelowym (są w obrazie — zlb.list; tu tylko zabezpieczenie: zypper),
#   2. wpisuje fish do /etc/shells (PAM/chsh/login odrzucają powłokę spoza tego pliku),
#   3. ustawia powłokę fish dla roota i nowego użytkownika (GS `username`; users.conf → userShell już wskazuje fish).
# Jeśli fisha nie ma i nie da się go zainstalować, konta zostają przy /bin/bash — konto z nieistniejącą powłoką nie
# pozwoliłoby się zalogować, więc zła powłoka jest gorsza niż brak fisha.
# execute(root, user) nie zależy od Calamaresa (testy: tests/test_bridge.zsharp).

import os
import re
import subprocess

try:
    import libcalamares
except ImportError:          # testy poza Calamaresem
    libcalamares = None

FISH = "/usr/bin/fish"
FALLBACK = "/bin/bash"
ZYPPER = ["zypper", "--non-interactive", "--gpg-auto-import-keys"]
ZYPPER_OK = (0, 100, 101, 102, 103, 106)
USER_RE = re.compile(r"^[a-z_][a-z0-9_-]*\$?$")


def _t(s):
    return s


def pretty_name():
    return _t("Powłoka fish")


def _log(level, msg):
    if libcalamares is not None:
        getattr(libcalamares.utils, level)("zenitshell: " + msg)


def chroot_rc(root, cmd):
    try:
        return subprocess.call(["chroot", root] + list(cmd), stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    except OSError as e:
        _log("warning", "chroot %s: %s" % (" ".join(cmd), e))
        return 127


def have_fish(root):
    return os.path.isfile(root + FISH) and os.access(root + FISH, os.X_OK)


def ensure_packages(root):
    """fish i fastfetch: zainstaluj, jeśli ich nie ma. Zwraca True, gdy fish jest dostępny."""
    for pkg in ("fish", "fastfetch"):
        if chroot_rc(root, ["rpm", "-q", pkg]) != 0:
            rc = chroot_rc(root, ZYPPER + ["install", "--no-recommends", pkg])
            if rc not in ZYPPER_OK:
                _log("warning", "zypper install %s zwrócił %d" % (pkg, rc))
    return have_fish(root)


def register_shell(root, path):
    """Dopisuje powłokę do /etc/shells (także wariant /bin/…), jeśli jej tam nie ma."""
    f = root + "/etc/shells"
    lines = []
    try:
        with open(f, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        pass
    changed = False
    for p in (path, "/bin/" + os.path.basename(path)):
        if p not in lines:
            lines.append(p)
            changed = True
    if changed:
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")


def user_exists(root, name):
    try:
        with open(root + "/etc/passwd", encoding="utf-8", errors="replace") as f:
            return any(ln.split(":", 1)[0] == name for ln in f)
    except OSError:
        return False


def set_shell(root, user, shell):
    if not USER_RE.match(user) or not user_exists(root, user):
        return False
    return chroot_rc(root, ["usermod", "-s", shell, user]) == 0


def execute(root, user=""):
    """Zwraca None albo (tytuł, opis). Błędy nie są fatalne — powłoka to wygoda, nie warunek działania systemu."""
    if not root:
        return (_t("Błąd konfiguracji"), _t("Calamares nie podał rootMountPoint."))
    user = str(user or "").strip()
    if not ensure_packages(root):
        _log("warning", "fish niedostępny — konta zostają z %s" % FALLBACK)
        # Calamares (users.conf → userShell) mógł już założyć konto z fishem: cofnij, by dało się zalogować
        if user and user_exists(root, user):
            set_shell(root, user, FALLBACK)
        return None
    register_shell(root, FISH)
    for acct in ("root", user):
        if acct and not set_shell(root, acct, FISH):
            if acct != "root" and user_exists(root, acct):
                _log("warning", "nie udało się ustawić fisha dla %s" % acct)
    _log("debug", "fish ustawiony jako powłoka (root, %s)" % (user or "-"))
    return None


def run():
    gs = libcalamares.globalstorage
    root = gs.value("rootMountPoint") if gs.contains("rootMountPoint") else None
    user = gs.value("username") if gs.contains("username") else ""
    return execute(root, str(user or ""))
