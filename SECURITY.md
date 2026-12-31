# Security policy

## Report a vulnerability

**[Report a vulnerability privately on GitHub](https://github.com/mttcn83/matrix-desktop/security/advisories/new)**. Sign in, give the report a short title and describe the security impact. You can also open **Security → Report a vulnerability** in this repository. Please keep sensitive details out of public issues, discussions and pull requests.

Include what you know, even if you do not have a fix.

- Which Matrix release or commit, Linux distribution and version, and GNOME Shell version were you using?
- Which component and settings were involved? Did you use the setup bundle or a standalone extension?
- What should have happened, what happened instead, and who could be affected?
- What minimal steps reproduce the problem in a disposable profile? Include harmless sample data or a small redacted log if useful.

Use only systems and accounts you control. Stop testing if you encounter someone else’s data. Remove passwords, tokens, personal paths, notifications, audio and private files. Never attach an entire recovery directory or browser profile.

Use the private advisory thread for follow-up and to coordinate disclosure. For ordinary bugs and feature requests, use [GitHub Issues](https://github.com/mttcn83/matrix-desktop/issues/new).

## Versions to check

Start with the [latest stable release](https://github.com/mttcn83/matrix-desktop/releases/latest) or current main branch. If you found a problem on an older version, include that version even if you cannot retest.

## Installation and privacy

Download the setup bundle from this repository's release and compare its SHA-256 value with the published checksums. Keep the extracted folder under your control. Run the installer as your desktop user. It requests system package installation separately when necessary.

The shell extensions run with access to your GNOME session. They can see notifications, active windows, media metadata and shortcuts. The screenshot shortcut uses the unlocked desktop and GNOME's normal screenshot storage. The monitor starts its local helper when its page opens. Review [the controls](desktop/tubes@local/NOTES.md) before changing defaults. In particular, enabling online lyrics transmits track metadata to the configured services. Live audio sources require separate opt-in. PipeWire app labels are local metadata and cannot authenticate which tab is playing. Browsers may combine tabs into one stream. Pause unrelated tabs and calls before matching. The worker stops on ambiguous streams, pause or reader close and does not write audio to disk.

Use trusted local recordings only. File matching runs audio decoders as your desktop user. Treat media files from unknown sources as untrusted. The separate live path consumes raw samples. The installer checks the model digest and Python wheel hashes. See [timing details](lyrics/README.md) for cache locations and controls.

**Matrix Settings → Updates** contacts the GitHub releases API only when you choose **Check**. Choosing **Download & install** retrieves a setup archive from the Matrix repository over HTTPS. The updater checks the asset size and SHA-256 digest returned by GitHub, then checks the extracted build identity before running Matrix Setup as the current user. This trusts the GitHub publisher and release metadata. The download has no separate publisher signature. No background update service is installed.

Notes use a local unencrypted SQLite file. Clock stores selected cities and lap times locally. Removing Matrix preserves this data.

Local preferences, bookmarks, icon caches and recovery files can contain private details. Do not share these directories, complete logs or screenshots of your own data when reporting problems.

## Release checks

Review the locked Rust dependencies against [RustSec](https://rustsec.org/) and [OSV](https://osv.dev/). Test the Python helpers and Fish integration, inspect the file list, run a secret scan and exercise setup with a disposable profile. Check both the normal and failed installation paths. Keep system packages current, including the libraries used to decode fonts and images. Automated scanning is limited to known issues and the files tested.
