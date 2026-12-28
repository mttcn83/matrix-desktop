# Security and privacy

Download the setup bundle from this repository's release and compare its SHA-256 value with the published checksums. Keep the extracted folder under your control. Run the installer as your desktop user. It requests Fedora package installation separately when necessary.

The shell extensions run with access to your GNOME session. They can see notifications, active windows, media metadata and shortcuts. The screenshot shortcut uses the unlocked desktop and GNOME's normal screenshot storage. The monitor starts its local helper when its page opens. Review [the controls](desktop/tubes@local/NOTES.md) before changing defaults. In particular, enabling online lyrics transmits track metadata to the configured services. Keep external timing integrations disabled unless you trust the software installed separately on your account.

Local preferences, bookmarks, icon caches and recovery files can contain private details. Do not share these directories, complete logs or screenshots of your own data when reporting problems. Use a private report to the repository owner and include the release version, GNOME version, steps and a minimal example using test files.

## Release checks

Review the locked Rust dependencies against [RustSec](https://rustsec.org/) and [OSV](https://osv.dev/). Test the Python helpers and Fish integration, inspect the file list, run a secret scan and exercise setup with a disposable profile. Check both the normal and failed installation paths. Keep Fedora packages current, including the libraries used to decode fonts and images. Automated scanning is limited to known issues and the files tested.
