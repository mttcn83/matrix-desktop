# Matrix Files

A local GTK 4 and libadwaita file manager for GNOME. The file engine is written in Rust. It lists folders, searches names and measures allocated disk space. The GTK interface uses Python and PyGObject for native tabs, previews, the clipboard and file operations. No background indexing or network service is required.

## Build and run

Run these commands from the `files` directory on Linux. Use a Rust toolchain supporting edition 2024, Python 3 with PyGObject and GioUnix, GTK 4 and libadwaita. GNOME Desktop 4 thumbnail support is optional. The app follows the desktop icon theme and uses Geist and Doto when installed.

```sh
cargo build --manifest-path engine/Cargo.toml --release --locked
./app.py
```

To install just for your account, choose a fresh staging directory and install `desktop-file-utils` for desktop entry validation.

```sh
bash packaging/stage.sh .scratch/runtime
bash packaging/install.sh .scratch/runtime
```

Staging includes only the runtime, assets and a portable launcher template. Installation resolves the target account's data directory, adds the app to the launcher and creates `~/.local/bin/matrix-files`. It refuses to overwrite existing installations or occupied paths. To open a folder directly, run `~/.local/bin/matrix-files /path/to/folder`.

### Optional GNOME defaults

Installing leaves folder handling alone. To set Matrix Files as your folder handler, run `python3 -IB packaging/defaults.py apply`. This also replaces an existing Nautilus dock pin and assigns **Super + E** to Home if Home has no shortcut. The helper requires a previous file manager it can restore. Run `python3 -IB packaging/defaults.py restore` to undo these changes while keeping Matrix Files installed.

## Finding files and checking storage

Open **Matrix Files** from the app launcher. Double-click a folder to open it. Middle-click opens a new tab. Click **…** to browse the parent folders hidden in a long path. Click the current breadcrumb or press **Ctrl + L** to enter a path. Type to start a search, then press Enter. **Ctrl + F** searches the open folder and its subfolders. **Ctrl + H** includes hidden and backup files in browsing and search. Empty folders offer a shortcut to create a folder. An empty search result lets you edit the query.

**Ctrl + I** or **More options → Filter This Folder** narrows the current tab to names containing what you type. The filter ignores capitalization and uses the loaded folder contents. For example, type `.pdf` to see matching names and their count. Press **Enter** to focus the results or **Esc** to show everything again. The filter follows grid and list changes and clears when you navigate away.

**Disks** lists mounted local volumes and shows used space, free space, capacity and a warning when space is low. Open a drive by clicking its name or capacity bar. Press **Analyze** to see what occupies it. Shared Fedora root and home storage is counted once. Physical installer media stay accessible from the sidebar, and Disks still shows writable partitions on the same USB drive. Virtual loop devices and hidden mounts are omitted. QuietGuard decoys are excluded from browsing, search and disk usage even with hidden files shown.

On a Full desktop install with Matrix Files as the default manager, a browser’s **Show in folder** command selects the downloaded file. Apps with their own file choosers keep using them. If GNOME Files already owns the file manager service, the change takes effect on your next sign-in.

**Disk Usage** measures the current folder, including hidden files. **Breakdown** ranks its immediate children by the space each occupies, including nested files. Double-click a folder to go deeper. **Largest files** ranks individual files across the scan. Double-click a file or click the arrow at its right to select it in its folder. Use **Alt + Left** to return. A scan is read-only. You can stop it or navigate away at any time.

Opening subfolders, going back and switching views reuse the same in-memory scan. Use **Refresh** or **F5** to measure the current folder again after files change. Closing the tab or leaving Disk Usage for ordinary browsing releases the scan. Revealing a file keeps the scan available for Back. Each window keeps at most one idle index. If a tree exceeds the 320 MiB index budget, the scan still returns the full totals and opening a subfolder starts a fresh scan.

Each bar and percentage shows the item's share of the entire scan. Measurements use allocated blocks as in du. A shared hard link counts once. Sparse files, transparent compression and shared Btrfs extents can make these values differ from file sizes or from the space reclaimed by deleting a file. A root scan includes a shared Btrfs /home and skips other mounts. Scan another drive separately. Unreadable items and other mounts are reported in the footer. Search is capped at 5,000 matches. Disk Usage returns the 500 largest immediate entries and the 200 largest regular files.

## Everyday controls

| Shortcut | Action |
|---|---|
| Ctrl + T / Ctrl + W | Open or close a tab |
| Ctrl + Shift + T | Reopen the last closed tab |
| Ctrl + N | Open another window |
| Alt + Left / Right / Up | Back, forward, parent |
| Ctrl + I / Ctrl + F | Filter this folder / search including subfolders |
| Ctrl + 1 / Ctrl + 2 | Grid or list |
| Ctrl + plus / minus / 0 | Enlarge, shrink or reset grid icons |
| Ctrl + D | Toggle bookmark |
| Ctrl + Shift + D | Show disks |
| Ctrl + U | Analyze current folder |
| Ctrl + Shift + N | Create folder |
| F2 / Space | Rename or show properties |
| Ctrl + C / X / V | Copy, cut, paste |
| Ctrl + Shift + C | Copy selected paths |
| Delete | Confirm a move to Trash |
| F5 / F9 | Refresh or toggle sidebar |

Closed the wrong tab? Press **Ctrl + Shift + T** or choose **Reopen Closed Tab** from the **…** menu. Each window remembers its last eight closed tabs in memory, newest first. Reopening a tab restores its position, search, sort order, scroll position and Back and Forward history. Selections share a budget of 512 paths per closed tab. Larger selections are cleared. Disk Usage releases its index when closed and takes a fresh measurement when reopened. Closing the window clears the history.

Drag and drop copies. Use Cut and Paste inside Matrix Files to move. Existing destinations are never silently overwritten. Pasting a copy into its original folder makes a duplicate. Transfers commit one item at a time. Stopping a batch leaves completed items in place. Cross-drive moves publish the copy before removing the original. A failed move can leave copies in both places. Check the error and both locations before retrying.

Recovery in Trash, special GVfs locations and applications that directly request GNOME's FileManager1 service can still open Nautilus. The optional defaults helper routes ordinary local folder requests to Matrix Files. It does not replace system file pickers, mount partitions or partition drives. Existing defaults for files stay intact.

## Local data

The default runtime location is `~/.local/share/matrix-files`. Bookmarks and view preferences stay in `~/.config/matrix-files/settings.json`. The optional defaults helper records the prior folder handler, GNOME favorites and Home shortcut in `~/.local/state/matrix-files/before-default/settings.json`. All three locations follow the corresponding XDG environment variables.

## Verification

After building, run these checks from `files`. Choose another empty staging path if you already used this one.

```sh
cargo test --manifest-path engine/Cargo.toml --release --locked
python3 -B -m unittest test_actions
bash qa/run.sh
bash qa/reveal.sh
bash packaging/stage.sh .scratch/registration
bash qa/association.sh .scratch/registration
```

The integration tests use disposable profiles under `.scratch/`, private D-Bus sessions and a headless Mutter display. They require `dbus-run-session`, Mutter, GNOME Shell and settings daemon schemas, an existing folder handler, `xdg-utils` and `desktop-file-utils`. The GUI suite uses sample files and tests navigation, clipboard operations, Trash, search, large folders and disk usage. The registration suite tests a separate installation, checks that the original handler survives, opens folders through GIO and verifies that changed defaults can be restored. Test logs and images stay in the ignored scratch directory and can include local mount labels.
