#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Zenit Linux – moduł Calamares „zenitwallpaper”.
#
# Uruchamiany PO zenitdesktopjob (środowiska są już zainstalowane w docelowym systemie) i PRZED shellprocess@atomic
# (po nim root jest tylko do odczytu):
#   1. tapety Zenit Linux muszą być w docelowym systemie — unpackfs kopiuje je z obrazu live, ale gdyby w obrazie ich
#      zabrakło (albo środowisko/pakiet je usunął), moduł dokopiuje je z systemu live (/usr/share/wallpapers/Wallpaper*.png),
#   2. uruchamia w chroocie /usr/lib/zenit/wallpaper-setup: systemowe nadpisania tapety dla GNOME/Budgie/Cinnamon/MATE,
#      LXQt/LXDE, Xfce, Sway oraz punkty startowe zenit-wallpaper (autostart XDG, xprofile, Openbox/labwc/IceWM),
#   3. instaluje (opcjonalnie) pomocnicze pakiety do rysowania tapety w menedżerach okien: feh, swaybg.
# Błąd tego modułu NIE przerywa instalacji systemu (tapeta to dodatek) — kończy się ostrzeżeniem w logu, chyba że
# w systemie docelowym nie ma w ogóle domyślnej tapety.
# execute(root) nie zależy od Calamaresa (testy: tests/test_bridge.zsharp).

import glob
import os
import shutil
import subprocess

try:
    import libcalamares
except ImportError:          # testy poza Calamaresem
    libcalamares = None

LIVE_CONF = "/etc/zenit/wallpaper.conf"
SETUP = "/usr/lib/zenit/wallpaper-setup"
HELPER_PACKAGES = ["feh", "swaybg"]
ZYPPER = ["zypper", "--non-interactive", "--gpg-auto-import-keys"]


def _t(s):
    return s


def pretty_name():
    return _t("Domyślna tapeta")


def _log(level, msg):
    if libcalamares is not None:
        getattr(libcalamares.utils, level)("zenitwallpaper: " + msg)


def read_conf(path):
    """Czyta KLUCZ=\"wartość\" (jak /etc/zenit/distro.conf) do słownika."""
    conf = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                ln = raw.strip()
                eq = ln.find("=")
                if not ln or ln.startswith("#") or eq <= 0:
                    continue
                conf[ln[:eq]] = ln[eq + 1:].strip().strip('"')
    except OSError:
        pass
    return conf


def chroot_call(root, cmd):
    try:
        return subprocess.call(["chroot", root] + list(cmd), stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    except OSError as e:
        _log("warning", "nie można uruchomić chroot %s: %s" % (" ".join(cmd), e))
        return 127


def ensure_wallpaper_files(root, live_root="/"):
    """Dokopiowuje do docelowego systemu tapety Zenit Linux, których tam brakuje. Zwraca liczbę skopiowanych plików."""
    conf = read_conf(live_root.rstrip("/") + LIVE_CONF) or read_conf(root + LIVE_CONF)
    wdir = conf.get("WALLPAPER_DIR", "/usr/share/wallpapers")
    pattern = conf.get("WALLPAPER_GLOB", "Wallpaper*.png")
    default = conf.get("DEFAULT_WALLPAPER", wdir + "/Wallpaper6.png")
    copied = 0
    src_dir = live_root.rstrip("/") + wdir
    dst_dir = root + wdir
    for src in sorted(glob.glob(os.path.join(src_dir, pattern))):
        dst = os.path.join(dst_dir, os.path.basename(src))
        if os.path.isfile(dst) and os.path.getsize(dst) == os.path.getsize(src):
            continue
        os.makedirs(dst_dir, exist_ok=True)
        shutil.copy2(src, dst)
        os.chmod(dst, 0o644)
        copied += 1
        _log("debug", "dokopiowano tapetę %s" % os.path.basename(src))
    # konfiguracja w docelowym systemie (setup i zenit-wallpaper czytają ją stamtąd)
    if not os.path.isfile(root + LIVE_CONF) and os.path.isfile(live_root.rstrip("/") + LIVE_CONF):
        os.makedirs(os.path.dirname(root + LIVE_CONF), exist_ok=True)
        shutil.copy2(live_root.rstrip("/") + LIVE_CONF, root + LIVE_CONF)
    return copied, default


def execute(root, live_root="/"):
    """Rdzeń modułu. Zwraca None albo (tytuł, opis) – dokładnie to, czego Calamares oczekuje od run()."""
    if not root:
        return (_t("Błąd konfiguracji"), _t("Calamares nie podał rootMountPoint."))

    copied, default = ensure_wallpaper_files(root, live_root)
    if copied:
        _log("warning", "w obrazie brakowało %d tapet — dokopiowano je z systemu live" % copied)
    if not os.path.isfile(root + default):
        return (_t("Brak domyślnej tapety"),
                _t("W docelowym systemie nie ma pliku %s (ani w obrazie live, skąd można by go skopiować).") % default)

    # skrypty użytkownika i systemowe (z obrazu; gdyby brakowało — z systemu live)
    for rel in ("/usr/bin/zenit-wallpaper", SETUP):
        if not os.path.isfile(root + rel) and os.path.isfile(live_root.rstrip("/") + rel):
            os.makedirs(os.path.dirname(root + rel), exist_ok=True)
            shutil.copy2(live_root.rstrip("/") + rel, root + rel)
        if os.path.isfile(root + rel):
            os.chmod(root + rel, 0o755)

    if os.path.isfile(root + "/etc/resolv.conf") or os.path.islink(root + "/etc/resolv.conf"):
        # sieć w chroocie przygotował zenitdesktopjob; pakiety pomocnicze są opcjonalne
        for p in HELPER_PACKAGES:
            rc = chroot_call(root, ZYPPER + ["install", "--no-recommends", p])
            if rc not in (0, 100, 101, 102, 103, 106):
                _log("warning", "zypper install %s zwrócił %d (pomijam — tapeta w tym środowisku może wymagać ręcznego ustawienia)" % (p, rc))

    if not os.path.isfile(root + SETUP):
        _log("warning", "brak %s w systemie docelowym — pomijam konfigurację systemową tapety" % SETUP)
        return None
    rc = chroot_call(root, ["sh", SETUP])
    if rc != 0:
        _log("warning", "%s zakończył się kodem %d" % (SETUP, rc))
    return None


def run():
    gs = libcalamares.globalstorage
    root = gs.value("rootMountPoint") if gs.contains("rootMountPoint") else None
    return execute(root)
