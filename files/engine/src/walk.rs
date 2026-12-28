//! Iterative depth-first traversal. Keep one descriptor per level instead
//! of reopening absolute paths or retaining the whole tree in memory.
use std::collections::HashSet;
use std::ffi::OsStr;
use std::io;
use std::os::unix::ffi::OsStrExt;
use std::path::Path;

use rustix::fs::{self, AtFlags, Dir, FileType, Mode, OFlags, Statx, StatxFlags, StatxAttributes};
use crate::mounts::Mount;

const DETAILS: StatxFlags = StatxFlags::BASIC_STATS.union(StatxFlags::MNT_ID);

fn directory_stat(dir: &Dir) -> rustix::io::Result<Statx> {
    fs::statx(dir.fd()?, "", AtFlags::EMPTY_PATH, DETAILS)
}

pub fn identity(stat: &Statx) -> (u32, u32, u64) {
    (stat.stx_dev_major, stat.stx_dev_minor, stat.stx_ino)
}

#[derive(Clone, Copy)]
pub enum Operation<'a> {
    List,
    Search(&'a str),
    Analyze,
}

pub struct Entry<'a> {
    pub path: &'a Path,
    pub stat: &'a Statx,
    pub link: bool,
    pub dir: bool,
    pub top: bool,
}

#[derive(Default)]
pub struct Stats {
    pub skipped: u64,
    pub mounts: u64,
    pub root_bytes: u64,
}

pub fn allocated(stat: &Statx) -> u64 {
    stat.stx_blocks.saturating_mul(512)
}

fn matches_name(name: &[u8], needle: &str) -> bool {
    if name.is_ascii() {
        name.windows(needle.len()).any(|chunk| chunk.eq_ignore_ascii_case(needle.as_bytes()))
    } else {
        String::from_utf8_lossy(name).to_lowercase().contains(needle)
    }
}

pub fn visit(
    root: &Path,
    operation: Operation<'_>,
    hidden: bool,
    mut consume: impl FnMut(Entry<'_>) -> io::Result<bool>,
) -> io::Result<Stats> {
    let flags = OFlags::RDONLY | OFlags::DIRECTORY | OFlags::CLOEXEC;
    // Follow a user-selected directory shortcut at the root only.
    let dir = Dir::new(fs::open(root, flags, Mode::empty())?)?;
    let base = directory_stat(&dir)?;
    let recursive = !matches!(operation, Operation::List);
    let root_mount = Mount::of(&base);
    let home = if recursive { root_mount.home_for_root(root) } else { None };
    let mut stats = Stats { root_bytes: allocated(&base), ..Stats::default() };
    let mut path = root.to_owned();
    let mut seen = HashSet::from([identity(&base)]);
    let mut stack = vec![(dir, root_mount)];
    let analyzing = matches!(operation, Operation::Analyze);
    while !stack.is_empty() {
        let top = stack.len() == 1;
        let (dir, parent_mount) = stack.last_mut().unwrap();
        let item = match dir.read() {
            Some(Ok(item)) => item,
            Some(Err(e)) if top => return Err(e.into()),
            Some(Err(_)) => {
                stats.skipped += 1;
                stack.pop();
                path.pop();
                continue;
            }
            None => {
                stack.pop();
                path.pop();
                continue;
            }
        };
        let name = item.file_name();
        let raw = name.to_bytes();
        if raw == b"." || raw == b".." || (!hidden && (raw.starts_with(b".") || raw.ends_with(b"~"))) {
            continue;
        }
        let matched = match operation {
            Operation::Search(needle) => matches_name(raw, needle),
            _ => true,
        };
        // Most files cost no stat syscall at all during a filename search.
        if !matched && !matches!(item.file_type(), FileType::Directory | FileType::Unknown) {
            continue;
        }
        let fd = dir.fd()?;
        let lookup = AtFlags::SYMLINK_NOFOLLOW | AtFlags::NO_AUTOMOUNT;
        let Ok(stat) = fs::statx(fd, name, lookup, DETAILS) else {
            stats.skipped += 1;
            continue;
        };
        let mount = Mount::of(&stat);
        if recursive && (!parent_mount.permits(mount, top, raw, home)
            || stat.stx_attributes.contains(StatxAttributes::AUTOMOUNT))
        {
            stats.mounts += 1;
            continue;
        }
        let kind = FileType::from_raw_mode(stat.stx_mode.into());
        let directory = kind == FileType::Directory;
        let link = kind == FileType::Symlink;
        path.push(OsStr::from_bytes(raw));
        if matched {
            let link_dir = link && !analyzing && fs::statat(fd, name, AtFlags::empty())
                .is_ok_and(|s| FileType::from_raw_mode(s.st_mode) == FileType::Directory);
            if !consume(Entry { path: &path, stat: &stat, dir: directory || link_dir, link, top })? {
                break;
            }
        }
        if directory && recursive {
            // A concurrent rename to a symlink must not redirect a scan.
            // Also guard recursive bind mounts and replaced directories.
            let child = fs::openat(fd, name, flags | OFlags::NOFOLLOW, Mode::empty())
                .and_then(Dir::new);
            if let Ok(child) = child
                && let Ok(actual) = directory_stat(&child)
                && Mount::of(&actual) == mount
                && identity(&actual) == identity(&stat)
                && seen.insert(identity(&actual))
            {
                stack.push((child, mount));
                continue;
            }
            stats.skipped += 1;
        }
        path.pop();
    }
    Ok(stats)
}
