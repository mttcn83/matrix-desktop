//! QuietGuard mounts must be excluded before statx, even with hidden files on.
//! Read the kernel's table once per request. Never inspect a mount to identify it.
use std::collections::HashMap;
use std::ffi::OsString;
use std::os::unix::ffi::OsStringExt;
use std::path::{Component, Path, PathBuf};

#[derive(Default)]
pub struct Protected {
    children: HashMap<PathBuf, Vec<OsString>>,
}

fn unescape(raw: &[u8]) -> PathBuf {
    let mut out = Vec::with_capacity(raw.len());
    let mut i = 0;
    while i < raw.len() {
        if raw[i] == b'\\' && i + 3 < raw.len() {
            match &raw[i + 1..i + 4] {
                b"040" => out.push(b' '),
                b"011" => out.push(b'\t'),
                b"012" => out.push(b'\n'),
                b"134" => out.push(b'\\'),
                _ => {
                    out.push(raw[i]);
                    i += 1;
                    continue;
                }
            }
            i += 4;
        } else {
            out.push(raw[i]);
            i += 1;
        }
    }
    PathBuf::from(OsString::from_vec(out))
}

impl Protected {
    pub fn current() -> std::io::Result<Self> {
        let table = std::fs::read("/proc/self/mountinfo")?;
        let mut guard = Self::from_table(&table);
        if let Some(home) = std::env::var_os("HOME") {
            guard.add(&Path::new(&home).join(".local/share/quietguard/.decoys"));
        }
        if let Some(data) = std::env::var_os("XDG_DATA_HOME") {
            guard.add(&Path::new(&data).join("quietguard/.decoys"));
        }
        Ok(guard)
    }

    fn from_table(table: &[u8]) -> Self {
        let mut guard = Self::default();
        for line in table.split(|&byte| byte == b'\n') {
            let mut fields = line.split(|&byte| byte == b' ');
            let Some(raw) = fields.nth(4) else { continue };
            if fields.any(|v| v == b"-") && fields.next() == Some(b"fuse.quietguard".as_slice()) {
                guard.add(&unescape(raw));
            }
        }
        guard
    }

    fn add(&mut self, path: &Path) {
        if let (Some(parent), Some(name)) = (path.parent(), path.file_name()) {
            self.children.entry(parent.to_owned()).or_default().push(name.to_owned());
        }
    }

    pub fn excluded(&self, path: &Path) -> &[OsString] {
        self.children.get(path).map(Vec::as_slice).unwrap_or_default()
    }

    // Resolve one link at a time so a shortcut to a protected tree cannot
    // cause even a canonicalize() call to touch that tree.
    pub fn resolve(&self, path: &Path) -> Option<PathBuf> {
        let mut resolved = PathBuf::new();
        let mut budget = 40;
        self.follow(&mut resolved, path, &mut budget)?;
        Some(resolved)
    }

    fn follow(&self, current: &mut PathBuf, path: &Path, budget: &mut usize) -> Option<()> {
        for part in path.components() {
            match part {
                Component::RootDir => *current = PathBuf::from("/"),
                Component::ParentDir => { current.pop(); }
                Component::Normal(name) => {
                    if self.excluded(current).iter().any(|v| v == name) {
                        return None;
                    }
                    current.push(name);
                    if let Ok(target) = std::fs::read_link(&*current) {
                        *budget = budget.checked_sub(1)?;
                        current.pop();
                        self.follow(current, &target, budget)?;
                    }
                }
                _ => {}
            }
        }
        Some(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn paths_are_literal_and_only_guard_mounts_are_protected() {
        let guard = Protected::from_table(
            br"44 2 0:44 / /sample/A\040B rw shared:1 - fuse.quietguard quietguard rw
               45 2 0:45 / /sample/External rw - ext4 /dev/sda1 rw");
        assert_eq!(guard.excluded(Path::new("/sample")), &[OsString::from("A B")]);
        assert!(guard.resolve(Path::new("/sample/A B/child")).is_none());
        assert!(guard.resolve(Path::new("/sample/A B1")).is_some());
    }
}
