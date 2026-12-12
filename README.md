# Zenit Linux – instalator Calamares + tryb live

Konfiguracja Calamares dla **Zenit Linux** (baza: openSUSE Tumbleweed) i pochodnych
(Slowroll, Leap…). Błękity na granatowej czerni – paleta wzięta z logo (pixel-art: księżyc nad górami).

## Co jest w środku

| Element | Gdzie |
|---|---|
| Tożsamość i baza dystrybucji (jedyny plik do zmiany w pochodnej) | `distro.conf` |
| Katalog **23 środowisk** (pakiety, sesja, DM, opis, podgląd) | `data/desktops.yaml` |
| Konfiguracja Calamares (zypper, GRUB2, dracut, btrfs) | `rootfs/etc/calamares/` |
| Motyw: QSS, slideshow, pełny ekran | `rootfs/etc/calamares/branding/zenit/` |
| Ekran wyboru środowisk z **podglądem** (wbudowany `packagechooser`) | `modules/packagechooser_zenitdesktop.conf`, `branding/zenit/previews/` |
| Instalacja wybranych środowisk + display manager: moduł w **Pythonie** (`main.py`) | `dist/etc/calamares/modules/zenitdesktopjob/` |
| Sesja Openbox na cały ekran + ekran startowy Instalacja/Live | `rootfs/usr/bin/zenit-*`, `rootfs/etc/zenit/openbox/` |
| Instalacja GRUB-a (UEFI/BIOS) z kontrolą wymagań i trybami awaryjnymi | `dist/etc/calamares/modules/zenitbootloader/` |
| Aplikacje domyślne, usunięcie Firefoksa, usługi bazowe | `modules/zenitapps/`, `modules/zenitdesktopjob/` |
| Domyślna tapeta (Wallpaper6.png) we wszystkich środowiskach | `dist/usr/lib/zenit/wallpaper-setup`, `dist/usr/bin/zenit-wallpaper`, `modules/zenitwallpaper/` |
| Blue Environment (labwc + powłoka z GitHuba, aktualizacje) | `modules/zenitblue/`, `dist/usr/bin/zenit-blue-update`, `dist/usr/share/zenit/blue/` |
| Flatpak + Snap, fish + fastfetch (+ konfiguracja z shell-config), próba usunięcia basha | `modules/zenitapps/`, `modules/zenitshell/`, `modules/zenitshellconfig/`, `modules/zenitnobash/` |
| Build / instalacja / narzędzia | `build.sh`, `install.sh`, `tools/` |

## Szybki start

```bash
./build.sh                      # wynik: dist/  (overlay na rootfs obrazu)
sudo DESTDIR=/ścieżka/rootfs ./install.sh   # albo skopiuj dist/ do overlaya Zenit Buildera
tools/check-packages.sh         # (na openSUSE) sprawdza, czy pakiety z desktops.yaml istnieją
```

Pochodna: skopiuj `distro.conf` (np. `derivatives/example-leap.conf`), zmień nazwę, `BASE`, ewentualnie logo
w `assets/zenit-logo.png`, i uruchom `./build.sh swoj.conf`. Środowiska niedostępne w danej bazie
(pole `bases:` w `desktops.yaml`) są w instalatorze wyszarzone.

## Jak działa start live

1. SDDM robi autologin do sesji **`zenit-installer`** (`/etc/sddm.conf.d/zz-zenit-installer.conf`).
2. Sesja uruchamia **Openbox** (bez menu; jedyny skrót to Ctrl+Alt+N = sieć) i pełnoekranowy ekran startowy: **Zainstaluj / Wypróbuj (live)**.
3. *Zainstaluj* → Calamares na cały ekran (`windowExpanding: fullscreen` + reguła w `rc.xml`).
4. *Wypróbuj* → `zenit-live-switch live` ustawia autologin na `LIVE_SESSION_FILE` i restartuje DM –
   startuje istniejące środowisko graficzne obrazu. W live jest skrót „Zainstaluj Zenit Linux”, który wraca do instalatora.

## Wybór środowisk

Ekran wyboru to `packagechooser@zenitdesktop` – wbudowany moduł Calamaresa (lista z opisem i podglądem, wybór wielokrotny).
Calamares nie ładuje własnych modułów QML (interfejsy modułów: tylko `qtplugin`, `python`, `process`), dlatego nie ma tu własnego `.qml`.
Konfigurację (`modules/packagechooser_zenitdesktop.conf`) generuje `tools/gen_packagechooser.py` (albo zlb) z katalogu środowisk –
bez placeholderów (obecnie **Zenit Plasma** – przyszła specjalna konfiguracja Plasmy, nazwa robocza) i bez środowisk niedostępnych w bazie. Wybór ląduje w Global Storage
(`packagechooser_zenitdesktop`, id po przecinku; pierwsze = domyślne), a `zenitdesktopjob` instaluje przez `zypper`
(wzorce `pattern:` lub listy pakietów), dobiera wspólne pakiety X11/Wayland i ustawia display manager (SDDM; GDM dla GNOME jako domyślnego).

Podglądy to makiety 640×400 w `dist/etc/calamares/branding/zenit/previews/<id>.png` (packagechooser szuka zrzutów m.in. w katalogu
brandingu); generuje je `python3 tools/make_previews.py <desktops.json|desktops.yaml> <katalog>` (wymaga Pillow).

**Prawdziwe zrzuty ekranu:** wrzuć `assets/previews/<id>.png` (np. `plasma.png`, 640×400) – przy buildzie
zastąpią wygenerowane makiety.

### Sieć w instalatorze

Instalator pobiera środowiska z Internetu, a `welcome.conf` wymaga połączenia. Sesja startuje w tle `zenit-network --ensure`
(NetworkManager; kabel z DHCP łączy się sam). Gdy po chwili nadal nie ma sieci, pokazuje się okno „Skonfiguruj sieć / Kontynuuj bez sieci”;
sieć można też ustawić w dowolnej chwili skrótem **Ctrl+Alt+N** (`nmtui` w xterm, a bez xterm — `nm-connection-editor`). Konfiguracja idzie
przez `sudo`, bo bez systemd/logind NetworkManager nie ma „aktywnej sesji” i zwykłemu użytkownikowi odmawia zmian. Na konsoli: `sudo nmtui`, `sudo nmcli`.

### Anuluj i koniec instalacji

Zamknięcie Calamaresa nie kończy sesji X (inaczej SDDM wróciłby do ekranu logowania). `zenit-installer-session` wywołuje wtedy
`zenit-installer-exit`: przełącza na konsolę tekstową (`openvt`), pokazuje komunikat, odlicza 10 s i wyłącza komputer. Dowolny klawisz
przerywa odliczanie i wraca na tty1. Koniec udanej instalacji odróżnia znacznik `/tmp/zenit-install-done` (`shellprocess@done`).

### Autologin SDDM

**Uwaga (openSUSE):** pakiet `sddm` ma łatkę, która **nadpisuje** `[Autologin] User` z `sddm.conf.d` wartością
`DISPLAYMANAGER_AUTOLOGIN` z `/etc/sysconfig/displaymanager` (pusta = brak autologinu → ekran logowania). Dlatego samo
`zz-zenit-installer.conf` nie wystarcza. zlb zapisuje `DISPLAYMANAGER_AUTOLOGIN="<konto live>"` (`installer.zsharp`,
`sysconfigDisplayManager`), `zenit-live-switch` robi to samo przy przełączaniu sesji, a po instalacji klucz czyści
`zenitlivecleanup` (i `zenitdesktopjob`).

`zz-zenit-installer.conf` ustawia `Session=zenit-installer.desktop` i `Relogin=true`. Obraz nie ma systemd, więc `/etc/pam.d/sddm-autologin`
to minimalny stos bez `pam_systemd`/`pam_nologin`/`pam_unix` (account); plik, jak reszta śladów live, usuwa `shellprocess@cleanup`.
Przy problemach: `zenit-diag sddm` (sprawdza m.in. zgodność `DISPLAYMANAGER_AUTOLOGIN` z kontem live).

## Domyślna tapeta (Wallpaper6.png)

Domyślną tapetą każdego zainstalowanego środowiska jest `/usr/share/wallpapers/Wallpaper6.png` (źródło prawdy:
`dist/etc/zenit/wallpaper.conf`, klucz `DEFAULT_WALLPAPER`; same pliki dostarcza repozytorium Zenit w `includes.chroot/`).

| Element | Rola |
|---|---|
| `dist/usr/lib/zenit/wallpaper-setup` | ustawienia **systemowe** (idempotentne, `ZENIT_ROOT=` do testów): alias `/usr/share/backgrounds/zenit-default.png`, nadpisanie gsettings (GNOME, Budgie, Cinnamon, MATE), domyślne ustawienia pulpitu LXQt/LXDE, `xfce4-desktop.xml`, `config.d` Sway, autostart XDG, `/etc/xprofile`, `/etc/profile.d`, globalny autostart Openbox/labwc/IceWM |
| `dist/usr/bin/zenit-wallpaper` | ustawienie **użytkownika** przy pierwszym logowaniu, natywnym narzędziem środowiska (Plasma: `plasma-apply-wallpaperimage`/qdbus, gsettings, xfconf, `pcmanfm(-qt)`, `swaymsg`, `swaybg`, `feh`, cosmic-bg); jednorazowe (`~/.config/zenit/wallpaper-applied-<środowisko>`), pomija sesję instalatora |
| moduł Calamares `zenitwallpaper` | po `zenitdesktopjob` i przed `shellprocess@atomic`: dokopiowuje tapety z systemu live, gdyby brakowało ich w docelowym, instaluje `feh`/`swaybg` (opcjonalnie) i uruchamia `wallpaper-setup` w chroocie |
| `desktops.yaml/json` | `feh` (menedżery okien X11) i `swaybg` (kompozytory Wayland) dopisane tam, gdzie środowisko nie ma własnego narzędzia do tapety |

**Poprawka „tapeta po instalacji”:** wcześniej `zenit-wallpaper` zapisywał znacznik „zrobione” po pierwszym kodzie 0 z `plasma-apply-wallpaperimage`, a przy pierwszym logowaniu
`plasmashell` jeszcze tworzył domyślny układ pulpitu i nadpisywał tapetę — znacznik blokował każdą późniejszą próbę. Teraz skrypt czeka na `plasmashell`, ustawia tapetę, **sprawdza wpis
w `plasma-org.kde.plasma.desktop-appletsrc`**, ponawia i znacznik zapisuje dopiero po sukcesie (albo po 3 nieudanych logowaniach). Przebieg każdej próby: `~/.cache/zenit/wallpaper.log`
(przy dalszych kłopotach to jest pierwszy plik do obejrzenia). Blue Environment jest pomijany.

Ręczne przywrócenie domyślnej tapety: `zenit-wallpaper --force`. Zmiana domyślnej: edytuj `DEFAULT_WALLPAPER` w `/etc/zenit/wallpaper.conf` (i uruchom `sh /usr/lib/zenit/wallpaper-setup`).

**Nie zweryfikowane na prawdziwym systemie:** logika skryptów i modułu ma testy z atrapami narzędzi (`tests/test_bridge.zsharp`), ale
żadne środowisko nie było uruchomione. Najmniej pewne są: Enlightenment (`enlightenment_remote -desktop-bg-add`), COSMIC (format
plików cosmic-bg) oraz nazwy monitorów w domyślnym `xfce4-desktop.xml` (Xfce i tak dopina się przez `xfconf-query`).

## Blue Environment (moduł `zenitblue`, narzędzie `zenit-blue-update`)

Blue Environment to już pełnoprawne środowisko (nie placeholder): powłoka Blue (Tauri + Svelte) działająca na kompozytorze **labwc**.
Pakiety (labwc, wlr-randr, wl-clipboard, grim, slurp, foot, seatd, curl, Lua, WebKitGTK…) instaluje `zenitdesktopjob` z katalogu środowisk,
a moduł `zenitblue` (po `zenitapps`, przed `zenitwallpaper`; uruchamia się tylko, gdy wybrano „blue”) woła w chroocie
`zenit-blue-update install --config-dir /etc/skel/.config/labwc`:

| Co | Skąd | Dokąd |
|---|---|---|
| binarka `blue-environment` | **najnowsze wydanie** na GitHub Releases (bez wpisanego numeru wersji) | `/usr/share/Blue-Environment/blue-environment` + `.version` |
| launcher `blue` | `scripts/tools/blue` z repozytorium (Lua; bez Lua — zapasowy launcher w sh) | `/usr/local/bin/blue` |
| konfiguracja labwc | `src-tauri/resources/labwc/{rc.xml,menu.xml,autostart,environment,themerc}` (znacznik wydania, potem `main`; zapas: migawka w `dist/usr/share/zenit/blue/`) z podstawionymi `@CTL@`, `@XKB_LAYOUT@` (układ z Calamaresa), marginesami | `/etc/skel/.config/labwc` → kopia do `~/.config/labwc` konta z instalatora; theme w `/usr/share/themes/Blue-Environment` |
| sesja SDDM | generowana | `/usr/share/wayland-sessions/blue-environment.desktop` (`TryExec` — bez binarki sesja się nie pokazuje) + `/etc/xdg/Blue-Environment/config.hk` z `compositor => labwc` |

**Skąd „najnowsza wersja”.** Kolejność źródeł: przekierowanie `github.com/<repo>/releases/latest` → API GitHuba → `config/version.hacker` → zapasowe `v0.9`
(`ZENIT_BLUE_FALLBACK_TAG`). Kolejne źródło jest próbowane, gdy poprzednie nie ma pliku — to ważne, bo `version.hacker` na gałęzi `main`
bywa **przed** opublikowanym wydaniem (w chwili pisania: źródła 0.9, ostatnie wydanie v0.8, a `…/download/v0.9/blue-environment` daje 404).
Pobrany plik musi być binarką ELF ≥ 1 MB. Nowe wydania nie wymagają zmian w instalatorze; w zainstalowanym systemie:

```
sudo zenit-blue-update status      # zainstalowana / najnowsza
sudo zenit-blue-update update      # tylko gdy jest nowsze wydanie (nigdy nie cofa wersji); --force wymusza
sudo zenit-blue-update install     # ponowna pełna instalacja (np. po nieudanym pobraniu w instalatorze)
```

(`blue update` z samego Blue też działa — czyta `.version`, który zapisujemy.) Gdy Blue jest **pierwszym** wybranym środowiskiem, a binarki nie da się
pobrać, instalacja kończy się błędem (inaczej domyślna sesja by nie wstała); dla Blue wybranego dodatkowo to tylko ostrzeżenie w logu.
Blue nie jest oferowany jako środowisko trybu `live-desktop` (binarka pobierana jest dopiero w instalatorze).
`zenit-wallpaper` pomija Blue (ma własne ustawienia tapety).

## Aplikacje domyślne i usługi (zenitapps)

Katalog `apps` w `desktops.yaml/json` + moduł `zenitapps` (po `zenitdesktopjob`). **Firefox nie jest instalowany**: `zenitdesktopjob` blokuje
`MozillaFirefox` na czas instalacji środowisk (patterny potrafią go wciągnąć), a `zenitapps` zdejmuje blokadę i usuwa go, gdyby mimo to trafił do systemu.

| Rola | Aplikacja | Skąd |
|---|---|---|
| przeglądarka | Midori (astian) | pakiet `midori-browser` (jeśli jest w repozytoriach), inaczej Flatpak `org.midori_browser.Midori` |
| terminal | kitty | `kitty` |
| edytor tekstu | CudaText | `cudatext`, inaczej Flatpak `io.github.cudatext.CudaText-Qt` |
| monitorowanie | Monitorix | `monitorix`, inaczej tarball z monitorix.org + `make install-systemd-all` (wg doc-opensuse), usługa włączana |
| zdjęcia | nomacs | `nomacs` (Flatpak `org.nomacs.ImageLounge`) |
| filmy | mpv | `mpv` |
| muzyka | DeaDBeeF | `deadbeef` (Flatpak `music.deadbeef.DeaDBeeF`) |
| pliki | PCManFM | `pcmanfm` |
| dokumenty | LibreOffice | `libreoffice` + Writer/Calc/Impress/Draw + `libreoffice-l10n-pl` |
| archiwa | PeaZip | `peazip` (Flatpak `io.github.peazip.PeaZip`) |
| sklep z oprogramowaniem | Plasma Discover | `discover6` + backendy flatpak/packagekit (`discover` na starszych bazach); domyślny dla `appstream:` i plików `.flatpakref` |

**Flatpak i Snap (od Canonical)** — `zenitapps` robi to PRZED aplikacjami: gdy w systemie docelowym nie ma `flatpak`, instaluje go i dodaje Flathub; gdy nie ma `snapd`, instaluje go z
repozytoriów bazy, a jeśli go tam nie ma — dodaje repozytorium `system:snappy` dla danej bazy (Tumbleweed/Slowroll/Leap), włącza `snapd.socket/service/apparmor` i dowiązanie `/snap`.
Snap wymaga systemd — przy `init=zenitd` usługi się nie uruchomią (ostrzeżenie w logu, instalacja nie jest przerywana). Wynik: `/etc/zenit/apps`.

Domyślne ustawia `write_defaults`: `/etc/xdg/mimeapps.list` (typy MIME i schematy http/https), `/etc/xdg/kdeglobals` (`BrowserApplication`,
`TerminalApplication`), `/etc/xdg/xdg-terminals.list`, `/etc/profile.d/zenit-defaults.sh`. Używany jest plik `.desktop`, który faktycznie
jest w systemie (rpm albo eksport Flatpaka), a wynik zapisuje `/etc/zenit/apps`. Aplikacje, których nie dało się zainstalować, są pomijane
z ostrzeżeniem w logu Calamaresa (instalacja systemu trwa dalej). Zmiana składu aplikacji: edytuj `apps` w `data/desktops.yaml` i zbuduj `desktops.json`.

**Nie zweryfikowane:** nazwy pakietów rpm poza oficjalnymi repozytoriami (midori-browser, cudatext, deadbeef, peazip) — w standardowych
repozytoriach openSUSE ich nie potwierdziłem; w razie braku działa Flatpak (wymaga internetu i działającego `flatpak` w chroocie instalatora).

### Usługi bazowe (NetworkManager)

Aplet sieci pokazywał „NetworkManager service is not running”, bo w zainstalowanym systemie usługa nie była włączana: pakiet sam się nie
włącza, `services-systemd` nic nie robi przy zenitd, a `zenit-network --ensure` (uruchamiał NM w locie w systemie live) jest po instalacji
usuwany. `zenitdesktopjob` włącza teraz `dbus`, `NetworkManager`, `bluetooth` i `firewalld` (zenitd: `zenitctl enable`, systemd: `systemctl enable`,
dodatkowo wyłącza `wicked`) i loguje ostrzeżenie dla każdej, której nie udało się włączyć.

## Użytkownik, autologin i system plików

* **Długość hasła:** `users.conf` → `passwordRequirements`: `minLength: 3`, `maxLength: 15` (znaków).
* **Autologin:** na ekranie tworzenia użytkownika jest pole „Zaloguj automatycznie bez pytania o hasło” (pod „Użyj tego samego hasła dla konta administratora”; widoczne dzięki `users.conf` → `displayAutologin: true` — Calamares domyślnie je ukrywa; domyślnie odznaczone, `doAutologin: true` zaznacza je domyślnie;
  kolor napisu wymusza `QCheckBox#checkBoxDoAutoLogin` w `stylesheet.qss`).
  Wybór realizuje moduł `zenitautologin` (po `zenitlivecleanup`): SDDM → `/etc/sddm.conf.d/zz-zenit-autologin.conf` + `DISPLAYMANAGER_AUTOLOGIN`, GDM → `/etc/gdm/custom.conf`;
  sesja = pierwsze wybrane środowisko, konto dostaje grupy `autologin`/`nopasswdlogin`.
* **Powłoka:** domyślną powłoką jest **fish** (`users.conf` → `userShell: /usr/bin/fish`; moduł `zenitshell` upewnia się, że fish i fastfetch są w systemie, wpisuje fisha do
  `/etc/shells` i ustawia go roota i nowemu kontu — gdy fisha nie ma, konto wraca do `/bin/bash`, żeby dało się zalogować). fish nie czyta `/etc/profile.d/*.sh`,
  dlatego `ZS_HOME` i ścieżki snap/flatpak są w `/etc/fish/conf.d/zenit-env.fish` (repozytorium Zenit).
* **Konfiguracja fish i fastfetch (`zenitshellconfig`, po `zenitshell`):** gotowa konfiguracja z repozytorium
  [Zenit-Linux/shell-config](https://github.com/Zenit-Linux/shell-config) (prompt, kolory, skróty `abbr`, `fish_greeting` z fastfetch i logo Zenit). Moduł pobiera **aktualny stan
  gałęzi `main`** (tarball z codeload.github.com — zmiany w tamtym repozytorium trafiają do kolejnych instalacji bez edycji instalatora), a gdy sieć zawiedzie, używa migawki z obrazu
  (`dist/usr/share/zenit/shell-config`). Kopiuje `fish/` i `fastfetch/` do `/etc/skel/.config` (przyszli użytkownicy), `/root/.config` i `~/.config` konta z instalatora, z właścicielem
  plików; identyczny plik pomija, różniący się zachowuje jako `*.zenit-bak-RRRRMMDD-GGMMSS` (jak `install.zsharp`). Celowo robi to natywnie w Pythonie, a **nie** przez `zsi install.zsharp`
  (ten wymaga zsi, sudo i `$SUDO_USER`, a w Calamaresie działamy jako root na zamontowanym systemie; pakiety i powłokę ustawia `zenitshell`). Błąd tego kroku nie przerywa instalacji.
  Przełączniki użytkownika: `set -gx ZENIT_FASTFETCH 0` (bez fastfetch przy starcie) i własne ustawienia w `~/.config/fish/conf.d/99-local.fish`.
* **Bash:** moduł `zenitnobash` (tuż przed `umount`) próbuje go usunąć **bezpiecznie**: `rpm -e` bez `--nodeps`, tylko gdy fish jest na miejscu, `/bin/sh` nie należy do pakietu bash
  i rpm nie widzi pakietów, które go wymagają. Na openSUSE bash **zostaje** — wymagają go `dracut` (initramfs, aktualizacje jądra) i skrypty rpm (`/bin/sh`), a Calamares/zlb
  też wołają `sh`. Powód zapisuje `/etc/zenit/shell-status`. To świadoma decyzja „jeśli niczego nie psuje”.
* **System plików:** zawsze Btrfs (`partition.conf`: `availableFileSystemTypes: ["btrfs"]`, `allowManualPartitioning: false`). Użytkownik wybiera tylko dysk i sposób instalacji; układ subwoluminów w `mount.conf`.

## Wymagane pakiety w obrazie live

`calamares` (Qt6, z modułami QML/Python), interpreter Z# (`zsi` + `zsc`, wbudowany w system przez zlb; potrzebują go skrypty `/usr/bin/zenit-*`), `python3-PyYAML`, `python3-qt5` (ekran startowy),
`zenity` (ekran wyboru; fallback: `yad`, którego nie ma w repozytoriach Tumbleweed), `openbox`, `sddm`, `sudo`, `xsetroot`, `NetworkManager` + `NetworkManager-tui` (`nmcli`, `nmtui`), `wpa_supplicant` (Wi-Fi), `xterm`, `kbd` (`openvt`/`chvt`), `dracut`, `grub2`, `grub2-x86_64-efi`, `grub2-i386-pc`, `efibootmgr`, `shim`.

## Moduły `zenitdesktopjob` i `zenitlivecleanup` (Python w Calamares)

Moduł typu *job* z interfejsem `python` (`module.desc` → `main.py`); nie wymaga żadnego dodatkowego interpretera ani binarki.
`main.py` bierze z Global Storage `rootMountPoint` i `packagechooser_zenitdesktop` (awaryjnie `zenit_desktops`; id środowisk rozdzielone przecinkami, pierwsze = domyślne),
wczytuje katalog środowisk z `desktops.json` obok skryptu (`data/desktops.yaml` → JSON; w `dist/` jest już wygenerowany)
i w chroocie docelowego systemu: odświeża repozytoria (`zypper refresh` z `--gpg-auto-import-keys` i ponowieniami; DNS kopiowany do chroota), instaluje pakiety bazowe (`base_packages`), pakiety wspólne X11/Wayland, pakiety wybranych
środowisk oraz display manager, ustawia go (`update-alternatives`, `/etc/sysconfig/displaymanager`, włączenie usługi) i zapisuje wybór do
`/etc/zenit/desktops`. Środowiska nieznane, placeholdery i niedostępne w bazie z `/etc/zenit/distro.conf` (`BASE`) są pomijane.
Przy zenitd usługi włącza `zenitctl` i ustawiany jest `graphical.target`. Błąd instalacji pierwszego (domyślnego) środowiska
jest zwracany Calamaresowi jako `(tytuł, opis)`; postęp raportuje `libcalamares.job.setprogress`.

Testy: `tests/run.sh` (`python3 tests/test_bridge.py`; test `zenit-atomic-setup` wymaga dodatkowo `ZZC=$(command -v zzc) ZS_HOME=/ścieżka/do/Z-Sharp`).

## Tryby (ustawia zlb / workflow repozytorium Zenit; klucze w `/etc/zenit/distro.conf`)

* `INSTALLER_MODE="fullscreen"` – po starcie pełnoekranowy instalator zamiast środowiska graficznego (przycisk *Wypróbuj* tylko gdy `LIVE_SESSION_FILE` niepusty).
* `INSTALLER_MODE="live-desktop"` – tryb live z wybranym środowiskiem (`LIVE_SESSION_FILE`) i skrótem „Zainstaluj Zenit Linux”.
* `ATOMIC="true"` – instalator uruchamia `zenit-atomic-setup` (root `ro`, overlay `/etc`, snapper); `zenit-atomic` to nakładka na `transactional-update`.
* `INIT="zenitd"` – usługi przez `zenitctl`, restart DM bez `systemd-run`.

## Uwagi – do weryfikacji przy pierwszym buildzie

Całość nie była uruchamiana w Calamares (brak go w środowisku, w którym powstała paczka). Zweryfikowano składnię
YAML/Python/XML/Bash oraz sam build. Sprawdź kolejno:

* **`LIVE_SQUASHFS`** i `unpackfs` – ścieżka obrazu zależy od tego, jak Builder składa live ISO.
* **Nazwy pakietów/wzorców** (zwłaszcza COSMIC, Wayfire, Hyprland, Budgie, Qtile, Labwc) – `tools/check-packages.sh`.
  Brakujące są pomijane (`zypper --ignore-unknown`), ale środowisko wtedy będzie niepełne.
* **Moduł QML** – ładowany przez `module.desc` (`qmlPath`); jeśli Twoja wersja Calamares oczekuje innych kluczy,
  zajrzyj do `src/modules/README.md` Calamares. Użyto `Global.insert()` (`io.calamares.core`).
* **Instalacja środowisk wymaga internetu** (jest wymóg w `welcome.conf`). Tryb offline = osobna lista pakietów w squashfs.
* Display manager: tylko **SDDM** w sesji live (inne DM wymagają własnego odpowiednika `10-…`/`99-…`).
* UI jest po polsku (stringi w QML/branding); Calamares tłumaczy własne ekrany sam.

* **Układ repozytorium:** to archiwum zawiera gotowe `dist/` (bez `rootfs/`, `tools/`, `assets/`), więc `build.zsharp` kończy się czytelnym błędem; zlb nakłada `dist/` bezpośrednio. Logo (`zenit-logo.png`, `zenit-icon.png`) trzeba dodać do `dist/etc/calamares/branding/zenit/`.
* **System atomowy** (`zenit-atomic-setup`) i działanie pod zenitd nie były uruchamiane w prawdziwej instalacji — zweryfikuj na VM.

## Zmiany: błąd 106 i autologin

* **Błąd „zypper --non-interactive update returned error code 106”:** powodował go moduł `packages` (backend `zypp` + `update_db: true`
  = pełne `zypper update`, bez `resolv.conf` w chroocie i bez `--gpg-auto-import-keys`; każdy kod ≠ 0 jest dla Calamaresa fatalny).
  Moduł usunięto z `sequence`; sieć, refresh i pakiety bazowe robi `zenitdesktopjob`. Kod 106 jest traktowany jako ostrzeżenie.
  Błąd instalacji pokazuje teraz końcówkę wyjścia zypper.
* **Usuwanie konta live:** `zenitlivecleanup` bierze nazwę z `LIVE_USER` (`removeuser` miał na sztywno `liveuser`).
* **Znany drobiazg:** na ekranie powitalnym tekst listy wymagań jest ciemny na ciemnym tle (kolor ustawia sam Calamares; styl QSS go nie zmienia).

## Zmiany: „Bootloader installation error” (grub2-install … returned error code 1)

* **Przyczyna:** obraz jest budowany z `packages.recommends = false`, a `efibootmgr` nie był na liście pakietów. `grub2-install
  --target=x86_64-efi` rejestruje wpis w NVRAM właśnie przez `efibootmgr`, więc bez niego (albo bez zamontowanego `efivarfs`
  w chroocie) kończy się kodem 1. Wbudowany moduł `bootloader` Calamaresa uruchamia to polecenie raz i nie pokazuje powodu.
* **Naprawa 1 (obraz):** `efibootmgr` dopisany do `packages/zlb.list` (repo Zenit), do szablonu `zlb init` i przykładu `minimal` (repo zlb).
* **Naprawa 2 (instalator):** nowy moduł `zenitbootloader` zastępuje `bootloader` w `sequence`. Kolejno: sprawdza, że `/boot/efi`
  jest zamontowane; doinstalowuje brakujące `grub2`, `grub2-<platforma>`, `efibootmgr`; montuje `efivarfs` w chroocie; próbuje
  `grub2-install` (1) jak dotąd, (2) z `--no-nvram`, (3) z `--removable` (EFI/BOOT/BOOTX64.EFI); kopiuje fallback `EFI/BOOT`;
  rejestruje wpis `efibootmgr` ręcznie; generuje `grub.cfg`; przy Secure Boot woła `shim-install`. Gdy wszystkie próby zawiodą,
  okno błędu pokazuje **prawdziwe wyjście** `grub2-install`, a nie tylko „error code 1”.
* **Testy:** `tests/test_bootloader.py` (uruchamiane przez `tests/run.zsharp`).


## Naprawy sesji, tapet i środowisk (zenit-session, zenitsession)

* **`/usr/bin/zenit-session ID polecenie…`** — opakowanie sesji (SDDM → `Exec=`). Log w `~/.cache/zenit/session-ID.log`, `XDG_RUNTIME_DIR`,
  magistrala D-Bus (`dbus-run-session`), zmienne `XDG_*`, renderowanie programowe bez GPU, domyślna konfiguracja (i3) bez nadpisywania,
  start `zenit-wallpaper`. **Cinnamon:** gdy po 40 s nie ma procesu `cinnamon` (pusty ekran z kursorem), sesja restartuje się w trybie 2D.
* **Moduł `zenitsession`** (po `zenitdesktopjob`): sprawdza `required_bins` (brakujące doinstalowuje po ścieżce pliku), generuje plik sesji z
  `session_fallback` (np. brakujące **LXDE** w SDDM), przepisuje `Exec=` środowisk z `wrap: true` (cosmic, cinnamon, lxde, budgie, enlightenment,
  wayfire, i3), zapisuje `/etc/zenit/desktops-report`. W działającym systemie: `sudo zenit-session-fix [--install]`.
* **`zenitdesktopjob`:** lista `fallback` także wtedy, gdy pattern nie istnieje/nic nie zainstalował (LXDE), `extras` (zależności Cinnamona,
  Budgie, COSMIC), `recommends: true` dla Cinnamona, `/etc/zenit/desktops-failed` dla środowisk, które się nie zainstalowały.
* **Tapety:** `zenit-wallpaper` sam znajduje gniazdo Wayland i magistralę D-Bus (wcześniej startował przed kompozytorem i nigdy nie ustawiał
  tapety w Wayfire), czeka na pulpit (Budgie, Cinnamon, Enlightenment), weryfikuje zapis gsettings; `wallpaper-setup` dodaje systemową bazę dconf.
* **Blue Environment:** zapasowe wydanie `v0.9` (źródła i konfiguracja labwc 0.9.0); do czasu publikacji `v0.9` używane jest najnowsze istniejące wydanie.
* Narzędzia Z# w systemie: patrz repozytorium Zenit (zsi, zsc, **zzc**, **zst**).
