//! An in-memory view of one depth-first traversal. Every directory owns a
//! contiguous range; requests never stat a path or follow a link.
use std::ffi::OsStr;
use std::io::{self, BufRead, Read, Write};
use std::os::unix::ffi::OsStrExt;
use std::path::Path;

use rustix::fs::FileType;
use serde_json::{Value, json};

use super::{Item, file_uri, send};
use crate::usage::{CHILDREN, LARGEST, Leaders};
use crate::walk::{Entry, Stats};

// Bound the three persistent arenas together, including unused capacity.
// At this limit indices and name offsets always fit in u32.
pub(super) const BUDGET: usize = 320 * 1024 * 1024;
const MAX_QUERY: u64 = 64 * 1024;

enum Kind {
    Directory(u32),
    Regular,
    Link,
    Other, // Also includes additional paths of an already counted inode.
}

struct Node {
    bytes: u64,
    mtime: i64,
    parent: u32,
    name: u32,
    kind: Kind,
}

#[derive(Default)]
struct Span {
    end: u32,
    count: u64,
    skipped: u64,
    mounts: u64,
}

pub(super) struct Snapshot {
    nodes: Vec<Node>,
    names: Vec<u8>,
    spans: Vec<Span>,
    current: u32,
    remaining: usize,
}

// Grow larger vectors in chunks rather than doubling a multi-million row
// allocation. The session falls back to a streaming result on allocation error.
fn room<T>(v: &mut Vec<T>, additional: usize, remaining: &mut usize) -> bool {
    if v.len() + additional <= v.capacity() {
        return true;
    }
    let growth = v.capacity().clamp(256, 2 * 1024 * 1024 / size_of::<T>()).max(additional);
    let prev = v.capacity();
    if growth * size_of::<T>() > *remaining
        || v.try_reserve_exact(prev - v.len() + growth).is_err()
    {
        return false;
    }
    if let Some(left) = remaining.checked_sub((v.capacity() - prev) * size_of::<T>()) {
        *remaining = left;
        true
    } else {
        false
    }
}

impl Snapshot {
    pub fn new(budget: usize) -> Self {
        Self {
            nodes: vec![Node {bytes: 0, mtime: 0, parent: 0, name: 0, kind: Kind::Directory(0)}],
            spans: vec![Span::default()],
            names: Vec::new(),
            current: 0,
            remaining: budget.saturating_sub(size_of::<Node>() + size_of::<Span>()),
        }
    }

    pub fn push(
        &mut self,
        entry: &Entry<'_>,
        stats: &Stats,
        count: u64,
        bytes: u64,
        duplicate: bool,
    ) -> bool {
        let raw = entry.name.as_bytes();
        if !room(&mut self.nodes, 1, &mut self.remaining)
            || !room(&mut self.names, raw.len(), &mut self.remaining)
            || (entry.dir && !room(&mut self.spans, 1, &mut self.remaining))
        {
            return false;
        }
        let parent = self.current;
        let kind = if entry.dir {
            self.current = self.nodes.len() as u32;
            let span = self.spans.len() as u32;
            self.spans.push(Span {end: 0, count, skipped: stats.skipped, mounts: stats.mounts});
            Kind::Directory(span)
        } else {
            let dir = &mut self.nodes[parent as usize];
            dir.bytes = dir.bytes.saturating_add(bytes);
            if entry.link {
                Kind::Link
            } else if !duplicate
                && FileType::from_raw_mode(entry.stat.stx_mode.into()) == FileType::RegularFile
            {
                Kind::Regular
            } else {
                Kind::Other
            }
        };
        self.nodes.push(Node {
            bytes, mtime: entry.stat.stx_mtime.tv_sec, parent,
            name: self.names.len() as u32, kind,
        });
        self.names.extend_from_slice(raw);
        true
    }

    pub fn leave(&mut self, stats: &Stats, count: u64) {
        let node = &self.nodes[self.current as usize];
        let Kind::Directory(id) = node.kind else { unreachable!() };
        let span = &mut self.spans[id as usize];
        span.end = self.nodes.len() as u32;
        span.count = count - span.count;
        span.skipped = stats.skipped - span.skipped;
        span.mounts = stats.mounts - span.mounts;
        self.current = node.parent;
        let bytes = node.bytes;
        let parent = &mut self.nodes[self.current as usize];
        parent.bytes = parent.bytes.saturating_add(bytes);
    }

    fn name(&self, i: usize) -> &OsStr {
        let start = self.nodes[i].name as usize;
        let end = self.nodes.get(i + 1).map_or(self.names.len(), |n| n.name as usize);
        OsStr::from_bytes(&self.names[start..end])
    }

    fn find(&self, relative: &Path) -> Option<(usize, &Span)> {
        let mut id = 0;
        let mut span = &self.spans[0];
        for part in relative.iter() {
            let mut i = id + 1;
            loop {
                if i >= span.end as usize {
                    return None;
                }
                if let Kind::Directory(d) = self.nodes[i].kind {
                    let child = &self.spans[d as usize];
                    if self.name(i) == part {
                        id = i;
                        span = child;
                        break;
                    }
                    i = child.end as usize;
                } else {
                    i += 1;
                }
            }
        }
        Some((id, span))
    }

    fn item(&self, i: usize, base: usize, path: &Path) -> Item {
        let node = &self.nodes[i];
        let mut full = path.to_owned();
        let mut ancestors = Vec::new();
        let mut p = node.parent as usize;
        while p != base {
            ancestors.push(self.name(p));
            p = self.nodes[p].parent as usize;
        }
        for parent in ancestors.into_iter().rev() {
            full.push(parent);
        }
        let name = self.name(i);
        full.push(name);
        Item {
            size: node.bytes,
            uri: file_uri(&full),
            name: name.to_string_lossy().into_owned(),
            dir: matches!(node.kind, Kind::Directory(_)),
            link: matches!(node.kind, Kind::Link),
            mtime: node.mtime,
        }
    }

    fn report(&self, path: &Path, id: usize, span: &Span) -> Value {
        let mut children = Leaders::<CHILDREN>::default();
        let mut largest = Leaders::<LARGEST>::default();
        let mut child_count = 0;
        for i in id + 1..span.end as usize {
            let node = &self.nodes[i];
            if node.parent as usize == id {
                child_count += 1;
                if children.accepts_child(node.bytes) {
                    children.insert(self.item(i, id, path));
                }
            }
            if matches!(node.kind, Kind::Regular) && largest.accepts(node.bytes) {
                largest.insert(self.item(i, id, path));
            }
        }
        json!({
            "type": "usage", "indexed": true, "bytes": self.nodes[id].bytes, "count": span.count,
            "skipped": span.skipped, "mounts": span.mounts, "child_count": child_count,
            "children": children.sorted(), "largest": largest.sorted(),
        })
    }

    pub fn serve(mut self, root: &Path, result: &Value, writer: &mut impl Write) -> io::Result<()> {
        self.spans[0].end = self.nodes.len() as u32;
        let mut input = io::stdin().lock();
        let mut query = Vec::new();
        loop {
            query.clear();
            if input.by_ref().take(MAX_QUERY).read_until(b'\n', &mut query)? == 0 {
                return Ok(());
            }
            if query.pop() != Some(b'\n') {
                input.skip_until(b'\n')?;
                send(writer, json!({"type":"error", "message":"Expected a short newline-terminated URI"}))?;
                continue;
            }
            let Some(bytes) = decode(&query) else {
                send(writer, json!({"type":"error", "message":"Expected an absolute file URI"}))?;
                continue;
            };
            let path = Path::new(OsStr::from_bytes(&bytes));
            if path == root {
                send(writer, result)?;
            } else if let Some((id, span)) = path.strip_prefix(root).ok().and_then(|p| self.find(p))
            {
                send(writer, self.report(path, id, span))?;
            } else {
                send(writer, json!({"type":"miss"}))?;
            }
        }
    }
}

// Python's Path.as_uri encodes Linux filename bytes independently of UTF-8.
fn decode(uri: &[u8]) -> Option<Vec<u8>> {
    let raw = uri.strip_prefix(b"file://")?;
    let mut out = Vec::with_capacity(raw.len());
    let mut bytes = raw.iter().copied();
    while let Some(byte) = bytes.next() {
        match byte {
            b'%' => {
                let hi = (bytes.next()? as char).to_digit(16)?;
                let lo = (bytes.next()? as char).to_digit(16)?;
                let b = (hi * 16 + lo) as u8;
                if b == 0 || b == b'/' {
                    return None;
                }
                out.push(b);
            }
            b'a'..=b'z' | b'A'..=b'Z' | b'0'..=b'9' | b'/' | b'-' | b'_' | b'.' | b'~' => out.push(byte),
            _ => return None,
        }
    }
    if !out.starts_with(b"/") || out.split(|&b| b == b'/').any(|p| p == b".." || p == b".") {
        return None;
    }
    Some(out)
}
