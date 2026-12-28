use std::cmp::Reverse;
use std::collections::{BinaryHeap, HashSet};
use std::io::{self, Write};
use std::path::Path;
use std::time::{Duration, Instant};

use rustix::fs::FileType;
use serde_json::json;

use super::{Item, send};
use crate::walk::{self, Entry, Operation};

const CHILDREN: usize = 500;
const LARGEST: usize = 200;

// The smallest member sits at the front. Allocate URI strings for candidates
// only when they qualify for this bounded ranking.
#[derive(Default)]
struct Leaders<const N: usize>(BinaryHeap<Reverse<Item>>);

impl<const N: usize> Leaders<N> {
    fn accepts(&self, size: u64) -> bool {
        self.0.len() < N || self.0.peek().is_some_and(|smallest| size > smallest.0.size)
    }

    fn insert(&mut self, item: Item) {
        self.0.push(Reverse(item));
        if self.0.len() > N {
            self.0.pop();
        }
    }

    fn sorted(self) -> Vec<Item> {
        self.0.into_sorted_vec().into_iter().map(|Reverse(item)| item).collect()
    }
}

pub fn analyze(root: &Path, writer: &mut impl Write) -> io::Result<()> {
    let mut children = Leaders::<CHILDREN>::default();
    let mut largest = Leaders::<LARGEST>::default();
    let mut hardlinks = HashSet::new();
    let mut child_count = 0u64;
    let mut count = 0u64;
    let mut bytes = 0u64;
    let mut branch: Option<Item> = None;
    let mut last = Instant::now();

    let stats = walk::visit(root, Operation::Analyze, true, |entry: Entry<'_>| {
        if entry.top {
            // DFS guarantees the previous immediate child's subtree is
            // complete. We never have to retain individual descendants.
            if let Some(item) = branch.take() {
                children.insert(item);
            }
            child_count += 1;
            branch = Some(Item::from_entry(&entry, 0));
        }

        let stat = entry.stat;
        let duplicate = !entry.dir && stat.stx_nlink > 1
            && !hardlinks.insert(walk::identity(stat));
        if !duplicate {
            let size = walk::allocated(stat);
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
    send(writer, json!({
        "type": "usage", "bytes": bytes.saturating_add(stats.root_bytes), "count": count,
        "skipped": stats.skipped, "mounts": stats.mounts, "child_count": child_count,
        "children": children.sorted(), "largest": largest.sorted(),
    }))
}
