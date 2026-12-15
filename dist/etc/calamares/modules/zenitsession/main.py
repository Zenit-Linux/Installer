#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Zenit Linux – moduł Calamares „zenitsession”.
#
# Uruchamiany PO zenitdesktopjob (i zenitblue), PRZED zenitwallpaper. Dla każdego wybranego środowiska (/etc/zenit/desktops):
#   1. sprawdza wymagane programy z katalogu (`required_bins`) i brakujące doinstalowuje PO ŚCIEŻCE PLIKU
#      (`zypper install /usr/bin/cosmic-comp` — zypper sam znajduje pakiet; nie zależy od nazw pakietów/patternów w danej bazie),
#   2. gdy brak pliku sesji (np. LXDE: pusta lista pakietów = brak wpisu w SDDM), próbuje listy zapasowej, a na końcu generuje
#      plik sesji z `session_fallback` (jeśli program sesji istnieje),
#   3. w środowiskach z `wrap: true` przepisuje `Exec=` w pliku sesji na `/usr/bin/zenit-session ID polecenie…` (log sesji w
#      ~/.cache/zenit/session-ID.log, XDG_RUNTIME_DIR, D-Bus, renderowanie programowe, tapeta, restart Cinnamona w trybie 2D),
#      oryginał zostaje jako *.zenit-orig,
#   4. zapisuje raport /etc/zenit/desktops-report i kopiuje siebie do /usr/lib/zenit/session-fix.py (dla `zenit-session-fix`).
# Błąd tego modułu NIE przerywa instalacji (to naprawa) — kończy się ostrzeżeniami w logu i raportem.
# Wywołanie ręczne w działającym systemie:  sudo zenit-session-fix [--install] [--root /]
# execute(root) nie zależy od Calamaresa (testy: tests/test_bridge.zsharp).

import json
import os
import re
import shutil
import subprocess
import sys

try:
    import libcalamares
except ImportError:          # testy poza Calamaresem / wywołanie ręczne
    libcalamares = None

HERE = os.path.dirname(os.path.abspath(__file__))
WRAPPER = "/usr/bin/zenit-session"
SESSION_DIRS = ("xsessions", "wayland-sessions")
ZYPPER = ["zypper", "--non-interactive", "--gpg-auto-import-keys"]
ZYPPER_OK = (0, 100, 101, 102, 103, 106)
SELF_COPY = "/usr/lib/zenit/session-fix.py"


def _t(s):
    return s


def pretty_name():
    return _t("Sesje środowisk graficznych")


def _log(level, msg):
    if libcalamares is not None:
        getattr(libcalamares.utils, level)("zenitsession: " + msg)
    else:
        sys.stderr.write("zenitsession: %s\n" % msg)


def chroot_rc(root, cmd):
    argv = list(cmd) if root in ("", "/") else ["chroot", root] + list(cmd)
    try:
        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, errors="replace")
    except OSError as e:
        _log("warning", "%s: %s" % (" ".join(argv), e))
        return 127
    for line in p.stdout:
        if line.strip():
            _log("debug", line.rstrip("\n"))
    p.stdout.close()
    return p.wait()


def load_catalogue(path=None):
    path = path or os.path.join(HERE, "..", "zenitdesktopjob", "desktops.json")
    if not os.path.isfile(path):
        path = "/etc/calamares/modules/zenitdesktopjob/desktops.json"
    with open(path, encoding="utf-8") as f:
        return {d["id"]: d for d in json.load(f)["desktops"]}


def chosen_desktops(root):
    try:
        with open(root + "/etc/zenit/desktops", encoding="utf-8") as f:
            return [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    except OSError:
        return []


def find_session_files(root, d):
    """Ścieżki plików sesji środowiska (xsessions + wayland-sessions) o nazwie z katalogu."""
    out = []
    name = d.get("session")
    if not name:
        return out
    for sd in SESSION_DIRS:
        p = "%s/usr/share/%s/%s" % (root.rstrip("/"), sd, name)
        if os.path.isfile(p):
            out.append(p)
    return out


def install_by_path(root, paths):
    """Instaluje pakiety dostarczające brakujące pliki (zypper install /ścieżka). Zwraca listę nadal brakujących."""
    missing = [p for p in paths if not os.path.exists(root.rstrip("/") + p)]
    for p in missing:
        rc = chroot_rc(root, ZYPPER + ["install", "--no-recommends", p])
        if rc not in ZYPPER_OK:
            _log("warning", "zypper install %s zwrócił %d" % (p, rc))
    return [p for p in paths if not os.path.exists(root.rstrip("/") + p)]


def install_packages(root, pkgs):
    for p in pkgs:
        spec = p.split("|")[0].strip()
        if spec.startswith("pattern:"):
            continue
        chroot_rc(root, ZYPPER + ["install", "--no-recommends", spec])


def generate_session(root, d):
    """Tworzy plik sesji z session_fallback (jeśli program sesji istnieje). Zwraca ścieżkę albo None."""
    fb = d.get("session_fallback")
    if not fb:
        return None
    try_exec = fb.get("try_exec", "")
    if try_exec and not os.path.exists(root.rstrip("/") + try_exec):
        return None
    # exec: alternatywy „a|b” — pierwsza, której program istnieje
    cmd = None
    for alt in str(fb.get("exec", "")).split("|"):
        alt = alt.strip()
        if not alt:
            continue
        prog = alt.split()[0]
        found = any(os.path.exists("%s%s/%s" % (root.rstrip("/"), bd, prog)) for bd in ("/usr/bin", "/usr/sbin", "/usr/local/bin", "/bin"))
        if found or prog.startswith("/"):
            cmd = alt
            break
    if cmd is None:
        return None
    dr = "%s/usr/share/%s" % (root.rstrip("/"), fb.get("dir", "xsessions"))
    os.makedirs(dr, exist_ok=True)
    path = os.path.join(dr, fb.get("file") or d["session"])
    lines = ["[Desktop Entry]", "Name=%s" % fb.get("name", d["id"]), "Comment=%s" % fb.get("comment", ""),
             "Exec=%s" % cmd, "TryExec=%s" % (try_exec or cmd.split()[0]), "Type=Application"]
    if fb.get("desktop_names"):
        lines.append("DesktopNames=%s" % fb["desktop_names"])
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(path, 0o644)
    return path


def wrap_session_file(path, sid):
    """Exec=… → Exec=/usr/bin/zenit-session SID …  (idempotentne; oryginał w *.zenit-orig). True, gdy zmieniono."""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    out, changed = [], False
    for ln in text.split("\n"):
        m = re.match(r"^Exec\s*=\s*(.*)$", ln)
        if m and WRAPPER not in m.group(1) and m.group(1).strip():
            out.append("Exec=%s %s %s" % (WRAPPER, sid, m.group(1).strip()))
            changed = True
        else:
            out.append(ln)
    if not changed:
        return False
    orig = path + ".zenit-orig"
    if not os.path.exists(orig):
        shutil.copy2(path, orig)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    return True


def ensure_helpers(root, live_root):
    """zenit-session i skrypty pomocnicze muszą być w systemie docelowym (unpackfs je kopiuje; zapas: system live)."""
    live = live_root.rstrip("/")
    for rel in (WRAPPER, "/usr/bin/zenit-session-fix", "/usr/bin/zenit-wallpaper"):
        dst, src = root.rstrip("/") + rel, live + rel
        if not os.path.isfile(dst) and os.path.isfile(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        if os.path.isfile(dst):
            os.chmod(dst, 0o755)
    skel_src, skel_dst = live + "/usr/share/zenit/session", root.rstrip("/") + "/usr/share/zenit/session"
    if os.path.isdir(skel_src) and not os.path.isdir(skel_dst):
        shutil.copytree(skel_src, skel_dst)
    return os.path.isfile(root.rstrip("/") + WRAPPER)


def execute(root, live_root="/", catalogue=None, desktops=None, install=True):
    """Zwraca None (zawsze; to naprawa, nie warunek instalacji)."""
    if not root:
        return (_t("Błąd konfiguracji"), _t("Calamares nie podał rootMountPoint."))
    cat = catalogue if catalogue is not None else load_catalogue()
    ids = desktops if desktops is not None else chosen_desktops(root)
    have_wrapper = ensure_helpers(root, live_root)
    if not have_wrapper:
        _log("warning", "brak %s — sesje nie zostaną opakowane" % WRAPPER)
    report = ["# Raport sesji środowisk (zenitsession). Log sesji: ~/.cache/zenit/session-ID.log"]
    for did in ids:
        d = cat.get(did)
        if d is None or d.get("placeholder") or not d.get("session"):
            continue
        status = []
        if install and d.get("required_bins"):
            still = install_by_path(root, d["required_bins"])
            if still:
                status.append("brak programów: " + " ".join(still))
        files = find_session_files(root, d)
        if not files and install and d.get("fallback"):
            install_packages(root, d["fallback"])
            files = find_session_files(root, d)
        if not files:
            g = generate_session(root, d)
            if g:
                files = [g]
                status.append("plik sesji wygenerowany")
        if not files:
            status.append("BRAK PLIKU SESJI %s" % d["session"])
            _log("warning", "%s: brak pliku sesji %s — środowisko nie pojawi się w SDDM" % (did, d["session"]))
        elif d.get("wrap") and have_wrapper:
            for f in files:
                try:
                    if wrap_session_file(f, d.get("session_id") or did):
                        status.append("opakowano " + os.path.basename(f))
                except OSError as e:
                    _log("warning", "%s: %s" % (f, e))
        report.append("%s: %s" % (did, "; ".join(status) or "ok"))
    try:
        os.makedirs(root.rstrip("/") + "/etc/zenit", exist_ok=True)
        with open(root.rstrip("/") + "/etc/zenit/desktops-report", "w", encoding="utf-8") as f:
            f.write("\n".join(report) + "\n")
        dst = root.rstrip("/") + SELF_COPY
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.abspath(__file__) != os.path.abspath(dst):
            shutil.copy2(os.path.abspath(__file__), dst)
        cdst = os.path.dirname(dst) + "/desktops.json"
        csrc = os.path.join(HERE, "..", "zenitdesktopjob", "desktops.json")
        if os.path.isfile(csrc) and not os.path.isfile(cdst):
            shutil.copy2(csrc, cdst)
    except OSError as e:
        _log("warning", "raport/kopia: %s" % e)
    return None


def run():
    # To moduł naprawczy: żaden wyjątek stąd nie może przerwać instalacji (Calamares pokazałby okno błędu).
    try:
        gs = libcalamares.globalstorage
        root = gs.value("rootMountPoint") if gs.contains("rootMountPoint") else None
        return execute(root, "/")
    except Exception as e:      # noqa: BLE001
        _log("warning", "nieoczekiwany wyjątek (pomijam, instalacja trwa dalej): %r" % (e,))
        return None


def main(argv):
    root, install = "/", False
    i = 0
    while i < len(argv):
        if argv[i] == "--root" and i + 1 < len(argv):
            root = argv[i + 1]; i += 1
        elif argv[i] == "--install":
            install = True
        i += 1
    cpath = "/usr/lib/zenit/desktops.json"
    cat = load_catalogue(cpath if os.path.isfile(cpath) else None)
    execute(root, "/", cat, None, install)
    try:
        sys.stdout.write(open(root.rstrip("/") + "/etc/zenit/desktops-report", encoding="utf-8").read())
    except OSError:
        pass
    return 0


# UWAGA: Calamares wykonuje main.py jako `__main__` (i bez sys.argv) — wcześniejszy goły
# `if __name__ == "__main__": sys.exit(main(sys.argv[1:]))` odpalał się już przy ładowaniu modułu i kończył się wyjątkiem
# („Niepoprawny główny plik skryptu … zgłosił wyjątek”). Tryb CLI (zenit-session-fix) działa tylko poza Calamaresem.
if __name__ == "__main__" and libcalamares is None:
    sys.exit(main(list(getattr(sys, "argv", [])[1:])))
