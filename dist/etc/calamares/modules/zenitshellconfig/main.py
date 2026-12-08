#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Zenit Linux – moduł Calamares „zenitshellconfig”: gotowa konfiguracja fish i fastfetch (repozytorium Zenit-Linux/shell-config).
#
# Robi to samo, co `zsi install.zsharp --system --skip-packages --skip-shell` z tamtego repozytorium (kopiuje fish/ i fastfetch/
# do ~/.config), ale natywnie w Pythonie — instalator Z# wymaga zsi, sudo i $SUDO_USER, a tu pracujemy jako root na zamontowanym
# systemie docelowym. Pakiety fish/fastfetch i powłokę logowania ustawia wcześniejszy moduł zenitshell.
#
# Źródło: NAJNOWSZY stan gałęzi main z GitHuba (tarball z codeload.github.com — zmiany w shell-config trafiają do kolejnych instalacji
# bez edycji instalatora); gdy sieć zawiedzie — migawka z obrazu (/usr/share/zenit/shell-config).
# Cele: /etc/skel/.config (przyszli użytkownicy), /root/.config i ~/.config konta z instalatora (GS `username`) — z właścicielem plików.
# Plik identyczny jest pomijany; różniący się trafia najpierw do kopii `nazwa.zenit-bak-RRRRMMDD-GGMMSS` (jak w install.zsharp).
# Błąd nie przerywa instalacji: konfiguracja to wygoda, nie warunek działania systemu.
# execute(root, user) nie zależy od Calamaresa (testy: tests/test_bridge.zsharp).

import io
import os
import posixpath
import shutil
import tarfile
import time
import urllib.request

try:
    import libcalamares
except ImportError:          # testy poza Calamaresem
    libcalamares = None

URL = "https://codeload.github.com/Zenit-Linux/shell-config/tar.gz/refs/heads/main"
SNAPSHOT = "/usr/share/zenit/shell-config"
DIRS = ("fish", "fastfetch")
MUST_HAVE = ("fish/config.fish", "fastfetch/config.jsonc")
MAX_BYTES = 20 * 1024 * 1024


def _t(s):
    return s


def pretty_name():
    return _t("Konfiguracja fish i fastfetch")


def _log(level, msg):
    if libcalamares is not None:
        getattr(libcalamares.utils, level)("zenitshellconfig: " + msg)


def valid_tree(path):
    return all(os.path.isfile(os.path.join(path, f)) for f in MUST_HAVE)


def download(dest, url=URL, timeout=30):
    """Pobiera tarball repozytorium i rozpakowuje TYLKO fish/ i fastfetch/ (zwykłe pliki, bez wyjścia poza katalog) do dest.
    Zwraca dest albo None."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            data = r.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            _log("warning", "archiwum shell-config za duże — pomijam")
            return None
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
            for m in tf.getmembers():
                parts = posixpath.normpath(m.name).split("/")[1:]       # pierwszy element = katalog główny archiwum
                if not m.isfile() or len(parts) < 2 or parts[0] not in DIRS or ".." in parts:
                    continue
                out = os.path.join(dest, *parts)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                f = tf.extractfile(m)
                with open(out, "wb") as fh:
                    shutil.copyfileobj(f, fh)
        return dest if valid_tree(dest) else None
    except Exception as e:           # sieć, archiwum, system plików — wszystko to „spróbuj migawki”
        _log("warning", "pobieranie shell-config nie powiodło się: %s" % e)
        return None


def collect(src):
    """[(ścieżka źródłowa, ścieżka względem ~/.config)] dla fish/ i fastfetch/."""
    out = []
    for d in DIRS:
        base = os.path.join(src, d)
        for dirpath, _dirs, files in os.walk(base):
            for n in sorted(files):
                p = os.path.join(dirpath, n)
                out.append((p, os.path.relpath(p, src)))
    return sorted(out, key=lambda x: x[1])


def _same(a, b):
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            return fa.read() == fb.read()
    except OSError:
        return False


def _mkdirs_owned(path, stop, owner):
    """Tworzy brakujące katalogi od `stop` w dół; nowo utworzone dostają właściciela (owner = (uid, gid) albo None)."""
    todo = []
    p = path
    while p and not os.path.isdir(p) and p != stop and len(p) > len(stop):
        todo.append(p)
        p = os.path.dirname(p)
    for d in reversed(todo):
        os.mkdir(d)
        os.chmod(d, 0o755)
        if owner:
            os.chown(d, owner[0], owner[1])


def deploy(pairs, cfg_dir, owner, stamp, stop):
    """Kopiuje pary do cfg_dir. Zwraca (nowe, zmienione, bez_zmian)."""
    n_new = n_upd = n_same = 0
    for src, rel in pairs:
        dst = os.path.join(cfg_dir, rel)
        existed = os.path.lexists(dst)
        if existed and _same(src, dst):
            n_same += 1
            continue
        _mkdirs_owned(os.path.dirname(dst), stop, owner)
        if existed:
            os.rename(dst, dst + ".zenit-bak-" + stamp)
            n_upd += 1
        else:
            n_new += 1
        shutil.copyfile(src, dst)
        os.chmod(dst, 0o644)
        if owner:
            os.chown(dst, owner[0], owner[1])
    return n_new, n_upd, n_same


def user_entry(root, name):
    """(uid, gid, home) z /etc/passwd systemu docelowego albo None."""
    try:
        with open(root + "/etc/passwd", encoding="utf-8", errors="replace") as f:
            for ln in f:
                p = ln.rstrip("\n").split(":")
                if len(p) >= 6 and p[0] == name:
                    return int(p[2]), int(p[3]), p[5]
    except (OSError, ValueError):
        pass
    return None


def execute(root, user="", url=URL, snapshot=SNAPSHOT, live_root="/", workdir=None):
    """Zwraca None (zawsze — błędy są ostrzeżeniami)."""
    if not root:
        return (_t("Błąd konfiguracji"), _t("Calamares nie podał rootMountPoint."))
    tmp = workdir or os.path.join(root, "tmp", "zenit-shell-config.%d" % os.getpid())
    src = None
    try:
        os.makedirs(tmp, exist_ok=True)
        src = download(os.path.join(tmp, "dl"), url)
        origin = "GitHub (main)"
        if src is None:
            snap = live_root.rstrip("/") + snapshot
            if valid_tree(snap):
                src, origin = snap, "migawka z obrazu"
                _log("warning", "używam migawki konfiguracji z obrazu")
        if src is None:
            _log("warning", "brak konfiguracji fish/fastfetch (ani z GitHuba, ani z migawki) — pomijam")
            return None
        pairs = collect(src)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        targets = [(root + "/etc/skel/.config", None, root + "/etc/skel")]
        if os.path.isdir(root + "/root"):
            targets.append((root + "/root/.config", (0, 0), root + "/root"))
        ent = user_entry(root, user) if user else None
        if ent:
            uid, gid, home = ent
            if os.path.isdir(root + home):
                targets.append((root + home + "/.config", (uid, gid), root + home))
        for cfg, owner, base in targets:
            try:
                _mkdirs_owned(cfg, base, owner)
                n = deploy(pairs, cfg, owner, stamp, cfg)
                _log("debug", "%s: nowe %d, zmienione %d, bez zmian %d (źródło: %s)" % ((cfg[len(root):],) + n + (origin,)))
            except OSError as e:
                _log("warning", "%s: %s" % (cfg[len(root):], e))
    except Exception as e:           # moduł nie może zatrzymać instalacji
        _log("warning", "nieoczekiwany błąd: %s" % e)
    finally:
        if not workdir:
            shutil.rmtree(tmp, ignore_errors=True)
    return None


def run():
    gs = libcalamares.globalstorage
    root = gs.value("rootMountPoint") if gs.contains("rootMountPoint") else None
    user = gs.value("username") if gs.contains("username") else ""
    return execute(root, str(user or ""))
