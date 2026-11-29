#!/usr/bin/env python3
# Test mostka Calamares → Z# (dist/etc/calamares/modules/zenitdesktopjob/main.py) bez Calamaresa.
#
#   ZZC=/ścieżka/zzc ZS_HOME=/ścieżka/Z-Sharp python3 tests/test_bridge.py
#
# Kompiluje main.zsharp zzc-em do zenitdesktopjob.bin w kopii modułu, podstawia atrapę `chroot`
# (zapisuje wywołania) i sprawdza protokół postępu/błędów oraz wybór runnera.
import importlib.util, json, os, shutil, stat, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOD = os.path.join(ROOT, "dist/etc/calamares/modules/zenitdesktopjob")


def load_bridge(path):
    spec = importlib.util.spec_from_file_location("zenit_bridge", os.path.join(path, "main.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class BridgeParse(unittest.TestCase):
    def setUp(self):
        self.b = load_bridge(MOD)

    def test_progress(self):
        self.assertEqual(self.b.parse_line("@@zenit@@ PROGRESS 0.5\n"), ("progress", 0.5))
        self.assertEqual(self.b.parse_line("zypper...@@zenit@@ PROGRESS 2\n"), ("progress", 1.0))

    def test_error(self):
        k, v = self.b.parse_line("@@zenit@@ ERROR\tTytuł\tOpis\n")
        self.assertEqual((k, v), ("error", ("Tytuł", "Opis")))

    def test_log(self):
        self.assertEqual(self.b.parse_line("Retrieving repository...\n"), ("log", "Retrieving repository..."))

    def test_module_desc_interface(self):
        desc = open(os.path.join(MOD, "module.desc"), encoding="utf-8").read()
        self.assertIn('interface: "python"', desc)
        self.assertNotIn('interface: "Z#"', desc)
        self.assertTrue(os.path.isfile(os.path.join(MOD, "desktops.json")))
        json.load(open(os.path.join(MOD, "desktops.json"), encoding="utf-8"))


@unittest.skipUnless(os.environ.get("ZZC") and os.environ.get("ZS_HOME"), "ustaw ZZC i ZS_HOME, żeby skompilować main.zsharp")
class BridgeRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="zbridge-")
        cls.mod = os.path.join(cls.tmp, "mod")
        shutil.copytree(MOD, cls.mod)
        r = subprocess.run([os.environ["ZZC"], os.path.join(cls.mod, "main.zsharp"), "-o",
                            os.path.join(cls.mod, "zenitdesktopjob.bin")], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(r.stderr)
        os.makedirs(os.path.join(cls.tmp, "bin"))
        cls.log = os.path.join(cls.tmp, "chroot.log")
        fake = os.path.join(cls.tmp, "bin", "chroot")
        open(fake, "w").write('#!/bin/sh\necho "$@" >> %s\nexit ${FAKE_RC:-0}\n' % cls.log)
        os.chmod(fake, 0o755)
        cls.bridge = load_bridge(cls.mod)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        open(self.log, "w").close()
        self.root = tempfile.mkdtemp(prefix="root-", dir=self.tmp)
        os.makedirs(self.root + "/etc")
        os.environ["PATH"] = os.path.join(self.tmp, "bin") + os.pathsep + os.environ["PATH"].replace(os.path.join(self.tmp, "bin") + os.pathsep, "")
        os.environ.pop("FAKE_RC", None)

    def calls(self):
        return open(self.log).read().splitlines()

    def test_install_two_desktops(self):
        prog = []
        err = self.bridge.execute(self.root, "plasma,xfce", prog.append)
        self.assertIsNone(err)
        self.assertEqual(prog[-1], 1.0)
        self.assertEqual(prog, sorted(prog))
        c = "\n".join(self.calls())
        self.assertIn("pattern:kde_plasma", c)
        self.assertIn("pattern:xfce_basic", c)
        self.assertIn("sddm", c)
        self.assertIn("systemctl enable display-manager.service", c)
        self.assertEqual(open(self.root + "/etc/zenit/desktops").read().split()[-2:], ["plasma", "xfce"])
        self.assertIn('DISPLAYMANAGER="sddm"', open(self.root + "/etc/sysconfig/displaymanager").read())

    def test_zenitd_enables_via_zenitctl(self):
        os.makedirs(self.root + "/usr/lib/zenit")
        open(self.root + "/usr/lib/zenit/zenitd", "w").close()
        os.makedirs(self.root + "/usr/bin")
        open(self.root + "/usr/bin/zenitctl", "w").close()
        self.assertIsNone(self.bridge.execute(self.root, "plasma"))
        self.assertTrue(any("zenitctl enable sddm.service" in l for l in self.calls()))
        self.assertFalse(any("systemctl enable" in l for l in self.calls()))

    def test_unknown_desktop_is_error(self):
        err = self.bridge.execute(self.root, "nie-ma-takiego")
        self.assertIsNotNone(err)
        self.assertIn("środowisk", err[0].lower() + err[1].lower())

    def test_placeholder_skipped(self):
        err = self.bridge.execute(self.root, "blue")
        self.assertIsNotNone(err)

    def test_no_root(self):
        self.assertIsNotNone(self.bridge.execute("", "plasma"))

    def test_gnome_uses_gdm(self):
        self.assertIsNone(self.bridge.execute(self.root, "gnome"))
        self.assertIn('DISPLAYMANAGER="gdm"', open(self.root + "/etc/sysconfig/displaymanager").read())


@unittest.skipUnless(os.environ.get("ZZC") and os.environ.get("ZS_HOME"), "ustaw ZZC i ZS_HOME")
class AtomicSetup(unittest.TestCase):
    """zenit-atomic-setup na atrapie roota (ZENIT_ATOMIC_ROOT): fstab, grub, idempotencja, no-op bez markera."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="zatomic-")
        src = os.path.join(cls.tmp, "zas.zsharp")
        shutil.copy(os.path.join(ROOT, "dist/usr/bin/zenit-atomic-setup"), src)
        cls.bin = os.path.join(cls.tmp, "zas")
        r = subprocess.run([os.environ["ZZC"], src, "-o", cls.bin], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(r.stderr)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def mkroot(self, atomic=True):
        root = tempfile.mkdtemp(dir=self.tmp)
        os.makedirs(root + "/etc/zenit"); os.makedirs(root + "/etc/default")
        with open(root + "/etc/fstab", "w") as f:
            f.write("UUID=a / btrfs defaults,subvol=/@ 0 0\nUUID=a /var btrfs defaults,subvol=/@/var 0 0\n")
        with open(root + "/etc/default/grub", "w") as f:
            f.write('GRUB_CMDLINE_LINUX_DEFAULT="quiet"\n')
        if atomic:
            open(root + "/etc/zenit/atomic", "w").close()
        return root

    def run_setup(self, root):
        return subprocess.run([self.bin], env=dict(os.environ, ZENIT_ATOMIC_ROOT=root), capture_output=True, text=True)

    def test_patches_and_is_idempotent(self):
        root = self.mkroot()
        for _ in range(2):
            self.assertEqual(self.run_setup(root).returncode, 0)
        fstab = open(root + "/etc/fstab").read()
        self.assertIn("/ btrfs defaults,subvol=/@,ro 0 0", fstab)
        self.assertEqual(fstab.count("overlay /etc overlay"), 1)
        self.assertEqual(fstab.count(",ro "), 1)
        self.assertEqual(open(root + "/etc/default/grub").read().count(" ro"), 1)
        self.assertTrue(os.path.isdir(root + "/var/lib/overlay/etc/work"))
        self.assertIn("ATOMIC_READY", open(root + "/etc/zenit/atomic.conf").read())

    def test_noop_when_not_atomic(self):
        root = self.mkroot(atomic=False)
        r = self.run_setup(root)
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("ro", open(root + "/etc/fstab").read().split("subvol=/@")[1].split()[0])
        self.assertFalse(os.path.exists(root + "/etc/zenit/atomic.conf"))


@unittest.skipUnless(os.environ.get("ZZC") and os.environ.get("ZS_HOME"), "ustaw ZZC i ZS_HOME")
class Fallback(unittest.TestCase):
    def test_broken_bin_falls_through_to_next_runner(self):
        d = tempfile.mkdtemp()
        try:
            shutil.copytree(MOD, d + "/m")
            # "binarka" z nieistniejącym interpreterem → OSError/126 → następny runner (fałszywy zsi uruchamiający zzc run)
            bad = d + "/m/zenitdesktopjob.bin"
            open(bad, "w").write("#!/nonexistent/loader\n"); os.chmod(bad, 0o755)
            os.makedirs(d + "/bin")
            zsi = d + "/bin/zsi"
            open(zsi, "w").write('#!/bin/sh\nexec "%s" run "$1"\n' % os.environ["ZZC"]); os.chmod(zsi, 0o755)
            ch = d + "/bin/chroot"
            open(ch, "w").write("#!/bin/sh\nexit 0\n"); os.chmod(ch, 0o755)
            root = d + "/root"; os.makedirs(root + "/etc")
            b = load_bridge(d + "/m")
            old = os.environ["PATH"]
            os.environ["PATH"] = d + "/bin" + os.pathsep + old
            try:
                self.assertIsNone(b.execute(root, "xfce"))
            finally:
                os.environ["PATH"] = old
            self.assertTrue(os.path.isfile(root + "/etc/zenit/desktops"))
        finally:
            shutil.rmtree(d, ignore_errors=True)


class NoRunner(unittest.TestCase):
    def test_no_runner_message(self):
        d = tempfile.mkdtemp()
        shutil.copytree(MOD, d + "/m")
        b = load_bridge(d + "/m")
        old = os.environ["PATH"]
        os.environ["PATH"] = "/nonexistent"
        try:
            err = b.execute("/tmp/x", "plasma")
        finally:
            os.environ["PATH"] = old
            shutil.rmtree(d)
        self.assertIsNotNone(err)
        self.assertIn("Z#", err[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
