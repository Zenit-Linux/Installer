#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Zenit Linux – mostek Calamares → Z#.
#
# Calamares nie potrafi uruchomić modułu napisanego w Z# bezpośrednio (obsługuje python / process / qtplugin),
# dlatego moduł "job" jest tym cienkim plikiem. Zadanie wykonuje main.zsharp:
#
#   wejście (zmienne środowiska):  ZENIT_ROOT, ZENIT_DESKTOPS, ZENIT_JOB_DIR
#   wyjście (stdout, linie z prefiksem "@@zenit@@ "):
#       PROGRESS <0..1>             postęp
#       ERROR<TAB>tytuł<TAB>opis    błąd → zwracany Calamaresowi
#
# Wybór programu uruchamiającego Z# (pierwszy znaleziony):
#   1. prekompilowana binarka  <katalog modułu>/zenitdesktopjob.bin   (zbudowana zzc przy buildzie obrazu)
#   2. zsi   (interpreter Z# wbudowany w system live – /usr/bin/zsi)
#   3. zzc run  (jeśli jest gcc i Z-Sharp w ZS_HOME / /usr/share/z-sharp)
# Zmienna ZENIT_Z_RUNNER=bin|zsi|zzc wymusza wybór.

import os
import shutil
import subprocess

try:
    import libcalamares
except ImportError:          # testy poza Calamaresem: podstaw atrapę przez tests/test_bridge.py
    libcalamares = None

MARK = "@@zenit@@ "
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "main.zsharp")
PRECOMPILED = os.path.join(HERE, "zenitdesktopjob.bin")


def _t(s):
    return s


def pretty_name():
    return _t("Instalacja środowisk graficznych")


def _log(level, msg):
    if libcalamares is not None:
        getattr(libcalamares.utils, level)(msg)


def _z_home():
    for c in (os.environ.get("ZS_HOME"), "/usr/share/z-sharp", "/usr/local/share/z-sharp"):
        if c and os.path.isfile(os.path.join(c, "runtime", "native", "zs_rt.c")):
            return c
    return None


def find_runners(env=None):
    """Zwraca listę (nazwa, argv, dodatkowe_zmienne_środowiska) w kolejności prób."""
    env = os.environ if env is None else env
    forced = env.get("ZENIT_Z_RUNNER", "")
    cands = []
    if os.access(PRECOMPILED, os.X_OK):
        cands.append(("bin", [PRECOMPILED], {}))
    zsi = shutil.which("zsi")
    if zsi:
        cands.append(("zsi", [zsi, SCRIPT], {}))
    zzc = shutil.which("zzc")
    zh = _z_home()
    if zzc and zh and (shutil.which("gcc") or shutil.which("cc")):
        cands.append(("zzc", [zzc, "run", SCRIPT], {"ZS_HOME": zh}))
    if forced:
        cands = [c for c in cands if c[0] == forced]
    return cands


def find_runner(env=None):
    c = find_runners(env)
    return c[0] if c else None


def parse_line(line):
    """Zwraca ('progress', float) | ('error', (tytuł, opis)) | ('log', tekst)."""
    idx = line.find(MARK)
    if idx < 0:
        return ("log", line.rstrip("\n"))
    body = line[idx + len(MARK):].rstrip("\n")
    if body.startswith("PROGRESS "):
        try:
            return ("progress", max(0.0, min(1.0, float(body[9:].strip()))))
        except ValueError:
            return ("log", body)
    if body.startswith("ERROR"):
        parts = body.split("\t")
        title = parts[1] if len(parts) > 1 else _t("Błąd instalacji środowiska")
        desc = parts[2] if len(parts) > 2 else ""
        return ("error", (title, desc))
    return ("log", body)


def build_env(root, desktops, extra):
    env = dict(os.environ)
    env["ZENIT_ROOT"] = root
    env["ZENIT_DESKTOPS"] = desktops
    env["ZENIT_JOB_DIR"] = HERE
    env.setdefault("LC_ALL", "C.UTF-8")
    env.update(extra)
    return env


def execute(root, desktops, set_progress=lambda p: None):
    """Rdzeń mostka (bez Calamaresa, żeby dało się go testować). Zwraca None albo (tytuł, opis)."""
    if not root:
        return (_t("Błąd konfiguracji"), _t("Calamares nie podał rootMountPoint."))
    runners = find_runners()
    if not runners:
        return (_t("Brak interpretera Z#"),
                _t("Nie znaleziono ani zenitdesktopjob.bin, ani zsi, ani zzc (z gcc i Z-Sharp). "
                   "Interpreter Z# musi być zainstalowany w systemie live."))
    last = None
    for name, argv, extra in runners:
        _log("debug", "zenitdesktopjob: uruchamiam Z# przez %s: %s" % (name, " ".join(argv)))
        try:
            proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    env=build_env(root, desktops, extra), cwd=HERE,
                                    universal_newlines=True, errors="replace")
        except OSError as e:      # np. binarka zbudowana pod inną glibc – próbuj następnego runnera
            _log("warning", "zenitdesktopjob: %s nie startuje (%s), próbuję dalej" % (name, e))
            last = (_t("Błąd uruchomienia Z#"), "%s: %s" % (name, e))
            continue
        error = None
        saw_protocol = False
        for line in proc.stdout:
            kind, val = parse_line(line)
            if kind == "progress":
                saw_protocol = True
                set_progress(val)
            elif kind == "error":
                saw_protocol = True
                error = val
            elif val.strip():
                _log("debug", val)
        proc.stdout.close()
        rc = proc.wait()
        if error is not None:
            return error
        if rc in (126, 127) and not saw_protocol:   # nie dało się uruchomić (brak loadera/biblioteki) – następny runner
            last = (_t("Błąd uruchomienia Z#"), _t("%s zwrócił kod %d") % (name, rc))
            continue
        if rc != 0:
            return (_t("Błąd instalacji środowiska graficznego"),
                    _t("Skrypt Z# zakończył się kodem %d (runner: %s). Szczegóły w logu Calamaresa.") % (rc, name))
        set_progress(1.0)
        return None
    return last


def run():
    gs = libcalamares.globalstorage
    root = gs.value("rootMountPoint")
    desktops = gs.value("zenit_desktops") or "plasma"
    return execute(root, str(desktops), libcalamares.job.setprogress)
