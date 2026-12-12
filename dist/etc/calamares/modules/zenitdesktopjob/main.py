#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Zenit Linux – moduł Calamares „zenitdesktopjob”.
#
# Instaluje wybrane środowiska graficzne w docelowym systemie (zypper) i konfiguruje display manager.
# Wybór pochodzi z wbudowanego modułu packagechooser@zenitdesktop (Global Storage: packagechooser_zenitdesktop –
# id środowisk rozdzielone przecinkami; pierwsze = domyślne); awaryjnie czytany jest też klucz zenit_desktops. Katalog środowisk (pakiety, DM, bazy) to desktops.json obok tego pliku
# (generowany z data/desktops.yaml przez build.zsharp; w dist/ jest już gotowy).
#
# Całość działa w Pythonie – bez żadnych zewnętrznych interpreterów.
# Funkcja execute() nie zależy od Calamaresa, dzięki czemu da się ją testować (tests/test_bridge.py).

import json
import os
import re
import subprocess
import time
from collections import deque

try:
    import libcalamares
except ImportError:          # testy poza Calamaresem
    libcalamares = None

HERE = os.path.dirname(os.path.abspath(__file__))
CATALOGUE = os.path.join(HERE, "desktops.json")
DISTRO_CONF = "/etc/zenit/distro.conf"

# zypper: 100-103 = sukces z uwagami (restart, nowe repo itp.); 106 = operacja się udała, ale jakieś repozytorium
# trzeba było pominąć (nie dało się go odświeżyć) — to ostrzeżenie, nie błąd. Dokładnie ten kod (106) przerywał
# instalację, gdy robił to moduł `packages` Calamaresa (pełne `zypper update` bez sieci w chroocie).
ZYPPER_OK = (0, 100, 101, 102, 103, 106)

# --gpg-auto-import-keys: w trybie --non-interactive nieznany klucz repozytorium jest odrzucany, a repo pomijane (kod 106)
ZYPPER = ["zypper", "--non-interactive", "--gpg-auto-import-keys"]

# Pakiety bazowe (dawniej try_install w packages.conf). Nadpisywane kluczem "base_packages" w desktops.json.
DEFAULT_BASE_PACKAGES = [
    "NetworkManager", "NetworkManager-applet", "bluez", "pipewire", "pipewire-pulseaudio", "wireplumber",
    "xdg-user-dirs", "xdg-desktop-portal", "flatpak", "plymouth", "firewalld",
]

# ostatnie linie wyjścia ostatniego polecenia w chroocie (do komunikatu błędu pokazywanego w Calamaresie)
_TAIL = deque(maxlen=12)


def _t(s):
    return s


def pretty_name():
    return _t("Instalacja środowisk graficznych")


def _log(level, msg):
    if libcalamares is not None:
        getattr(libcalamares.utils, level)(msg)


def warning(msg):
    _log("warning", "zenitdesktopjob: " + msg)


def debug(msg):
    _log("debug", "zenitdesktopjob: " + msg)


def target_call(root, cmd):
    """Wywołanie polecenia w chroocie docelowego systemu. Zwraca kod wyjścia (127 gdy nie ma `chroot`).
    Wyjście polecenia trafia do logu Calamaresa."""
    argv = ["chroot", root] + list(cmd)
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                universal_newlines=True, errors="replace")
    except OSError as e:
        warning("nie można uruchomić %s: %s" % (" ".join(argv), e))
        return 127
    _TAIL.clear()
    for line in proc.stdout:
        line = line.rstrip("\n")
        if line.strip():
            _TAIL.append(line)
            _log("debug", line)
    proc.stdout.close()
    return proc.wait()


def read_distro_conf(path=None):
    """Czyta /etc/zenit/distro.conf (linie NAZWA="wartość") do słownika."""
    path = path or DISTRO_CONF
    conf = {}
    if not os.path.isfile(path):
        warning("Brak %s – zakładam BASE=tumbleweed" % path)
        return conf
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            ln = raw.strip()
            eq = ln.find("=")
            if ln == "" or ln.startswith("#") or eq <= 0:
                continue
            name = ln[:eq]
            if not re.fullmatch(r"[A-Z_]+", name):
                continue
            val = ln[eq + 1:].strip()
            if val.startswith('"'):
                val = val[1:]
            if val.endswith('"'):
                val = val[:-1]
            conf[name] = val
    return conf


def zypper_install(root, pkgs, recommends=False):
    if not pkgs:
        return 0
    cmd = ZYPPER + ["install", "--auto-agree-with-licenses"]
    if not recommends:
        cmd.append("--no-recommends")
    cmd.extend(pkgs)
    rc = target_call(root, cmd)
    if rc not in ZYPPER_OK:
        warning("zypper zwrócił %d dla: %s" % (rc, " ".join(pkgs)))
    elif rc == 106:
        warning("zypper: część repozytoriów została pominięta (106) przy: %s" % " ".join(pkgs))
    return rc


def zypper_install_tolerant(root, pkgs):
    """Pakiety opcjonalne: najpierw wszystkie naraz; gdy się nie uda — po jednym (jeden problematyczny pakiet
    nie psuje reszty; odpowiednik try_install z modułu packages)."""
    if not pkgs:
        return
    if zypper_install(root, pkgs) in ZYPPER_OK:
        return
    for p in pkgs:
        zypper_install(root, [p])


def spec_exists(root, spec):
    """Czy nazwa istnieje w repozytoriach (zypper search -x; kod 104 = brak). Przy innym błędzie (np. brak sieci)
    zakładamy, że istnieje — nie ukrywamy prawdziwego błędu instalacji."""
    if spec.startswith("pattern:"):
        kind, name = "pattern", spec[len("pattern:"):]
    else:
        kind, name = "package", spec
    rc = target_call(root, ZYPPER + ["search", "-x", "-t", kind, name])
    return rc != 104


def resolve_specs(root, specs):
    """Zamienia wpisy katalogu na realne nazwy. Wpis 'a|b|c' = pierwsza istniejąca alternatywa
    (np. 'pattern:xfce|pattern:xfce_basis'); gdy żadna nie istnieje, wpis jest pomijany (z ostrzeżeniem),
    zamiast psuć całą transakcję zypper (kod 104)."""
    out = []
    for entry in specs or []:
        alts = [a.strip() for a in str(entry).split("|") if a.strip()]
        if not alts:
            continue
        found = next((a for a in alts if spec_exists(root, a)), None)
        if found:
            out.append(found)
        else:
            warning("nie znaleziono w repozytoriach: %s — pomijam" % " | ".join(alts))
    return out


def install_fallback(root, d, rec):
    """Lista zapasowa środowiska (jawne pakiety zamiast patternu). Zwraca kod zypper (104 = nic do instalacji)."""
    fb = resolve_specs(root, d.get("fallback") or [])
    if not fb:
        return 104
    rc = zypper_install(root, fb, rec)
    if rc not in ZYPPER_OK and len(fb) > 1:
        results = [zypper_install(root, [p], rec) for p in fb]
        if any(r in ZYPPER_OK for r in results):
            rc = 0
    return rc


def session_present(root, session):
    return any(os.path.isfile("%s/usr/share/%s/%s" % (root, d, session)) for d in ("wayland-sessions", "xsessions"))


def prepare_network(root):
    """DNS wewnątrz chroota (zypper potrzebuje internetu). zlb usuwa /etc/resolv.conf z obrazu, a gdy to dowiązanie
    do nieistniejącego pliku, zwykłe open() zapisałoby w złe miejsce albo się nie udało — dlatego najpierw kasujemy cel."""
    data = b""
    for src in ("/etc/resolv.conf", "/run/NetworkManager/resolv.conf", "/run/systemd/resolve/resolv.conf"):
        try:
            with open(src, "rb") as f:
                data = f.read()
        except OSError:
            continue
        if re.search(rb"^\s*nameserver\s+\S+", data, re.M):
            break
        data = b""
    if not data:
        warning("brak serwerów DNS w systemie live — używam publicznych (1.1.1.1, 9.9.9.9)")
        data = b"nameserver 1.1.1.1\nnameserver 9.9.9.9\n"
    dst = root + "/etc/resolv.conf"
    try:
        os.makedirs(root + "/etc", exist_ok=True)
        if os.path.lexists(dst):
            os.unlink(dst)
        with open(dst, "wb") as f:
            f.write(data)
        return True
    except OSError as e:
        warning("resolv.conf: %s" % e)
        return False


def enabled_repos(root):
    """Liczba włączonych repozytoriów zypper w docelowym systemie (z /etc/zypp/repos.d/*.repo)."""
    d = root + "/etc/zypp/repos.d"
    n = 0
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return 0
    for name in names:
        if not name.endswith(".repo"):
            continue
        try:
            with open(os.path.join(d, name), encoding="utf-8", errors="replace") as f:
                if re.search(r"^\s*enabled\s*=\s*1\s*$", f.read(), re.M):
                    n += 1
        except OSError:
            pass
    return n


REFRESH_PAUSE = 3


def refresh_repos(root, attempts=3, pause=None):
    """zypper refresh z automatycznym importem kluczy i ponowieniami (chwilowy brak DNS/DHCP, wolny mirror).
    Zwraca kod ostatniej próby."""
    rc = 1
    pause = REFRESH_PAUSE if pause is None else pause
    for i in range(attempts):
        rc = target_call(root, ZYPPER + ["refresh"])
        if rc in ZYPPER_OK:
            return rc
        warning("zypper refresh zwrócił %d (próba %d/%d)" % (rc, i + 1, attempts))
        if i + 1 < attempts:
            time.sleep(pause)
    return rc


def tail_text():
    return "\n".join(_TAIL)


def uses_zenitd(root):
    """Czy w docelowym systemie działa zenitd (zamiast systemd)? Wtedy usługi włączamy przez zenitctl."""
    return (os.path.isfile(root + "/usr/lib/zenit/zenitd")
            and os.path.isfile(root + "/usr/bin/zenitctl"))


def enable_service(root, dm):
    if uses_zenitd(root):
        if target_call(root, ["/usr/bin/zenitctl", "enable", dm + ".service"]) == 0:
            return True
        warning("zenitctl enable %s.service nie powiodło się" % dm)
        return False
    # --force: obraz live ma już włączony sddm (dowiązanie display-manager.service); bez tego wybór np. GNOME/gdm
    # kończył się konfliktem albo — gorzej — ponownym włączeniem sddm zamiast gdm.
    if target_call(root, ["systemctl", "enable", "--force", dm + ".service"]) == 0:
        return True
    return target_call(root, ["systemctl", "enable", "--force", "display-manager.service"]) == 0


def set_zenitd_graphical_target(root):
    """zenitd: cel domyślny graphical.target (jeśli zenitd go dostarcza), żeby display manager wystartował."""
    t = "/usr/lib/zenit/system/graphical.target"
    if not os.path.isfile(root + t):
        warning("zenitd nie dostarcza graphical.target – display manager może nie wystartować")
        return
    os.makedirs(root + "/etc/zenit/system", exist_ok=True)
    target_call(root, ["ln", "-sfn", t, "/etc/zenit/system/default.target"])


def set_sysconfig(path, values):
    """Ustawia KLUCZ="wartość" w pliku sysconfig (podmienia istniejące, brakujące dopisuje, resztę zachowuje)."""
    lines = []
    if os.path.isfile(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    seen = set()
    out = []
    for ln in lines:
        key = ln.split("=", 1)[0].strip() if "=" in ln and not ln.lstrip().startswith("#") else None
        if key in values:
            out.append('%s="%s"' % (key, values[key]))
            seen.add(key)
        else:
            out.append(ln)
    for key, val in values.items():
        if key not in seen:
            if out and out[-1] != "":
                out.append("")
            out.append('%s="%s"' % (key, val))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def configure_display_manager(root, dm):
    # openSUSE: alternatywa (ścieżka zależy od wersji: /usr/libexec albo /usr/lib) + sysconfig + unit
    for d in ("/usr/libexec/X11/displaymanagers/", "/usr/lib/X11/displaymanagers/"):
        if os.path.exists(root + d + dm):
            target_call(root, ["update-alternatives", "--set", "default-displaymanager", d + dm])
            break
    path = root + "/etc/sysconfig/displaymanager"
    try:
        # DISPLAYMANAGER_AUTOLOGIN="" — łatka openSUSE w SDDM czyta ten klucz i nadpisuje nim [Autologin] User;
        # w zainstalowanym systemie nie ma być autologinu użytkownika live.
        set_sysconfig(path, {"DISPLAYMANAGER": dm, "DISPLAYMANAGER_AUTOLOGIN": ""})
    except (OSError, UnicodeError) as e:
        warning("Nie udało się zapisać %s: %s" % (path, e))
    if not enable_service(root, dm):
        warning("Nie udało się włączyć usługi display managera " + dm)


# Usługi, które MUSZĄ działać w zainstalowanym systemie. Samo zainstalowanie pakietu ich nie włącza, a przy zenitd moduł
# `services-systemd` Calamaresa nic nie robi (brak systemctl) — wcześniej skutkiem było „NetworkManager service is not running”
# w apletach sieci (zenit-network --ensure, który uruchamiał NM w locie, jest usuwany po instalacji razem z resztą śladów live).
BASE_SERVICES = ["dbus", "NetworkManager", "bluetooth", "firewalld"]


def enable_unit(root, unit):
    """Włącza jednostkę w docelowym systemie (zenitd: zenitctl, systemd: systemctl). Zwraca True przy sukcesie."""
    name = unit if "." in unit else unit + ".service"
    if uses_zenitd(root):
        return target_call(root, ["/usr/bin/zenitctl", "enable", name]) == 0
    return target_call(root, ["systemctl", "enable", name]) == 0


def enable_base_services(root):
    """Włącza usługi bazowe; zwraca listę tych, których włączyć się nie udało (do logu)."""
    failed = []
    if not uses_zenitd(root):
        target_call(root, ["systemctl", "disable", "wicked.service"])      # NetworkManager i wicked wykluczają się
    for u in BASE_SERVICES:
        if not enable_unit(root, u):
            failed.append(u)
            warning("nie udało się włączyć usługi %s" % u)
    return failed


def lock_unwanted(root, patterns):
    """Blokada pakietów (np. Firefox) na czas instalacji środowisk — patterny środowisk potrafią je wciągnąć jako zalecane."""
    if patterns:
        target_call(root, ZYPPER + ["addlock"] + list(patterns))


def execute(root, desktops, set_progress=lambda p: None):
    """Rdzeń modułu (bez Calamaresa, żeby dało się go testować).
    Zwraca None albo (tytuł, opis) – dokładnie to, czego Calamares oczekuje od run()."""
    if not root:
        return (_t("Błąd konfiguracji"), _t("Calamares nie podał rootMountPoint."))

    wanted = [x.strip() for x in str(desktops or "").split(",") if x.strip()] or ["plasma"]

    if not os.path.isfile(CATALOGUE):
        return (_t("Błąd konfiguracji"),
                _t("Brak %s (katalog środowisk; generuje go build.zsharp z desktops.yaml).") % CATALOGUE)
    try:
        with open(CATALOGUE, encoding="utf-8") as f:
            data = json.load(f)
        catalogue = {d["id"]: d for d in data["desktops"]}
    except (OSError, ValueError, KeyError, TypeError) as e:
        return (_t("Błąd konfiguracji"), "desktops.json: %s" % e)

    base = read_distro_conf().get("BASE") or "tumbleweed"

    chosen = []
    for did in wanted:
        d = catalogue.get(did)
        if d is None or d.get("placeholder"):
            warning("Pomijam %s (nieznane lub placeholder)" % did)
            continue
        bases = d.get("bases")
        if bases and base not in bases:
            warning("Pomijam %s – niedostępne w bazie %s" % (did, base))
            continue
        chosen.append(d)
    if not chosen:
        return (_t("Brak środowiska graficznego"),
                _t("Nie wybrano żadnego dostępnego środowiska graficznego dla bazy %s.") % base)

    prepare_network(root)

    if enabled_repos(root) == 0:
        return (_t("Brak repozytoriów"),
                _t("W instalowanym systemie nie ma żadnego włączonego repozytorium zypper (/etc/zypp/repos.d), "
                   "więc nie można doinstalować środowiska graficznego."))

    set_progress(0.02)
    rc = refresh_repos(root)
    if rc not in ZYPPER_OK:
        # Jedno niedostępne repozytorium (np. non-oss) nie może zatrzymać instalacji: zypper pominie je przy instalacji
        # (kod 106). Gdy nie działa żadne, błąd z końcówką logu zypper pokaże pierwsza instalacja pakietów.
        warning("zypper refresh nie powiódł się (kod %d) — kontynuuję: %s" % (rc, tail_text().replace("\n", " | ")))

    lock_unwanted(root, data.get("lock_packages") or [])

    # Pakiety bazowe (sieć, dźwięk…) — opcjonalne: błąd pojedynczego pakietu nie przerywa instalacji
    zypper_install_tolerant(root, data.get("base_packages") or DEFAULT_BASE_PACKAGES)
    set_progress(0.12)

    # Wspólne pakiety dla typów sesji
    types = " ".join(d.get("type", "") for d in chosen)
    common_cfg = data.get("common", {})
    common = []
    if "X11" in types:
        common.extend(common_cfg.get("x11", []))
    if "Wayland" in types:
        common.extend(common_cfg.get("wayland", []))
    zypper_install(root, common)

    n = len(chosen)
    failed = []
    for i, d in enumerate(chosen):
        debug("Instaluję środowisko: %s" % d.get("name", d["id"]))
        rec = bool(d.get("recommends", False))
        pkgs = resolve_specs(root, d.get("packages", []))
        rc = zypper_install(root, pkgs, rec) if pkgs else 104
        if rc not in ZYPPER_OK and len(pkgs) > 1:
            # bez --ignore-unknown (starszy zypper go nie zna) jedna nieznana nazwa psuje całą transakcję → po jednym pakiecie
            results = [zypper_install(root, [p], rec) for p in pkgs]
            if any(r in ZYPPER_OK for r in results):
                rc = 0
        fb_done = False
        if rc not in ZYPPER_OK and d.get("fallback"):
            # główna lista (np. pattern) nie istnieje/nie zadziałała → jawna lista pakietów środowiska
            warning("%s: główna lista pakietów zawiodła (kod %d) — próbuję listy zapasowej" % (d.get("name", d["id"]), rc))
            rc = install_fallback(root, d, rec)
            fb_done = True
        if rc not in ZYPPER_OK and i == 0:
            return (_t("Błąd instalacji środowiska %s") % d.get("name", d["id"]),
                    _t("zypper zakończył się kodem %d. Sprawdź połączenie z internetem i repozytoria.\n\n%s")
                    % (rc, tail_text()))
        if rc not in ZYPPER_OK:
            failed.append(d["id"])
        if rc in ZYPPER_OK and d.get("session") and not session_present(root, d["session"]):
            # zypper „zadziałał”, ale pattern nie istnieje / nic nie wciągnął (np. LXDE) — brak sesji = brak wpisu w SDDM
            warning("%s: po instalacji brak pliku sesji %s w /usr/share/{wayland-sessions,xsessions}"
                    % (d.get("name", d["id"]), d["session"]))
            if d.get("fallback") and not fb_done:
                install_fallback(root, d, rec)
        if rc in ZYPPER_OK and d.get("extras"):
            # pakiety opcjonalne środowiska (zależności zalecane, motywy, polkit…) — bez --recommends, tolerancyjnie
            zypper_install_tolerant(root, resolve_specs(root, d["extras"]))
        set_progress(0.12 + 0.78 * (i + 1) / n)

    dm = chosen[0].get("dm") or "sddm"
    zypper_install(root, data.get("dm_packages", {}).get(dm) or [dm])
    configure_display_manager(root, dm)
    if uses_zenitd(root):
        set_zenitd_graphical_target(root)
    enable_base_services(root)

    # Zapamiętaj wybór (informacyjnie)
    try:
        os.makedirs(root + "/etc/zenit", exist_ok=True)
        with open(root + "/etc/zenit/desktops", "w", encoding="utf-8") as f:
            f.write("# Środowiska wybrane podczas instalacji (pierwsze = domyślne)\n"
                    + "\n".join(d["id"] for d in chosen) + "\n")
    except OSError as e:
        warning("Nie udało się zapisać /etc/zenit/desktops: %s" % e)

    if failed:
        try:
            with open(root + "/etc/zenit/desktops-failed", "w", encoding="utf-8") as f:
                f.write("# Środowiska, których nie udało się zainstalować (zypper):\n" + "\n".join(failed) + "\n")
        except OSError:
            pass

    set_progress(1.0)
    return None


CHOICE_KEYS = ("packagechooser_zenitdesktop", "zenit_desktops")


def _gs_get(gs, key):
    """Wartość z Global Storage albo None (bez ostrzeżeń Calamaresa o nieznanym kluczu)."""
    try:
        if not gs.contains(key):
            return None
    except AttributeError:
        pass
    return gs.value(key)


def run():
    gs = libcalamares.globalstorage
    root = _gs_get(gs, "rootMountPoint")
    desktops = ""
    for key in CHOICE_KEYS:
        desktops = _gs_get(gs, key)
        if desktops:
            break
    return execute(root, str(desktops or "plasma"), libcalamares.job.setprogress)
