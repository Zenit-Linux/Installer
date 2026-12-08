#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Zenit Linux – moduł Calamares „zenitnobash”: OSTATNIA, bezpieczna próba usunięcia basha z systemu docelowego.
#
# Zasada „jeśli niczego nie psuje”: `rpm -e bash` BEZ --nodeps. rpm odmawia usunięcia pakietu, którego wymaga cokolwiek
# innego (dracut, skrypty %post pakietów — każdy z `Requires: /bin/sh` albo `/bin/bash`), więc w praktyce usunięcie
# się powiedzie tylko wtedy, gdy nic w systemie już basha nie potrzebuje. Nigdy nie używamy --nodeps ani `zypper rm`
# (ten drugi usunąłby razem z bashem wszystko, co od niego zależy — w tym dracut, czyli aktualizacje jądra).
# Dodatkowo: test `rpm -e --test`, fish na miejscu (bez powłoki użytkownika nie ma jak się zalogować) oraz /bin/sh NIE należące
# do pakietu bash (na openSUSE należy — więc bez zainstalowania innej powłoki POSIX bash zostaje, i dobrze).
# Wynik zapisuje /etc/zenit/shell-status (dla zenit-diag i dla człowieka).
# Moduł stoi tuż przed umount — po initramfs, bootloaderze i sprzątaniu, więc nic w instalacji już basha nie używa.
# execute(root) nie zależy od Calamaresa (testy: tests/test_bridge.zsharp).

import os
import subprocess

try:
    import libcalamares
except ImportError:          # testy poza Calamaresem
    libcalamares = None


def _t(s):
    return s


def pretty_name():
    return _t("Bash")


def _log(level, msg):
    if libcalamares is not None:
        getattr(libcalamares.utils, level)("zenitnobash: " + msg)


def chroot_out(root, cmd):
    """(kod, wyjście) polecenia w chroocie; 127 gdy nie da się uruchomić."""
    try:
        p = subprocess.run(["chroot", root] + list(cmd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, errors="replace")
        return p.returncode, p.stdout
    except OSError as e:
        return 127, str(e)


def write_status(root, text):
    try:
        os.makedirs(root + "/etc/zenit", exist_ok=True)
        with open(root + "/etc/zenit/shell-status", "w", encoding="utf-8") as f:
            f.write(text.rstrip("\n") + "\n")
    except OSError as e:
        _log("warning", "/etc/zenit/shell-status: %s" % e)


def execute(root):
    if not root:
        return (_t("Błąd konfiguracji"), _t("Calamares nie podał rootMountPoint."))
    if chroot_out(root, ["rpm", "-q", "bash"])[0] != 0:
        write_status(root, "bash: nie jest zainstalowany\nfish: %s" % ("tak" if os.path.isfile(root + "/usr/bin/fish") else "NIE"))
        return None
    if not os.path.isfile(root + "/usr/bin/fish"):
        write_status(root, "bash: zostaje (fish niedostępny — nie ma czym go zastąpić)")
        _log("warning", "fish niedostępny — bash zostaje")
        return None
    rc, owner = chroot_out(root, ["rpm", "-qf", "/bin/sh"])
    if rc == 0 and owner.strip().startswith("bash-"):
        # /bin/sh należy do pakietu bash: bez innej powłoki POSIX (np. dash jako /bin/sh) system się nie uruchomi —
        # skrypty instalatora, Calamaresa i rpm używają #!/bin/sh
        write_status(root, "bash: zostaje (/bin/sh należy do pakietu bash; bez innej powłoki POSIX system by się nie uruchomił)")
        _log("warning", "bash zostaje: /bin/sh jest częścią pakietu bash")
        return None
    rc, out = chroot_out(root, ["rpm", "-e", "--test", "bash"])
    if rc != 0:
        why = " ".join(ln.strip() for ln in out.splitlines() if "is needed by" in ln or "jest wymagany" in ln)[:600]
        write_status(root, "bash: zostaje — wymagają go inne pakiety (usunięcie zepsułoby system: dracut/aktualizacje jądra, skrypty rpm)\n" + why)
        _log("warning", "bash zostaje w systemie (rpm -e --test odmówił): %s" % (why or out.strip()[:300]))
        return None
    rc, out = chroot_out(root, ["rpm", "-e", "bash"])
    if rc != 0:
        write_status(root, "bash: zostaje — rpm -e zakończył się kodem %d\n%s" % (rc, out.strip()[:400]))
        _log("warning", "rpm -e bash nie powiodło się (%d)" % rc)
        return None
    write_status(root, "bash: USUNIĘTY (nic go już nie wymagało)")
    _log("debug", "bash usunięty")
    return None


def run():
    gs = libcalamares.globalstorage
    root = gs.value("rootMountPoint") if gs.contains("rootMountPoint") else None
    return execute(root)
