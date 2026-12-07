#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Zenit Linux – moduł Calamares „zenitnvidia”.
#
# Uruchamiany po zenitapps (repozytoria i DNS w chroocie są gotowe), PRZED shellprocess@initramfs (initramfs powstaje już z modułami NVIDIA).
#   1. Wykrycie: /sys/bus/pci/devices/*  — producent 0x10de, klasa 0x03xx (VGA / 3D / Display). Brak karty → moduł nic nie robi.
#   2. Repozytorium NVIDIA (Tumbleweed/Slowroll: .../opensuse/tumbleweed, Leap: .../opensuse/leap/<wersja>), klucz GPG importowany automatycznie.
#   3. Dobór sterownika — OFICJALNIE przez dopasowanie PCI-ID: `zypper install-new-recommends --repo NVIDIA`. Pakiety sterownika (G07/G06/G05/G04,
#      „open” dla Turing+ lub zamknięty) deklarują Supplements: modalias(pci:v000010DE d<ID>…), więc zypper wybiera dokładnie ten, który
#      obsługuje wykrytą kartę (zob. https://en.opensuse.org/SDB:NVIDIA_drivers). /sys jest zamontowany w chroocie instalatora.
#   4. Zabezpieczenie: jeśli po kroku 3 nie ma żadnego pakietu sterownika, moduł sam sprawdza `zypper info --supplements` kolejnych generacji
#      względem modaliasu karty i instaluje pierwszą pasującą (x11-video-nvidiaG0N).
#   5. Konfiguracja: nouveau na czarną listę (modprobe + dracut), nvidia_drm modeset=1; laptopy hybrydowe (NVIDIA + Intel/AMD): suse-prime.
# Błąd NIE przerywa instalacji systemu: kończy się ostrzeżeniem i systemem ze sterownikiem nouveau (Mesa).
# Wyłączenie: parametr jądra zenit.nvidia=0 przy starcie live. Wynik: /etc/zenit/nvidia.
# execute(root, sys_root) nie zależy od Calamaresa (testy: tests/test_bridge.zsharp).

import fnmatch
import glob
import os
import platform
import re
import subprocess

try:
    import libcalamares
except ImportError:          # testy poza Calamaresem
    libcalamares = None

REPO_ALIAS = "NVIDIA"
ZYPPER = ["zypper", "--non-interactive", "--gpg-auto-import-keys"]
ZYPPER_OK = (0, 100, 101, 102, 103, 106)
GENERATIONS = ["G07", "G06", "G05", "G04"]
# pakiety, których Supplements zawierają modalias(...) kart danej generacji
SUPPLEMENT_PKGS = {
    "G07": ["nvidia-open-driver-G07-signed-kmp-default", "nvidia-driver-G07-kmp-default", "nvidia-video-G07", "nvidia-gl-G07"],
    "G06": ["nvidia-open-driver-G06-signed-kmp-default", "nvidia-driver-G06-kmp-default", "nvidia-video-G06", "nvidia-gl-G06"],
    "G05": ["nvidia-gfxG05-kmp-default", "x11-video-nvidiaG05", "nvidia-glG05"],
    "G04": ["nvidia-gfxG04-kmp-default", "x11-video-nvidiaG04", "nvidia-glG04"],
}


def _t(s):
    return s


def pretty_name():
    return _t("Sterowniki NVIDIA")


def _log(level, msg):
    if libcalamares is not None:
        getattr(libcalamares.utils, level)("zenitnvidia: " + msg)


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def detect_gpus(sys_root="/sys"):
    """Lista kart graficznych PCI: słowniki {vendor, device, cls, modalias, slot}. Klasa 0x03 = karty graficzne (VGA, 3D, Display)."""
    gpus = []
    for dev in sorted(glob.glob(sys_root + "/bus/pci/devices/*")):
        cls = _read(dev + "/class")
        if not cls.lower().startswith("0x03"):
            continue
        gpus.append({
            "slot": os.path.basename(dev),
            "vendor": _read(dev + "/vendor").lower().replace("0x", ""),
            "device": _read(dev + "/device").lower().replace("0x", ""),
            "cls": cls,
            "modalias": _read(dev + "/modalias"),
        })
    return gpus


def split_gpus(gpus):
    nv = [g for g in gpus if g["vendor"] == "10de"]
    other = [g for g in gpus if g["vendor"] != "10de"]
    return nv, other


def chroot_rc(root, cmd):
    try:
        return subprocess.call(["chroot", root] + list(cmd), stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    except OSError as e:
        _log("warning", "chroot %s: %s" % (" ".join(cmd), e))
        return 127


def chroot_out(root, cmd):
    try:
        p = subprocess.run(["chroot", root] + list(cmd), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=600)
        return p.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return ""


def os_release(root):
    d = {}
    for ln in _read(root + "/etc/os-release").splitlines():
        if "=" in ln and not ln.startswith("#"):
            k, v = ln.split("=", 1)
            d[k] = v.strip().strip('"')
    return d


def repo_url(root):
    """URL repozytorium NVIDIA dla bazy systemu docelowego (None = nieobsługiwana)."""
    osr = os_release(root)
    ident = (osr.get("ID", "") + " " + osr.get("ID_LIKE", "")).lower()
    if "leap" in ident:
        ver = osr.get("VERSION_ID", "")
        return "https://download.nvidia.com/opensuse/leap/%s" % ver if ver else None
    if "tumbleweed" in ident or "slowroll" in ident or "opensuse" in ident:
        return "https://download.nvidia.com/opensuse/tumbleweed"
    return None


def installed_driver_packages(root):
    out = chroot_out(root, ["rpm", "-qa", "--qf", "%{NAME}\\n", "x11-video-nvidia*", "nvidia-video-G*", "nvidia-gl*", "nvidia-driver-G*",
                            "nvidia-open-driver-G*", "nvidia-gfxG*"])
    return sorted({l.strip() for l in out.splitlines() if l.strip() and "no package" not in l})


def generation_of(pkgs):
    for p in pkgs:
        m = re.search(r"G0[4-9]", p)
        if m:
            return m.group(0)
    return ""


def supplement_patterns(root, pkg):
    """Wzorce modalias(...) z `zypper info --supplements PKG` (puste, gdy brak pakietu albo zypper nie zna opcji)."""
    out = chroot_out(root, ["zypper", "--non-interactive", "info", "--supplements", pkg])
    return re.findall(r"modalias\(([^)]*)\)", out)


def match_generation(root, modaliases):
    """Pierwsza generacja (od najnowszej), której pakiet deklaruje obsługę któregokolwiek z modaliasów kart. Zwraca '' gdy brak."""
    for gen in GENERATIONS:
        for pkg in SUPPLEMENT_PKGS[gen]:
            for pat in supplement_patterns(root, pkg):
                # Supplements łączą warunki przez „and”/„or”; sam wzorzec pci:v…d…sv*sd*bc03sc*i* porównujemy glob-em
                pat = pat.strip().split(" ")[0]
                if any(fnmatch.fnmatchcase(m.lower(), pat.lower()) for m in modaliases if m):
                    return gen
    return ""


def secure_boot_enabled():
    for f in glob.glob("/sys/firmware/efi/efivars/SecureBoot-*"):
        try:
            with open(f, "rb") as fh:
                return fh.read()[-1:] == b"\x01"
        except OSError:
            pass
    return False


def write_config(root, hybrid):
    os.makedirs(root + "/etc/modprobe.d", exist_ok=True)
    with open(root + "/etc/modprobe.d/zz-zenit-nvidia.conf", "w", encoding="utf-8") as f:
        f.write("# Zenit Linux — sterownik NVIDIA (generowane przez instalator)\nblacklist nouveau\noptions nouveau modeset=0\noptions nvidia_drm modeset=1\n")
    os.makedirs(root + "/etc/dracut.conf.d", exist_ok=True)
    with open(root + "/etc/dracut.conf.d/zz-zenit-nvidia.conf", "w", encoding="utf-8") as f:
        f.write('# Zenit Linux — nouveau nie trafia do initramfs, gdy działa sterownik NVIDIA\nomit_drivers+=" nouveau "\n')


def cmdline_disabled(cmdline_path="/proc/cmdline"):
    return "zenit.nvidia=0" in _read(cmdline_path).split()


def execute(root, sys_root="/sys", cmdline_path="/proc/cmdline"):
    """Zwraca None albo (tytuł, opis). Brak karty/sieci/pakietu to nie błąd instalacji."""
    if not root:
        return (_t("Błąd konfiguracji"), _t("Calamares nie podał rootMountPoint."))
    if cmdline_disabled(cmdline_path):
        _log("debug", "zenit.nvidia=0 — pomijam sterowniki NVIDIA")
        return None
    nv, other = split_gpus(detect_gpus(sys_root))
    if not nv:
        _log("debug", "nie wykryto karty NVIDIA")
        return None
    names = ["%s:%s" % (g["vendor"], g["device"]) for g in nv]
    _log("debug", "wykryto NVIDIA: %s%s" % (", ".join(names), " (+ inny GPU: hybryda)" if other else ""))

    if platform.machine() not in ("x86_64", "AMD64"):
        _log("warning", "sterowniki NVIDIA z repozytorium są instalowane tylko na x86_64 — pomijam")
        return None
    url = repo_url(root)
    if not url:
        _log("warning", "nieznana baza systemu — brak repozytorium NVIDIA, zostaje nouveau")
        return None
    if not os.path.exists(root + "/etc/resolv.conf"):
        _log("warning", "brak sieci w chroocie — bez sterownika NVIDIA, zostaje nouveau")
        return None

    chroot_rc(root, ZYPPER + ["removerepo", REPO_ALIAS])
    if chroot_rc(root, ZYPPER + ["addrepo", "--refresh", "--priority", "90", url, REPO_ALIAS]) != 0 \
            or chroot_rc(root, ZYPPER + ["refresh", REPO_ALIAS]) not in ZYPPER_OK:
        _log("warning", "nie można dodać/odświeżyć repozytorium %s — zostaje nouveau" % url)
        chroot_rc(root, ZYPPER + ["removerepo", REPO_ALIAS])
        return None

    # krok 3: oficjalne dopasowanie po PCI-ID (Supplements: modalias)
    rc = chroot_rc(root, ZYPPER + ["install-new-recommends", "--repo", REPO_ALIAS, "--auto-agree-with-licenses"])
    pkgs = installed_driver_packages(root)
    gen = generation_of(pkgs)
    method = "install-new-recommends"

    if rc not in ZYPPER_OK or not gen:
        # krok 4: własne dopasowanie modaliasów do Supplements generacji
        gen = match_generation(root, [g["modalias"] for g in nv])
        if gen:
            method = "modalias-match"
            chroot_rc(root, ZYPPER + ["install", "--recommends", "--auto-agree-with-licenses", "--repo", REPO_ALIAS, "x11-video-nvidia" + gen])
            pkgs = installed_driver_packages(root)
            gen = generation_of(pkgs)
    if not gen:
        _log("warning", "żadna generacja sterownika NVIDIA nie obsługuje karty %s — zostaje nouveau" % ", ".join(names))
        return None

    write_config(root, bool(other))
    if other:
        chroot_rc(root, ZYPPER + ["install", "--no-recommends", "suse-prime"])      # przełączanie GPU w laptopach hybrydowych
    if secure_boot_enabled() and not any("signed" in p for p in pkgs):
        _log("warning", "Secure Boot jest włączony, a zainstalowany sterownik (%s) nie jest podpisany — wyłącz Secure Boot albo zarejestruj klucz MOK" % gen)
    try:
        os.makedirs(root + "/etc/zenit", exist_ok=True)
        with open(root + "/etc/zenit/nvidia", "w", encoding="utf-8") as f:
            f.write("# Sterownik NVIDIA dobrany przez instalator\ngpus=%s\ngeneration=%s\nmethod=%s\nrepo=%s\npackages=%s\n"
                    % (",".join(names), gen, method, url, ",".join(pkgs)))
    except OSError as e:
        _log("warning", "/etc/zenit/nvidia: %s" % e)
    _log("debug", "sterownik NVIDIA %s (%s): %s" % (gen, method, ", ".join(pkgs)))
    return None


def run():
    gs = libcalamares.globalstorage
    root = gs.value("rootMountPoint") if gs.contains("rootMountPoint") else None
    return execute(root)
