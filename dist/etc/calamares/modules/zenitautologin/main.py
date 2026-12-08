#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Zenit Linux – moduł Calamares „zenitautologin”.
#
# Wybór autologinu pochodzi z DWÓCH miejsc przy tworzeniu użytkownika (wystarczy jedno):
#   1. pole „Zaloguj automatycznie bez pytania o hasło” na ekranie „users” (Global Storage: autologinUser) — w motywie Zenit
#      bywało niewidoczne, dlatego jest też:
#   2. osobny ekran „Logowanie” zaraz po użytkowniku (packagechooser@zenitlogin; GS: packagechooser_zenitlogin = „autologin”
#      albo „password”) — wtedy kontem do autologinu jest użytkownik z GS `username`.
# Samo pole tylko zapisuje wybór w Global Storage; konfigurację display managera robi zwykle
# moduł `displaymanager`, którego Zenit nie używa (DM ustawia zenitdesktopjob). Ten moduł działa PO zenitlivecleanup
# (który zeruje autologin konta live) i:
#   * pole odznaczone  → nic nie zmienia (autologin pozostaje wyłączony),
#   * pole zaznaczone  → SDDM: /etc/sddm.conf.d/zz-zenit-autologin.conf + DISPLAYMANAGER_AUTOLOGIN (łatka openSUSE),
#                        GDM:  /etc/gdm/custom.conf (AutomaticLogin); sesja = pierwsze wybrane środowisko (/etc/zenit/desktops);
#                        konto dostaje grupy autologin/nopasswdlogin (PAM niektórych konfiguracji ich wymaga).
# execute(root, user) nie zależy od Calamaresa (testy: tests/test_bridge.zsharp).

import json
import os
import re
import subprocess

try:
    import libcalamares
except ImportError:          # testy poza Calamaresem
    libcalamares = None

HERE = os.path.dirname(os.path.abspath(__file__))
CATALOGUE = os.path.join(HERE, "..", "zenitdesktopjob", "desktops.json")
USER_RE = re.compile(r"^[a-z_][a-z0-9_-]*\$?$")


def _t(s):
    return s


def pretty_name():
    return _t("Automatyczne logowanie")


def _log(level, msg):
    if libcalamares is not None:
        getattr(libcalamares.utils, level)("zenitautologin: " + msg)


def user_exists(root, name):
    try:
        with open(root + "/etc/passwd", encoding="utf-8", errors="replace") as f:
            return any(ln.split(":", 1)[0] == name for ln in f)
    except OSError:
        return False


def chroot_call(root, cmd):
    try:
        return subprocess.call(["chroot", root] + list(cmd), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return 127


def first_desktop(root, catalogue=None):
    """(session, dm) pierwszego wybranego środowiska albo ('', 'sddm')."""
    ids = []
    try:
        with open(root + "/etc/zenit/desktops", encoding="utf-8") as f:
            ids = [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    except OSError:
        pass
    if not ids:
        return "", "sddm"
    try:
        with open(catalogue or CATALOGUE, encoding="utf-8") as f:
            for d in json.load(f)["desktops"]:
                if d["id"] == ids[0]:
                    return d.get("session", ""), d.get("dm", "sddm") or "sddm"
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return "", "sddm"


def set_sysconfig_key(path, key, value):
    text = ""
    if os.path.isfile(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    line = '%s="%s"' % (key, value)
    if re.search(r"(?m)^%s=.*$" % re.escape(key), text):
        text = re.sub(r"(?m)^%s=.*$" % re.escape(key), line, text)
    else:
        text = text.rstrip("\n") + ("\n" if text else "") + line + "\n"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def set_gdm_autologin(path, user):
    """[daemon] AutomaticLoginEnable=true + AutomaticLogin=user w /etc/gdm/custom.conf (reszta pliku bez zmian)."""
    lines = []
    if os.path.isfile(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    out, in_daemon, seen_daemon, done = [], False, False, set()
    for ln in lines:
        s = ln.strip()
        if s.startswith("["):
            if in_daemon:
                for k, v in (("AutomaticLoginEnable", "true"), ("AutomaticLogin", user)):
                    if k not in done:
                        out.append("%s=%s" % (k, v)); done.add(k)
            in_daemon = s.lower() == "[daemon]"
            seen_daemon = seen_daemon or in_daemon
        elif in_daemon:
            m = re.match(r"#?\s*(AutomaticLoginEnable|AutomaticLogin)\s*=", s)
            if m:
                k = m.group(1)
                if k in done:
                    continue
                out.append("%s=%s" % (k, "true" if k == "AutomaticLoginEnable" else user)); done.add(k)
                continue
        out.append(ln)
    if in_daemon:
        for k, v in (("AutomaticLoginEnable", "true"), ("AutomaticLogin", user)):
            if k not in done:
                out.append("%s=%s" % (k, v)); done.add(k)
    if not seen_daemon:
        out += ["[daemon]", "AutomaticLoginEnable=true", "AutomaticLogin=%s" % user]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def execute(root, user, catalogue=None):
    """Zwraca None albo (tytuł, opis). Brak zaznaczenia (user pusty) = nic do zrobienia."""
    if not root:
        return (_t("Błąd konfiguracji"), _t("Calamares nie podał rootMountPoint."))
    user = str(user or "").strip()
    if not user:
        _log("debug", "autologin nie wybrany — zostawiam logowanie z hasłem")
        return None
    if not USER_RE.match(user) or not user_exists(root, user):
        _log("warning", "autologin: konto '%s' nie istnieje w systemie docelowym — pomijam" % user)
        return None

    session, dm = first_desktop(root, catalogue)
    if dm == "gdm":
        set_gdm_autologin(root + "/etc/gdm/custom.conf", user)
    else:
        d = root + "/etc/sddm.conf.d"
        os.makedirs(d, exist_ok=True)
        text = "[Autologin]\nUser=%s\n" % user
        if session:
            text += "Session=%s\n" % session
        text += "Relogin=false\n"
        with open(d + "/zz-zenit-autologin.conf", "w", encoding="utf-8") as f:
            f.write(text)
    # openSUSE: łatka SDDM bierze użytkownika autologinu z tego klucza (pusty = brak autologinu)
    set_sysconfig_key(root + "/etc/sysconfig/displaymanager", "DISPLAYMANAGER_AUTOLOGIN", user)
    for g in ("autologin", "nopasswdlogin"):
        chroot_call(root, ["groupadd", "-r", g])               # istnieje już → kod ≠ 0, to nie błąd
        chroot_call(root, ["usermod", "-aG", g, user])
    _log("debug", "autologin włączony dla %s (dm=%s, sesja=%s)" % (user, dm, session or "domyślna"))
    return None


def choose_user(checkbox_user, choice, username):
    """Konto do autologinu albo '' (brak). checkbox_user = GS autologinUser (pole na ekranie użytkownika),
    choice = GS packagechooser_zenitlogin (ekran „Logowanie”), username = GS username (nowe konto)."""
    user = str(checkbox_user or "").strip()
    if user:
        return user
    picks = [x.strip() for x in str(choice or "").split(",")]
    if "autologin" in picks:
        return str(username or "").strip()
    return ""


def _gs(gs, key):
    try:
        return gs.value(key) if gs.contains(key) else ""
    except AttributeError:
        return ""


def run():
    gs = libcalamares.globalstorage
    root = gs.value("rootMountPoint") if gs.contains("rootMountPoint") else None
    user = choose_user(_gs(gs, "autologinUser"), _gs(gs, "packagechooser_zenitlogin"), _gs(gs, "username"))
    return execute(root, user)
