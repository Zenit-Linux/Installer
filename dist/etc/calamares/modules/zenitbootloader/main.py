#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Zenit Linux – moduł Calamares „zenitbootloader”.
#
# Zastępuje wbudowany moduł `bootloader`, który kończył instalację komunikatem
#     The bootloader could not be installed. The installation command
#     grub2-install --target=x86_64-efi --efi-directory=/boot/efi --bootloader-id=zenit --force
#     returned error code 1.
# Przyczyny, które ten moduł usuwa (kolejno):
#   1. brak `efibootmgr` w systemie docelowym (zlb.toml: packages.recommends = false, a grub2-install wymaga go do
#      zapisu wpisu rozruchowego w NVRAM) — doinstalowywany przez zypper, a gdy się nie da, instalacja GRUB-a idzie
#      dalej z `--no-nvram`,
#   2. niezamontowany efivarfs w chroocie (/sys/firmware/efi/efivars) — montowany tutaj,
#   3. brak modułów GRUB dla platformy (grub2-x86_64-efi / grub2-i386-pc) — doinstalowywane,
#   4. firmware, które odrzuca zapis do NVRAM (część Dell/Lenovo/HP) — awaryjnie `--removable`
#      (EFI/BOOT/BOOTX64.EFI), więc komputer zawsze da się uruchomić,
#   5. niezamontowana partycja EFI — czytelny komunikat zamiast zapisu GRUB-a na dysk root.
# Błąd zawiera teraz końcówkę wyjścia każdej próby grub2-install (dotąd Calamares pokazywał tylko kod 1).
#
# Wartości domyślne pochodzą z /etc/zenit/distro.conf (BOOTLOADER_ID, DISTRO_NAME) systemu docelowego.
# execute() nie zależy od Calamaresa, dzięki czemu da się ją testować (tests/test_bootloader.py).

import glob
import os
import platform
import re
import shutil
import subprocess
from collections import deque

try:
    import libcalamares
except ImportError:          # testy poza Calamaresem
    libcalamares = None

DISTRO_CONF = "/etc/zenit/distro.conf"
HOST_EFI = "/sys/firmware/efi"

GRUB_INSTALL = "grub2-install"
GRUB_MKCONFIG = "grub2-mkconfig"
GRUB_CFG = "/boot/grub2/grub.cfg"
EFI_DIRECTORY = "/boot/efi"

# zypper: 100-103 = sukces z uwagami, 106 = pominięto niedostępne repozytorium (jak w zenitdesktopjob)
ZYPPER_OK = (0, 100, 101, 102, 103, 106)
ZYPPER = ["zypper", "--non-interactive", "--gpg-auto-import-keys"]

# platforma GRUB → (pakiet z modułami, nazwa pliku fallback EFI/BOOT/…)
EFI_TARGETS = {
    "x86_64-efi": ("grub2-x86_64-efi", "bootx64.efi"),
    "i386-efi": ("grub2-i386-efi", "bootia32.efi"),
    "arm64-efi": ("grub2-arm64-efi", "bootaa64.efi"),
}
# gdzie grub2-install (SUSE) zostawia obraz EFI w EFI/<id>/ — pierwszy istniejący jest kopiowany jako fallback
EFI_IMAGES = ("grubx64.efi", "grub.efi", "grubia32.efi", "grubaa64.efi")

_TAIL = deque(maxlen=14)


def _t(s):
    return s


def pretty_name():
    return _t("Instalacja programu rozruchowego (GRUB)")


def _log(level, msg):
    if libcalamares is not None:
        getattr(libcalamares.utils, level)("zenitbootloader: " + msg)


def warning(msg):
    _log("warning", msg)


def debug(msg):
    _log("debug", msg)


def target_call(root, cmd):
    """Polecenie w chroocie. Zwraca (kod, ostatnie linie wyjścia); wyjście trafia też do logu Calamaresa.
    127 = nie ma `chroot` albo polecenia."""
    argv = ["chroot", root] + list(cmd)
    debug("$ " + " ".join(cmd))
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                universal_newlines=True, errors="replace")
    except OSError as e:
        warning("nie można uruchomić %s: %s" % (" ".join(argv), e))
        return 127, str(e)
    _TAIL.clear()
    for line in proc.stdout:
        line = line.rstrip("\n")
        if line.strip():
            _TAIL.append(line)
            debug(line)
    proc.stdout.close()
    rc = proc.wait()
    return rc, "\n".join(_TAIL)


def host_call(cmd):
    """Polecenie na hoście (systemie live) — mount itp. Zwraca (kod, wyjście)."""
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, errors="replace")
    except OSError as e:
        return 127, str(e)
    return p.returncode, p.stdout.strip()


def read_distro_conf(path=None):
    """Czyta /etc/zenit/distro.conf (linie NAZWA="wartość") do słownika."""
    conf = {}
    try:
        with open(path or DISTRO_CONF, encoding="utf-8", errors="replace") as f:
            for raw in f:
                ln = raw.strip()
                eq = ln.find("=")
                if ln == "" or ln.startswith("#") or eq <= 0:
                    continue
                name = ln[:eq]
                if re.fullmatch(r"[A-Z_]+", name):
                    conf[name] = ln[eq + 1:].strip().strip('"')
    except OSError:
        pass
    return conf


def efi_id(conf):
    """Identyfikator wpisu EFI (katalog EFI/<id>): tylko znaki bezpieczne dla FAT i efibootmgr."""
    raw = conf.get("BOOTLOADER_ID") or conf.get("DISTRO_ID") or "zenit"
    clean = re.sub(r"[^A-Za-z0-9_-]", "", raw)
    return clean or "zenit"


def efi_target():
    """Platforma GRUB dla bieżącego firmware (x86_64-efi | i386-efi | arm64-efi)."""
    machine = platform.machine()
    if machine in ("aarch64", "arm64"):
        return "arm64-efi"
    try:
        with open(HOST_EFI + "/fw_platform_size", encoding="ascii") as f:
            if f.read().strip() == "32":
                return "i386-efi"       # 32-bitowy UEFI na 64-bitowym CPU (stare tablety/Atomy)
    except OSError:
        pass
    return "x86_64-efi"


def first_existing(root, paths):
    for p in paths:
        if os.path.exists(root + p):
            return p
    return None


def has_tool(root, name):
    return first_existing(root, ["/usr/sbin/" + name, "/usr/bin/" + name, "/sbin/" + name, "/bin/" + name]) is not None


def has_grub_modules(root, target):
    return first_existing(root, ["/usr/share/grub2/" + target, "/usr/lib/grub2/" + target,
                                 "/usr/lib/grub/" + target]) is not None


def zypper_install(root, pkgs):
    rc, out = target_call(root, ZYPPER + ["install", "--no-recommends", "--auto-agree-with-licenses"] + list(pkgs))
    if rc not in ZYPPER_OK:
        warning("zypper install %s → %d: %s" % (" ".join(pkgs), rc, out.replace("\n", " | ")))
    return rc in ZYPPER_OK


def ensure_package_for(root, present, pkgs):
    """Doinstalowuje pakiety, gdy `present` (callable) zwraca False. Zwraca stan po próbie."""
    if present():
        return True
    zypper_install(root, pkgs)
    return present()


def is_mounted(path):
    return os.path.ismount(path)


def ensure_efivars(root, mounted=None):
    """Zapewnia /sys/firmware/efi/efivars w chroocie (grub2-install/efibootmgr zapisują tam wpis rozruchowy).
    Zwraca True, gdy efivarfs jest dostępny."""
    mounted = mounted or is_mounted
    dst = root + "/sys/firmware/efi/efivars"
    if not os.path.isdir(HOST_EFI + "/efivars"):
        return False                      # system live nie dał dostępu do zmiennych EFI (np. jądro bez efivarfs)
    if mounted(dst):
        return True
    try:
        os.makedirs(dst, exist_ok=True)
    except OSError as e:
        warning("nie można utworzyć %s: %s" % (dst, e))
        return False
    rc, out = host_call(["mount", "-t", "efivarfs", "efivarfs", dst])
    if rc != 0:
        rc, out = host_call(["mount", "--bind", HOST_EFI + "/efivars", dst])
    if rc != 0:
        warning("nie udało się zamontować efivarfs w %s: %s" % (dst, out))
    return rc == 0


def secure_boot_enabled():
    """Czy system live działa z włączonym Secure Boot (zmienna SecureBoot-…, ostatni bajt = 1)."""
    for p in glob.glob(HOST_EFI + "/efivars/SecureBoot-*"):
        try:
            with open(p, "rb") as f:
                data = f.read()
            return len(data) >= 5 and data[-1] == 1
        except OSError:
            pass
    return False


def set_default_grub(root, distributor):
    """/etc/default/grub: dopisuje GRUB_DISTRIBUTOR, gdy go nie ma (nazwa pozycji w menu GRUB). Resztę zostawia."""
    path = root + "/etc/default/grub"
    text = ""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        pass
    if re.search(r"(?m)^\s*GRUB_DISTRIBUTOR=\S", text) or not distributor:
        return
    line = 'GRUB_DISTRIBUTOR="%s"' % distributor.replace('"', "")
    if re.search(r"(?m)^\s*GRUB_DISTRIBUTOR=", text):
        text = re.sub(r"(?m)^\s*GRUB_DISTRIBUTOR=.*$", line, text)
    else:
        text = text + ("" if text.endswith("\n") or not text else "\n") + line + "\n"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    except OSError as e:
        warning("nie można zapisać %s: %s" % (path, e))


def esp_dirs(esp):
    """Katalog EFI na partycji ESP (FAT jest nieczuły na wielkość liter, ale zachowujemy istniejącą pisownię)."""
    for name in ("EFI", "efi"):
        if os.path.isdir(os.path.join(esp, name)):
            return os.path.join(esp, name)
    return os.path.join(esp, "EFI")


def install_efi_fallback(esp, bid, target):
    """Kopiuje obraz GRUB z EFI/<id>/ do EFI/BOOT/BOOT<ARCH>.EFI (ścieżka, którą firmware uruchamia bez wpisu w NVRAM).
    Zwraca True, gdy fallback istnieje po wywołaniu."""
    efi = esp_dirs(esp)
    fname = EFI_TARGETS[target][1]
    boot = None
    for name in ("BOOT", "boot"):
        if os.path.isdir(os.path.join(efi, name)):
            boot = os.path.join(efi, name)
            break
    if boot is None:
        boot = os.path.join(efi, "BOOT")
    for existing in os.listdir(boot) if os.path.isdir(boot) else []:
        if existing.lower() == fname:
            return True
    src = None
    for d in (bid, bid.lower(), bid.upper()):
        for img in EFI_IMAGES:
            p = os.path.join(efi, d, img)
            if os.path.isfile(p):
                src = p
                break
        if src:
            break
    if src is None:
        return False
    try:
        os.makedirs(boot, exist_ok=True)
        shutil.copyfile(src, os.path.join(boot, fname.upper()))
        # grub.cfg obok obrazu (obraz szuka konfiguracji we własnym katalogu)
        cfg = os.path.join(os.path.dirname(src), "grub.cfg")
        if os.path.isfile(cfg):
            shutil.copyfile(cfg, os.path.join(boot, "grub.cfg"))
        return True
    except OSError as e:
        warning("fallback EFI/BOOT: %s" % e)
        return False


def esp_disk_and_part(esp):
    """(/dev/dysk, numer_partycji) partycji zamontowanej w `esp` — dla ręcznej rejestracji w efibootmgr."""
    rc, src = host_call(["findmnt", "-no", "SOURCE", esp])
    if rc != 0 or not src.startswith("/dev/"):
        return None
    name = os.path.basename(os.path.realpath(src))
    try:
        with open("/sys/class/block/%s/partition" % name, encoding="ascii") as f:
            part = f.read().strip()
        disk = os.path.basename(os.path.dirname(os.path.realpath("/sys/class/block/%s" % name)))
    except OSError:
        return None
    return "/dev/" + disk, part


def register_boot_entry(root, esp, bid, label, target):
    """Wpis w NVRAM po instalacji z --no-nvram (best effort). Błąd to tylko ostrzeżenie — jest fallback EFI/BOOT."""
    if not has_tool(root, "efibootmgr"):
        return False
    dp = esp_disk_and_part(esp)
    if dp is None:
        return False
    efi = esp_dirs(esp)
    loader = None
    for img in EFI_IMAGES:
        if os.path.isfile(os.path.join(efi, bid, img)):
            loader = "\\EFI\\%s\\%s" % (bid, img)
            break
    if loader is None:
        return False
    rc, out = target_call(root, ["efibootmgr", "--create", "--disk", dp[0], "--part", dp[1],
                                 "--loader", loader, "--label", label])
    if rc != 0:
        warning("efibootmgr --create → %d: %s" % (rc, out.replace("\n", " | ")))
    return rc == 0


def format_failure(attempts):
    """Treść błędu z końcówką wyjścia każdej próby (zamiast samego „error code 1”)."""
    parts = []
    for cmd, rc, out in attempts:
        parts.append("$ %s\n(kod %d)\n%s" % (" ".join(cmd), rc, out or "(brak wyjścia)"))
    return "\n\n".join(parts)


def run_grub_install(root, argv_list):
    """Próbuje kolejno warianty grub2-install; zwraca (indeks_udanego | None, lista prób)."""
    attempts = []
    for i, argv in enumerate(argv_list):
        rc, out = target_call(root, argv)
        attempts.append((argv, rc, out))
        if rc == 0:
            return i, attempts
        warning("%s → kod %d (próba %d/%d)" % (" ".join(argv), rc, i + 1, len(argv_list)))
    return None, attempts


def make_config(root, mkconfig, cfg_path):
    os.makedirs(os.path.dirname(root + cfg_path), exist_ok=True)
    rc, out = target_call(root, [mkconfig, "-o", cfg_path])
    return rc, out


def install_efi(root, conf, set_progress):
    bid = efi_id(conf)
    target = efi_target()
    esp = root + EFI_DIRECTORY
    label = conf.get("DISTRO_NAME") or "Zenit Linux"

    if not is_mounted(esp):
        return (_t("Partycja systemowa EFI nie jest zamontowana"),
                _t("Katalog %s nie jest punktem montowania partycji EFI (ESP). Bez niej GRUB zostałby zapisany na "
                   "dysku systemu i komputer by się nie uruchomił. Wróć do wyboru partycji i oznacz partycję "
                   "FAT32 (min. 300 MB) jako punkt montowania /boot/efi z flagą „esp”.") % EFI_DIRECTORY)

    set_progress(0.05)
    pkg = EFI_TARGETS[target][0]
    if not ensure_package_for(root, lambda: has_tool(root, GRUB_INSTALL) or has_tool(root, "grub-install"), ["grub2"]):
        return (_t("Brak GRUB-a w systemie docelowym"), _t("Nie ma polecenia %s, a doinstalowanie pakietu grub2 "
                "się nie powiodło (sprawdź połączenie z internetem).") % GRUB_INSTALL)
    if not ensure_package_for(root, lambda: has_grub_modules(root, target), [pkg]):
        return (_t("Brak modułów GRUB dla UEFI"),
                _t("W systemie docelowym nie ma modułów GRUB dla platformy %s, a pakiet %s nie dał się "
                   "doinstalować (sprawdź połączenie z internetem).") % (target, pkg))
    have_efibootmgr = ensure_package_for(root, lambda: has_tool(root, "efibootmgr"), ["efibootmgr"])
    if not have_efibootmgr:
        warning("brak efibootmgr — GRUB zostanie zainstalowany z --no-nvram (bez wpisu w NVRAM)")
    efivars = ensure_efivars(root)
    if not efivars:
        warning("brak dostępu do efivars — GRUB zostanie zainstalowany z --no-nvram")
    set_progress(0.25)

    set_default_grub(root, label)

    base = [GRUB_INSTALL, "--target=" + target, "--efi-directory=" + EFI_DIRECTORY, "--bootloader-id=" + bid, "--force"]
    attempts_argv = []
    if have_efibootmgr and efivars:
        attempts_argv.append(base)                                 # identycznie jak wbudowany moduł Calamaresa
    attempts_argv.append(base + ["--no-nvram"])                    # bez efibootmgr/efivars
    attempts_argv.append([GRUB_INSTALL, "--target=" + target, "--efi-directory=" + EFI_DIRECTORY,
                          "--removable", "--force"])               # EFI/BOOT/BOOTX64.EFI — działa na każdym firmware
    ok, attempts = run_grub_install(root, attempts_argv)
    if ok is None:
        return (_t("Nie udało się zainstalować programu rozruchowego (GRUB, UEFI)"),
                _t("Żadna z prób grub2-install nie powiodła się:\n\n%s") % format_failure(attempts))
    used = attempts_argv[ok]
    set_progress(0.6)

    # fallback EFI/BOOT (także gdy firmware zgubi wpis z NVRAM — częste na Dell po aktualizacji BIOS-u)
    if "--removable" not in used and conf.get("INSTALL_EFI_FALLBACK", "yes") != "no":
        if not install_efi_fallback(esp, bid, target):
            warning("nie utworzono EFI/BOOT/%s" % EFI_TARGETS[target][1])
    if "--no-nvram" in used and have_efibootmgr and efivars:
        register_boot_entry(root, esp, bid, label, target)

    rc, out = make_config(root, GRUB_MKCONFIG, GRUB_CFG)
    if rc != 0:
        return (_t("Nie udało się wygenerować konfiguracji GRUB"),
                _t("%s -o %s zakończył się kodem %d:\n\n%s") % (GRUB_MKCONFIG, GRUB_CFG, rc, out))
    set_progress(0.85)

    # Secure Boot: openSUSE używa shim-install (podpisany shim + grub). Błąd nie przerywa — GRUB już stoi.
    if secure_boot_enabled() and has_tool(root, "shim-install"):
        rc, out = target_call(root, ["shim-install", "--config-file=" + GRUB_CFG])
        if rc != 0:
            warning("shim-install → %d: %s" % (rc, out.replace("\n", " | ")))
    set_progress(1.0)
    return None


def install_bios(root, conf, device, set_progress):
    if not device:
        return (_t("Brak dysku dla programu rozruchowego"),
                _t("Calamares nie podał urządzenia, na którym ma być zainstalowany GRUB (BIOS/MBR)."))
    set_default_grub(root, conf.get("DISTRO_NAME") or "Zenit Linux")
    if not ensure_package_for(root, lambda: has_grub_modules(root, "i386-pc"), ["grub2-i386-pc"]):
        return (_t("Brak modułów GRUB dla BIOS"),
                _t("Nie ma modułów GRUB i386-pc, a pakiet grub2-i386-pc nie dał się doinstalować."))
    set_progress(0.3)
    argv = [GRUB_INSTALL, "--target=i386-pc", "--force", device]
    ok, attempts = run_grub_install(root, [argv, argv[:-1] + ["--skip-fs-probe", device]])
    if ok is None:
        return (_t("Nie udało się zainstalować programu rozruchowego (GRUB, BIOS)"),
                _t("Żadna z prób grub2-install nie powiodła się:\n\n%s") % format_failure(attempts))
    set_progress(0.7)
    rc, out = make_config(root, GRUB_MKCONFIG, GRUB_CFG)
    if rc != 0:
        return (_t("Nie udało się wygenerować konfiguracji GRUB"),
                _t("%s -o %s zakończył się kodem %d:\n\n%s") % (GRUB_MKCONFIG, GRUB_CFG, rc, out))
    set_progress(1.0)
    return None


def execute(root, firmware, device=None, set_progress=lambda p: None):
    """Rdzeń modułu (bez Calamaresa). firmware: "efi" | "bios". Zwraca None albo (tytuł, opis)."""
    if not root:
        return (_t("Błąd konfiguracji"), _t("Calamares nie podał rootMountPoint."))
    conf = read_distro_conf(root + "/etc/zenit/distro.conf")
    if str(firmware).lower() == "efi":
        return install_efi(root, conf, set_progress)
    return install_bios(root, conf, device, set_progress)


def _gs_get(gs, key):
    try:
        if not gs.contains(key):
            return None
    except AttributeError:
        pass
    return gs.value(key)


def run():
    gs = libcalamares.globalstorage
    root = _gs_get(gs, "rootMountPoint")
    firmware = _gs_get(gs, "firmwareType") or ("efi" if os.path.isdir(HOST_EFI) else "bios")
    device = None
    bl = _gs_get(gs, "bootLoader")
    if isinstance(bl, dict):
        device = bl.get("installPath")
    return execute(root, firmware, device, libcalamares.job.setprogress)
