#!/usr/bin/env python3
"""Activate a Matrix profile in Ptyxis or restore the previous defaults."""
import argparse
import json
import os
from pathlib import Path
import shutil
import uuid

from gi.repository import Gio, GLib

from install import install

SETTINGS = {
    "font-name": "Matrix Dots,CaskaydiaCove Nerd Font Mono,Monospace 11",
    "use-system-font": False, "interface-style": "dark",
    "cursor-shape": "block", "audible-bell": False, "visual-bell": True,
    "window-size": (104, 31), "default-columns": 104, "default-rows": 31,
}
DEFAULT = "default-profile-uuid"


def settings(name, path=None):
    schema = Gio.SettingsSchemaSource.get_default().lookup(name, True)
    if schema is None:
        raise SystemExit(f"Missing {name}. Install Ptyxis first.")
    return Gio.Settings.new_full(schema, None, path)


def apply(obj, values):
    obj.delay()
    for key, value in values.items():
        if value is None:
            obj.reset(key)
            continue
        if not isinstance(value, GLib.Variant):
            value = GLib.Variant(obj.get_value(key).get_type_string(), value)
        if not obj.set_value(key, value):
            obj.revert()
            raise SystemExit(f"Ptyxis rejected {key}")
    obj.apply()
    Gio.Settings.sync()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restore", action="store_true", help="Restore defaults and keep the profile selectable")
    opts = parser.parse_args()
    state = Path(GLib.get_user_state_dir()) / "matrix-terminal/before.json"
    global_settings = settings("org.gnome.Ptyxis")

    if state.exists():
        snapshot = json.loads(state.read_text())
        token = uuid.UUID(hex=snapshot["uuid"]).hex
    elif opts.restore:
        parser.error("No saved defaults to restore")
    else:
        token = uuid.uuid4().hex
        previous = {}
        for key in [*SETTINGS, DEFAULT]:
            value = global_settings.get_user_value(key)
            previous[key] = value.print_(True) if value is not None else None
        snapshot = {"uuid": token, "settings": previous}

    if opts.restore:
        values = {}
        for key, expected in {**SETTINGS, DEFAULT: token}.items():
            if global_settings.get_value(key).unpack() != expected:
                continue  # Preserve edits made after activation.
            previous = snapshot["settings"][key]
            kind = global_settings.get_value(key).get_type()
            values[key] = GLib.Variant.parse(kind, previous, None, None) if previous is not None else None
        apply(global_settings, values)
        print("Previous defaults restored. Matrix remains selectable.")
        return

    fish = shutil.which("fish")
    if not fish:
        parser.error("Install Fish first")
    profile = settings("org.gnome.Ptyxis.Profile", f"/org/gnome/Ptyxis/Profiles/{token}/")
    source = Path(__file__).resolve().with_name("matrix.palette")
    target = Path(GLib.get_user_data_dir()) / "org.gnome.Ptyxis/palettes/matrix.palette"
    install([(source, target)])
    if not state.exists():
        state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with state.open("x") as snapshot_file:
            os.fchmod(snapshot_file.fileno(), 0o600)
            json.dump(snapshot, snapshot_file, indent=2)
    profiles = list(global_settings.get_strv("profile-uuids"))
    if token not in profiles:
        apply(profile, {
            "label": "Matrix", "palette": "matrix",
            "custom-command": str(Path(fish).resolve()), "use-custom-command": True,
            "cell-height-scale": 1.04, "scrollback-lines": 30000,
            "bold-is-bright": False, "opacity": 1.0,
        })
        profiles.append(token)
    apply(global_settings, {**SETTINGS, "profile-uuids": profiles, DEFAULT: token})
    print("Matrix is now the default Ptyxis profile.")


if __name__ == "__main__":
    main()
