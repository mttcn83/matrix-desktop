# Matrix Terminal

PicoFetch draws an animated red and white koi beside a Linux system snapshot. Run it directly or use the Fish greeting and optional Ptyxis profile. The renderer reads local system files and runs once. It uses no background service or network access.

## Try it first

Use Linux with a C11 compiler, Bash, Python 3.11 or newer and Pycairo. The Fedora packages for the compiler and Python bindings are `gcc` and `python3-cairo`. Run these commands from the terminal source directory.

```sh
./build
python3 verify.py
./picofetch --welcome
./picofetch --swim
```

The build generates `art.h` and a matching Fastfetch preset from the vector artwork. It uses the system compiler and dynamically links the system C library. Set `CC` to select a different compiler.

- `--welcome` reveals the koi and fills the meters. Typing skips to the finished frame. The greeting adapts to resizes and uses a smaller fish on narrow displays. At 20–42 columns it shows art alone, and below 20 columns it shows text.
- `--swim` plays one tail stroke in the medium and large layouts. `--animate` reveals the artwork. `--static` renders one frame.
- `--mini` shortens the report. `--plain` disables colors and motion. `--no-logo` omits the artwork. Pipes always receive a single frame.

Hardware details depend on Linux exposing the relevant files. The graphics rows use the system PCI database when installed and fall back to numeric device IDs. The battery row reads BAT0 and ADP0 when present.

## Install for your account

Run `./install.py` to add just `~/.local/bin/picofetch`. Add that directory to your PATH if needed. These optional flags can be combined.

```sh
./install.py --fish --dots --fastfetch
```

- `--fish` adds the prompt, greeting, title, colors and completions to the user Fish configuration. It works in new interactive shells. Your account login shell stays unchanged.
- `--dots` generates the Matrix Dots font for the Unicode Braille range using Python fontTools. Install fontTools separately. Run `fc-cache -f` if a running desktop hasn't discovered the font.
- `--fastfetch` adds the generated static preset to the Fastfetch configuration directory.

The installer checks every target before writing. It leaves conflicting files and symlinks alone. Move aside any settings you want to replace and retain your backups. Repeating an identical installation is safe. The user config and data paths honor `XDG_CONFIG_HOME` and `XDG_DATA_HOME`.

For a static greeting, set `set -gx PICO_NO_MOTION 1` in your Fish configuration. To skip the greeting, use `set -gx MATRIX_QUIET 1`.

## Optional Ptyxis profile

After installing the Fish integration, run `./profile.py` with Ptyxis and PyGObject installed. This selects the Matrix profile and changes the application’s shared font, dark style, window dimensions, cursor and bell preferences. The font list uses Matrix Dots for Braille and prefers CaskaydiaCove Nerd Font Mono with a monospace fallback. Install the latter separately if you want its Git branch glyph.

Run `./profile.py --restore` to restore the previous defaults recorded under `$XDG_STATE_HOME/matrix-terminal/before.json` (normally `~/.local/state/matrix-terminal/before.json`). This preserves subsequent edits and leaves the profile selectable. The installer prints the new paths so you can remove only the files it created if you later uninstall the integration.

## Verification

`python3 verify.py` tests the local binary through Linux pseudo-terminals, including resizes, cursor restoration, plain output and control characters. `python3 verify_install.py` uses a disposable home directory and private Fish sessions. Add `--profile` to check activation and restoration with an isolated GSettings backend. Add `--dots` to check font generation. The optional integration tests target Fish 4 with prompt marking and Ptyxis 50. The benchmark in `bench.py` measures process startup and formatting with output redirected to the null device.

## Distribution

This directory contains source, original drawing and font generators, a palette, Fish scripts and tests. No third-party font files, prebuilt renderer, system libraries or application binaries are bundled. Pycairo is used at build time. Fish, Fastfetch, Ptyxis, PyGObject, and fontTools are separate optional dependencies, each distributed under its own terms.
