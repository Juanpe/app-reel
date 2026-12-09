"""The devices reel records on: its own iOS simulator and Android emulator, so it never drives the
ones a developer (or another agent) is using, each in the language of the video, with a clean status
bar, and a recorder that marks exactly when it started.
"""
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import time

from . import ReelError, log


def sh(cmd, check=True, **kw):
    proc = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if check and proc.returncode != 0:
        raise ReelError(f"{' '.join(cmd)} failed:\n{(proc.stderr or proc.stdout).strip()[-800:]}")
    return proc


def now_ms():
    return int(time.time() * 1000)


# ---------------------------------------------------------------- iOS

class IOSSimulator:
    def __init__(self, udid, name):
        self.udid, self.name = udid, name

    @classmethod
    def ensure(cls, device_type="iPhone 17", runtime=None, language="es", region="ES"):
        """reel's own simulator for this device type, booted, in the given language."""
        name = f"reel {device_type}"
        devices = json.loads(sh(["xcrun", "simctl", "list", "devices", "-j"]).stdout)["devices"]
        found = [(rt, d) for rt, ds in devices.items() for d in ds if d["name"] == name and d.get("isAvailable", True)]
        if runtime:
            found = [(rt, d) for rt, d in found if rt.endswith(runtime)]
        if found:
            udid = sorted(found)[-1][1]["udid"]
        else:
            runtime = runtime or cls._latest_runtime()
            log(f"Creating the simulator «{name}» ({runtime.split('.')[-1]})")
            udid = sh(["xcrun", "simctl", "create", name, device_type, runtime]).stdout.strip()
        sim = cls(udid, name)
        sim.boot()
        sim.set_language(language, region)
        sim.clean_status_bar()
        return sim

    @staticmethod
    def _latest_runtime():
        runtimes = json.loads(sh(["xcrun", "simctl", "list", "runtimes", "-j"]).stdout)["runtimes"]
        ios = [r for r in runtimes if r.get("platform") == "iOS" and r.get("isAvailable")]
        if not ios:
            raise ReelError("No iOS simulator runtime installed (Xcode > Settings > Components).")
        return sorted(ios, key=lambda r: [int(x) for x in r["version"].split(".")])[-1]["identifier"]

    def boot(self):
        sh(["xcrun", "simctl", "boot", self.udid], check=False)
        sh(["xcrun", "simctl", "bootstatus", self.udid, "-b"])

    def set_language(self, language, region):
        current = sh(["xcrun", "simctl", "spawn", self.udid, "defaults", "read", "-g", "AppleLanguages"], check=False).stdout
        first = re.search(r'\(\s*"?([A-Za-z]+)', current)
        if first and first.group(1) == language:
            return
        log(f"Setting the simulator to {language}_{region} (it reboots once)")
        sh(["xcrun", "simctl", "spawn", self.udid, "defaults", "write", "-g", "AppleLanguages", "-array", language])
        sh(["xcrun", "simctl", "spawn", self.udid, "defaults", "write", "-g", "AppleLocale", "-string", f"{language}_{region}"])
        sh(["xcrun", "simctl", "shutdown", self.udid])
        self.boot()

    def clean_status_bar(self):
        sh(["xcrun", "simctl", "status_bar", self.udid, "override", "--time", "9:41", "--dataNetwork", "wifi",
            "--wifiMode", "active", "--wifiBars", "3", "--cellularMode", "active", "--cellularBars", "4",
            "--batteryState", "charged", "--batteryLevel", "100"], check=False)

    def install(self, app_path, bundle_id, fresh=True):
        """Installs the app; fresh removes it first (its data and keychain go with it)."""
        if fresh:
            sh(["xcrun", "simctl", "terminate", self.udid, bundle_id], check=False)
            sh(["xcrun", "simctl", "uninstall", self.udid, bundle_id], check=False)
            sh(["xcrun", "simctl", "keychain", self.udid, "reset"], check=False)
        for attempt in range(3):
            # Right after a boot the first install sometimes fails ("Failed to locate promise").
            proc = sh(["xcrun", "simctl", "install", self.udid, app_path], check=False)
            if proc.returncode == 0:
                return
            time.sleep(4)
        raise ReelError(f"Couldn't install {app_path} on {self.name}:\n{proc.stderr.strip()[-600:]}")

    def recorder(self, out):
        return IOSRecorder(self.udid, out)


class IOSRecorder:
    def __init__(self, udid, out):
        self.udid, self.out, self.proc, self.start_ms = udid, out, None, None

    def __enter__(self):
        # Launched directly (not through a shell) so it gets the SIGINT that finishes the file.
        self.proc = subprocess.Popen(["xcrun", "simctl", "io", self.udid, "recordVideo", "--codec", "h264",
                                      "--force", self.out], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, start_new_session=True)
        deadline = time.time() + 15
        while time.time() < deadline:
            line = self.proc.stdout.readline()
            if "Recording started" in line:
                self.start_ms = now_ms()
                break
            if self.proc.poll() is not None:
                raise ReelError("The simulator's video recording stopped before it started.")
        if self.start_ms is None:
            self.stop()
            raise ReelError("The simulator's video recording didn't start.")
        time.sleep(0.5)
        return self

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGINT)
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def __exit__(self, *exc):
        time.sleep(0.8)
        self.stop()


# ---------------------------------------------------------------- Android

def android_home():
    for candidate in (os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"),
                      os.path.expanduser("~/Library/Android/sdk"), os.path.expanduser("~/Android/Sdk")):
        if candidate and os.path.isdir(candidate):
            return candidate
    return None


def android_tool(name):
    home = android_home()
    paths = {"adb": "platform-tools/adb", "emulator": "emulator/emulator",
             "avdmanager": "cmdline-tools/latest/bin/avdmanager"}
    if home and os.path.exists(os.path.join(home, paths[name])):
        return os.path.join(home, paths[name])
    return shutil.which(name)


class AndroidEmulator:
    def __init__(self, serial, avd):
        self.serial, self.avd = serial, avd
        self.adb = android_tool("adb")

    def shell(self, *args, check=True):
        return sh([self.adb, "-s", self.serial, "shell", *args], check=check)

    @classmethod
    def ensure(cls, avd="reel_pixel", device="pixel_7", language="es", region="ES"):
        """reel's own emulator, booted headless in the given language (created the first time)."""
        adb, emulator = android_tool("adb"), android_tool("emulator")
        if not adb or not emulator:
            raise ReelError("Android SDK not found: set ANDROID_HOME (adb and the emulator are needed).")
        serial = cls._running(adb, avd)
        if not serial:
            if avd not in sh([emulator, "-list-avds"]).stdout.split():
                cls._create(avd, device)
            log(f"Starting the emulator «{avd}» (headless, {language}-{region})")
            before = set(cls._serials(adb))
            subprocess.Popen([emulator, "-avd", avd, "-no-window", "-no-audio", "-no-boot-anim", "-no-snapshot-save",
                              "-change-locale", f"{language}-{region}"], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            deadline = time.time() + 240
            while time.time() < deadline and not serial:
                time.sleep(2)
                new = [s for s in cls._serials(adb) if s not in before]
                serial = next((s for s in new if cls._avd_name(adb, s) == avd), None)
            if not serial:
                raise ReelError(f"The emulator «{avd}» didn't come up in 4 minutes.")
        emu = cls(serial, avd)
        emu.wait_boot()
        emu.clean_status_bar()
        return emu

    @staticmethod
    def _serials(adb):
        out = sh([adb, "devices"]).stdout.splitlines()[1:]
        return [l.split()[0] for l in out if l.strip().startswith("emulator-")]

    @staticmethod
    def _avd_name(adb, serial):
        out = sh([adb, "-s", serial, "emu", "avd", "name"], check=False).stdout.splitlines()
        return out[0].strip() if out else None

    @classmethod
    def _running(cls, adb, avd):
        return next((s for s in cls._serials(adb) if cls._avd_name(adb, s) == avd), None)

    @staticmethod
    def _create(avd, device):
        home = android_home()
        images = sorted(glob.glob(os.path.join(home, "system-images", "android-*", "google_apis*", "*")),
                        key=lambda p: int(p.split("android-")[1].split(os.sep)[0].split("-")[0] or 0))
        if not images:
            raise ReelError("No Android system image installed (Android Studio > SDK Manager).")
        package = ";".join(os.path.relpath(images[-1], home).split(os.sep))
        log(f"Creating the emulator «{avd}» from {package}")
        avdmanager = android_tool("avdmanager")
        if not avdmanager:
            raise ReelError("avdmanager not found: install Android SDK Command-line Tools.")
        sh([avdmanager, "create", "avd", "-n", avd, "-k", package, "-d", device], input="no\n")

    def wait_boot(self):
        deadline = time.time() + 240
        while time.time() < deadline:
            booted = self.shell("getprop", "sys.boot_completed", check=False).stdout.strip() == "1"
            # The package manager answers a little after boot_completed.
            if booted and self.shell("pm", "path", "android", check=False).stdout.startswith("package:"):
                return
            time.sleep(2)
        raise ReelError(f"{self.serial} didn't finish booting.")

    def clean_status_bar(self):
        self.shell("settings", "put", "global", "sysui_demo_allowed", "1", check=False)
        for extra in (["-e", "command", "enter"],
                      ["-e", "command", "clock", "-e", "hhmm", "0941"],
                      ["-e", "command", "battery", "-e", "level", "100", "-e", "plugged", "false"],
                      ["-e", "command", "network", "-e", "wifi", "show", "-e", "level", "4"],
                      ["-e", "command", "network", "-e", "mobile", "show", "-e", "level", "4"],
                      ["-e", "command", "notifications", "-e", "visible", "false"]):
            self.shell("am", "broadcast", "-a", "com.android.systemui.demo", *extra, check=False)

    def install(self, apk, package, language="es", region="ES", fresh=True):
        for attempt in range(3):
            proc = sh([self.adb, "-s", self.serial, "install", "-r", apk], check=False)
            if proc.returncode == 0:
                break
            time.sleep(5)
        else:
            raise ReelError(f"Couldn't install {apk} on {self.serial}:\n{(proc.stderr or proc.stdout).strip()[-600:]}")
        if fresh:
            self.shell("pm", "clear", package)
        # Clearing the app also clears its own language; set it again.
        self.shell("cmd", "locale", "set-app-locales", package, "--locales", f"{language}-{region}", check=False)

    def recorder(self, out):
        return AndroidRecorder(self, out)


class AndroidRecorder:
    REMOTE = "/sdcard/reel-recording.mp4"

    def __init__(self, emu, out):
        self.emu, self.out, self.proc, self.start_ms = emu, out, None, None

    def __enter__(self):
        self.emu.shell("rm", "-f", self.REMOTE, check=False)
        # Maestro's own recording runs at 100 kbps; 8 Mbps keeps the text sharp.
        self.proc = subprocess.Popen([self.emu.adb, "-s", self.emu.serial, "shell", "screenrecord", "--bit-rate",
                                      "8000000", self.REMOTE], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
        self.start_ms = now_ms() + 300
        time.sleep(1.0)
        return self

    def __exit__(self, *exc):
        time.sleep(0.8)
        self.emu.shell("pkill", "-INT", "screenrecord", check=False)
        try:
            self.proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        time.sleep(1.0)
        sh([self.emu.adb, "-s", self.emu.serial, "pull", self.REMOTE, self.out])
        self.emu.shell("rm", "-f", self.REMOTE, check=False)
