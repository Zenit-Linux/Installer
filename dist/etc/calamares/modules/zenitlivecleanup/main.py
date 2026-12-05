#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Zenit Linux – moduł Calamares „zenitlivecleanup”.
#
# Zastępuje moduł `removeuser`, który miał na sztywno nazwę „liveuser”, podczas gdy konto live w zlb nazywa się
# inaczej (domyślnie „live”) — użytkownik z znanym hasłem zostawał w zainstalowanym systemie.
#   1. nazwa konta live pochodzi z /etc/zenit/distro.conf (LIVE_USER) docelowego systemu,
#   2. konto nie jest usuwane, jeśli instalujący wybrał dla siebie tę samą nazwę (GS „username”),
#   3. czyści DISPLAYMANAGER_AUTOLOGIN w /etc/sysconfig/displaymanager (łatka openSUSE w SDDM czyta ten klucz).
# cleanup(root, new_user) nie zależy od Calamaresa (testy: tests/test_bridge.py).

import os
import re
import subprocess

try:
    import libcalamares
except ImportError:
    libcalamares = None


def _t(s):
    return s


def pretty_name():
    return _t("Usuwanie konta live")


def _log(level, msg):
    if libcalamares is not None:
        getattr(libcalamares.utils, level)("zenitlivecleanup: " + msg)


def read_conf_value(path, name):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                ln = raw.strip()
                if ln.startswith(name + "="):
                    return ln[len(name) + 1:].strip().strip('"')
    except OSError:
        pass
    return ""


def user_exists(root, name):
    try:
        with open(root + "/etc/passwd", encoding="utf-8", errors="replace") as f:
            return any(ln.split(":", 1)[0] == name for ln in f)
    except OSError:
        return False


def clear_autologin(root):
    path = root + "/etc/sysconfig/displaymanager"
    if not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    new = re.sub(r"(?m)^DISPLAYMANAGER_AUTOLOGIN=.*$", 'DISPLAYMANAGER_AUTOLOGIN=""', text)
    if new != text:
        with open(path, "w", encoding="utf-8") as f:
            f.write(new)
    return True


def chroot_call(root, cmd):
    try:
        return subprocess.call(["chroot", root] + cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return 127


def cleanup(root, new_user=""):
    if not root:
        return (_t("Błąd konfiguracji"), _t("Calamares nie podał rootMountPoint."))
    clear_autologin(root)
    live = read_conf_value(root + "/etc/zenit/distro.conf", "LIVE_USER") or "liveuser"
    if live in ("", "root"):
        return None
    if new_user and live == new_user:
        _log("warning", "nazwa konta live (%s) = nowy użytkownik — nie usuwam" % live)
        return None
    if not user_exists(root, live):
        _log("debug", "brak konta %s — nic do usunięcia" % live)
        return None
    if chroot_call(root, ["userdel", "-rf", live]) != 0 or user_exists(root, live):
        # awaryjnie: konto zablokowane (nie da się zalogować znanym hasłem)
        _log("warning", "userdel %s nie powiodło się — blokuję konto" % live)
        chroot_call(root, ["usermod", "-L", "-s", "/usr/sbin/nologin", live])
        chroot_call(root, ["passwd", "-l", live])
    return None


def run():
    gs = libcalamares.globalstorage
    root = gs.value("rootMountPoint") if gs.contains("rootMountPoint") else None
    user = gs.value("username") if gs.contains("username") else ""
    return cleanup(root, str(user or ""))
