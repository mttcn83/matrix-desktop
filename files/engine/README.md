# Matrix file worker

Build with `cargo build --release --locked`. Run the isolated integration tests with `cargo test --release --locked` on Linux. The disk usage comparison uses GNU `du`.

The GTK client launches one read-only process per scan. Each complete line of stdout is an independent JSON object. Terminate the process when cancelling or discarding the scan. Exit code zero indicates completion. Invalid requests and inaccessible roots emit an `error` with a `message` and exit unsuccessfully. Inaccessible descendants count toward `skipped`.

* `matrix-engine list /path [--hidden]` sorts directories first, then names case-insensitively.
* `matrix-engine search /path query [--hidden]` performs a recursive case-insensitive substring search. It returns at most 5,000 hits, setting `truncated` only when it finds another match.
* Both emit `batch` objects with up to 128 `items`, followed by `done` with `count`, `skipped` and `truncated`. Hidden dot entries and trailing-tilde backups are omitted by default. Directory links are marked as navigable without recursively searching their targets.
* `matrix-engine analyze /path` emits intermittent `progress` with `bytes` and `count`, then one `usage` object. It reports the top 500 direct `children` by subtree allocation and up to 200 `largest` regular files across the tree. `child_count` includes direct children below the cutoff, `count` counts unique non-directory entries, and `mounts` counts excluded filesystem boundaries.
* `matrix-engine usage-session /path` scans once and adds `indexed` to the root usage result. If true, write one absolute, ASCII percent-encoded `file:///` URI per line on stdin, including the final newline. Each line, up to 64 KiB, returns one `usage` for the root or a descendant directory. A non-directory, unknown path or path outside the root returns `miss`. A malformed request returns `error` without ending the session. Close stdin to release the snapshot.

The session stores raw filename bytes and compact records in memory. It computes rankings on demand within the directory’s range, even if the names no longer exist on disk. Start a fresh scan to see changes. Hard links have one owner across the snapshot, so drilling into another directory does not count their bytes twice. At the 320 MiB index budget or on a failed arena reservation, the worker drops the index, finishes the root result with `indexed: false` and exits. The one-shot `analyze` command never builds an index.

All items include `uri`, `name`, `dir`, `link`, `size` in bytes and `mtime` in Unix seconds. Use the URI for operations. Display names can contain replacement characters for non-UTF-8 bytes.

Analysis includes hidden entries, counts symlinks themselves and assigns each multiply linked file to its first encountered path. Allocation comes from 512-byte block counts, including the root directory's own allocation. Reflinks and snapshots can share extents, so totals do not promise how much space deletion would recover.

Recursive search and analysis stay within the starting mount and device. A request for `/` additionally includes the literal `/home` mount if both share a Btrfs superblock according to `/proc/self/mountinfo`. Other mounts, including removable drives and kernel filesystems, can be searched or analyzed by selecting them directly.
