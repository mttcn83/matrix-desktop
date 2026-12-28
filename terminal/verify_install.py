"""Test user installation with disposable XDG paths and isolated GSettings."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--profile", action="store_true")
parser.add_argument("--dots", action="store_true")
args = parser.parse_args()
root = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as folder:
    home = Path(folder)
    env = dict(os.environ, HOME=folder, GSETTINGS_BACKEND="keyfile",
               XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local/share"),
               XDG_STATE_HOME=str(home / ".local/state"), XDG_CACHE_HOME=str(home / ".cache"))
    for name in ("DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "WAYLAND_DISPLAY"):
        env.pop(name, None)

    def run(*command, conflict=False):
        result = subprocess.run(command, cwd=root, env=env, text=True, capture_output=True, timeout=20)
        if conflict:
            assert result.returncode != 0 and "left untouched" in result.stderr, result
        elif result.returncode != 0:
            sys.exit(result.stdout + result.stderr)
        return result.stdout.strip()

    install = [sys.executable, "-B", "install.py", "--fish", "--fastfetch"]
    if args.dots:
        install.append("--dots")
    greeting = home / ".config/fish/functions/fish_greeting.fish"
    greeting.parent.mkdir(parents=True)
    greeting.write_text("existing greeting")
    run(*install, conflict=True)
    assert greeting.read_text() == "existing greeting"
    assert not (home / ".local/bin/picofetch").exists()
    greeting.unlink()
    greeting.symlink_to(home / "unused")
    run(*install, conflict=True)
    assert greeting.is_symlink() and not (home / "unused").exists()
    greeting.unlink()
    run(*install)
    assert not run(*install)
    print("Conflicts, symlinks and repeat installation passed")
    print(run(sys.executable, "-B", "verify_fish.py"))

    if args.profile:
        settings = ["gsettings", "get", "org.gnome.Ptyxis"]
        previous = run(*settings, "default-profile-uuid")
        activate = [sys.executable, "-B", "profile.py"]
        run(*activate)
        selected = run(*settings, "default-profile-uuid")
        assert selected != previous
        run(*activate)
        assert run(*settings, "default-profile-uuid") == selected
        run("gsettings", "set", "org.gnome.Ptyxis", "default-rows", "44")
        run(*activate, "--restore")
        assert run(*settings, "default-profile-uuid") == previous
        assert run(*settings, "default-rows") == "uint32 44"
        print("Ptyxis activation, reactivation and restoration passed")
