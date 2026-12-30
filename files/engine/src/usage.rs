use std::cmp::Reverse;
use std::collections::{BinaryHeap, HashSet};
use std::io::{self, Write};
use std::path::Path;
use std::time::{Duration, Instant};

use rustix::fs::FileType;
use serde_json::json;

use super::{Item, send};
use crate::walk::{self, Event, Operation};
use crate::snapshot::{BUDGET, Snapshot};

pub(super) const CHILDREN: usize = 500;
pub(super) const LARGEST: usize = 200;

// The smallest member sits at the front. Allocate URI strings for candidates
// only when they qualify for this bounded ranking.
#[derive(Default)]
pub(super) struct Leaders<const N: usize>(BinaryHeap<Reverse<Item>>);

impl<const N: usize> Leaders<N> {
    pub(super) fn accepts(&self, size: u64) -> bool {
        self.0.len() < N || self.0.peek().is_some_and(|smallest| size > smallest.0.size)
    }

    // Preserve the existing URI tie-break at the direct-child cutoff.
    pub(super) fn accepts_child(&self, size: u64) -> bool {
        self.0.len() < N || self.0.peek().is_some_and(|smallest| size >= smallest.0.size)
    }

    pub(super) fn insert(&mut self, item: Item) {
        self.0.push(Reverse(item));
        if self.0.len() > N {
            self.0.pop();
        }
    }

    pub(super) fn sorted(self) -> Vec<Item> {
        self.0.into_sorted_vec().into_iter().map(|Reverse(item)| item).collect()
    }
}

pub fn analyze(root: &Path, writer: &mut impl Write, session: bool) -> io::Result<()> {
    scan(root, writer, session.then_some(BUDGET))
}

fn scan(root: &Path, writer: &mut impl Write, budget: Option<usize>) -> io::Result<()> {
    let mut snapshot = budget.map(Snapshot::new);
    let mut children = Leaders::<CHILDREN>::default();
    let mut largest = Leaders::<LARGEST>::default();
    let mut hardlinks = HashSet::new();
    let mut child_count = 0u64;
    let mut count = 0u64;
    let mut bytes = 0u64;
    let mut branch: Option<Item> = None;
    let mut last = Instant::now();

    let stats = walk::visit(root, Operation::Analyze, true, |event| {
        let (entry, stats) = match event {
            Event::Entry(entry, stats) => (entry, stats),
            Event::Leave(stats) => {
                if let Some(index) = &mut snapshot {
                    index.leave(stats, count);
                }
                return Ok(true);
            }
        };
        let stat = entry.stat;
        let duplicate = !entry.dir && stat.stx_nlink > 1
            && !hardlinks.insert(walk::identity(stat));
        let size = if duplicate { 0 } else { walk::allocated(stat) };
        if let Some(index) = &mut snapshot
            && !index.push(&entry, stats, count, size, duplicate)
        {
            // The bounded root ranking below is independent of the index.
            // A huge tree can still return a complete, uncached result.
            snapshot = None;
        }
        if entry.top {
            // DFS guarantees the previous immediate child's subtree is
            // complete. Keep the root ranking even if indexing hits its cap.
            if let Some(item) = branch.take() {
                children.insert(item);
            }
            child_count += 1;
            if entry.dir {
                branch = Some(Item::from_entry(&entry, 0));
            } else if children.accepts_child(size) {
                children.insert(Item::from_entry(&entry, size));
            }
        }

        if !duplicate {
            bytes = bytes.saturating_add(size);
            if let Some(item) = &mut branch {
                item.size = item.size.saturating_add(size);
            }
            if !entry.dir {
                count += 1;
                if FileType::from_raw_mode(stat.stx_mode.into()) == FileType::RegularFile
                    && largest.accepts(size)
                {
                    largest.insert(Item::from_entry(&entry, size));
                }
            }
        }
        if last.elapsed() >= Duration::from_millis(125) {
            send(writer, json!({"type": "progress", "count": count, "bytes": bytes}))?;
            last = Instant::now();
        }
        Ok(true)
    })?;
    if let Some(item) = branch {
        children.insert(item);
    }
    drop(hardlinks);
    let mut result = json!({
        "type": "usage", "bytes": bytes.saturating_add(stats.root_bytes), "count": count,
        "skipped": stats.skipped, "mounts": stats.mounts, "child_count": child_count,
        "children": children.sorted(), "largest": largest.sorted(),
    });
    if budget.is_some() {
        result["indexed"] = json!(snapshot.is_some());
    }
    send(writer, &result)?;
    if let Some(index) = snapshot {
        index.serve(root, &result, writer)?;
    }
    Ok(())
}


#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exhausted_snapshot_still_returns_the_whole_root() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("src");
        let run = |budget| {
            let mut out = Vec::new();
            scan(&root, &mut out, budget).unwrap();
            let line = out.trim_ascii_end().rsplit(|&b| b == b'\n').next().unwrap();
            serde_json::from_slice::<serde_json::Value>(line).unwrap()
        };
        let mut expected = run(None);
        assert!(expected["count"].as_u64().unwrap() > 0);
        expected["indexed"] = json!(false);
        assert_eq!(run(Some(0)), expected);
    }
}
