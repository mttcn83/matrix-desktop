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
    pub parent: &'a Path,
    pub name: &'a OsStr,
    pub stat: &'a Statx,
    pub link: bool,
    pub dir: bool,
    pub top: bool,
}

pub enum Event<'a> {
    Entry(Entry<'a>, &'a Stats),
    // Each analyzed subdirectory has exactly one matching exit, even
    // when concurrent replacement or a permissions error prevents entry.
    Leave(&'a Stats),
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
    mut consume: impl FnMut(Event<'_>) -> io::Result<bool>,
) -> io::Result<Stats> {
    let flags = OFlags::RDONLY | OFlags::DIRECTORY | OFlags::CLOEXEC;
    let guard = crate::protected::Protected::current()?;
    let resolved = guard.resolve(root).ok_or_else(||
        io::Error::new(io::ErrorKind::PermissionDenied, "Protected folder"))?;
    // Follow a user-selected directory shortcut at the root only.
    let dir = Dir::new(fs::open(root, flags, Mode::empty())?)?;
    let base = directory_stat(&dir)?;
    let recursive = !matches!(operation, Operation::List);
    let root_mount = Mount::of(&base);
    let home = if recursive { root_mount.home_for_root(root) } else { None };
    let mut stats = Stats { root_bytes: allocated(&base), ..Stats::default() };
    let mut path = root.to_owned();
    let mut seen = HashSet::from([identity(&base)]);
    let mut stack = vec![(dir, root_mount, guard.excluded(&resolved))];
    let analyzing = matches!(operation, Operation::Analyze);
    while !stack.is_empty() {
        let top = stack.len() == 1;
        let (dir, parent_mount, excluded) = stack.last_mut().unwrap();
        let item = match dir.read() {
            Some(Ok(item)) => item,
            end => {
                if let Some(Err(e)) = end {
                    if top {
                        return Err(e.into());
                    }
                    stats.skipped += 1;
                }
                if analyzing && !top {
                    consume(Event::Leave(&stats))?;
                }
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
        let component = OsStr::from_bytes(raw);
        if excluded.iter().any(|v| v == component) {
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
        if matched {
            if link && !analyzing && guard.resolve(&path.join(component)).is_none() {
                continue;
            }
            let link_dir = link && !analyzing && fs::statat(fd, name, AtFlags::empty())
                .is_ok_and(|s| FileType::from_raw_mode(s.st_mode) == FileType::Directory);
            let entry = Entry {
                parent: &path, name: component, stat: &stat, dir: directory || link_dir, link, top,
            };
            if !consume(Event::Entry(entry, &stats))? {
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
                // Only directories change the traversal path. Most files never
                // need a full pathname when calculating disk usage.
                path.push(component);
                let parent = if resolved == root { guard.excluded(&path) } else {
                    guard.excluded(&resolved.join(path.strip_prefix(root).unwrap()))
                };
                stack.push((child, mount, parent));
                continue;
            }
            stats.skipped += 1;
            if analyzing {
                consume(Event::Leave(&stats))?;
            }
        }
    }
    Ok(stats)
}
