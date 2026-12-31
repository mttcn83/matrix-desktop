//! Read-only Linux file worker. The caller can cancel at any
//! point by terminating this process. Each stdout line is a complete message.
mod mounts;
mod protected;
mod usage;
mod snapshot;
mod walk;

use std::env;
use std::io::{self, BufWriter, Write};
use std::os::unix::ffi::OsStrExt;
use std::path::Path;

use serde::Serialize;
use serde_json::json;
use walk::{Entry, Operation};

const BATCH_SIZE: usize = 128;
const MAX_RESULTS: usize = 5000;

// Field order is the disk-usage ranking, largest size first, then URI.
#[derive(Serialize, Eq, PartialEq, Ord, PartialOrd)]
struct Item {
    size: u64,
    uri: String,
    name: String,
    dir: bool,
    link: bool,
    mtime: i64,
}

impl Item {
    fn from_entry(entry: &Entry<'_>, size: u64) -> Self {
        Self {
            uri: file_uri(&entry.parent.join(entry.name)),
            name: entry.name.to_string_lossy().into_owned(),
            dir: entry.dir,
            link: entry.link,
            size,
            mtime: entry.stat.stx_mtime.tv_sec,
        }
    }
}

// Display names can be lossy on Linux, but operations on the corresponding
// URI must still address exactly the original byte sequence.
fn file_uri(path: &Path) -> String {
    const HEX: &[u8] = b"0123456789ABCDEF";
    let mut uri = String::with_capacity(7 + path.as_os_str().len());
    uri.push_str("file://");
    for &b in path.as_os_str().as_bytes() {
        if b.is_ascii_alphanumeric() || b"-._~/".contains(&b) {
            uri.push(b as char);
        } else {
            uri.push('%');
            uri.push(HEX[(b >> 4) as usize] as char);
            uri.push(HEX[(b & 15) as usize] as char);
        }
    }
    uri
}

fn send(writer: &mut impl Write, message: impl Serialize) -> io::Result<()> {
    serde_json::to_writer(&mut *writer, &message)?;
    writer.write_all(b"\n")?;
    writer.flush()
}

fn send_items(writer: &mut impl Write, items: &[Item]) -> io::Result<()> {
    #[derive(Serialize)]
    struct Batch<'a> {
        r#type: &'static str,
        items: &'a [Item],
    }
    for chunk in items.chunks(BATCH_SIZE) {
        send(writer, Batch { r#type: "batch", items: chunk })?;
    }
    Ok(())
}

fn browse(
    root: &Path,
    op: Operation<'_>,
    hidden: bool,
    writer: &mut impl Write,
) -> io::Result<()> {
    let mut items = Vec::new();
    let mut count = 0;
    let mut truncated = false;
    let search = matches!(op, Operation::Search(_));
    let mut flushed = std::time::Instant::now();
    let stats = walk::visit(root, op, hidden, |event| {
        let walk::Event::Entry(entry, _) = event else { return Ok(true) };
        if search && count == MAX_RESULTS {
            truncated = true;
            return Ok(false);
        }
        items.push(Item::from_entry(&entry, entry.stat.stx_size));
        count += 1;
        // Deliver the first hit immediately. Batch dense results to avoid
        // flooding the frontend with one callback per file.
        if search && (count == 1 || items.len() >= BATCH_SIZE || flushed.elapsed().as_millis() >= 80) {
            send_items(writer, &items)?;
            items.clear();
            flushed = std::time::Instant::now();
        }
        Ok(true)
    })?;
    if !search {
        items.sort_by_cached_key(|item| (!item.dir, item.name.to_lowercase()));
    }
    send_items(writer, &items)?;
    send(writer, json!({
        "type": "done", "count": count, "skipped": stats.skipped, "truncated": truncated,
        "mounts": stats.mounts,
    }))
}

fn run(writer: &mut impl Write) -> io::Result<()> {
    let mut args = env::args_os().skip(1);
    let invalid = || io::Error::new(io::ErrorKind::InvalidInput,
        "Expected list /path [--hidden], search /path query [--hidden] or analyze /path or usage-session /path");
    let command = args.next().ok_or_else(invalid)?;
    let path = args.next().ok_or_else(invalid)?;
    let root = Path::new(&path);
    if !root.is_absolute() {
        return Err(invalid());
    }
    let query;
    let op = match command.to_str() {
        Some("analyze") if args.len() == 0 => return usage::analyze(root, writer, false),
        Some("usage-session") if args.len() == 0 => return usage::analyze(root, writer, true),
        Some("list") => Operation::List,
        Some("search") => {
            query = args.next().filter(|q| !q.is_empty()).ok_or_else(invalid)?
                .to_string_lossy().to_lowercase();
            Operation::Search(&query)
        }
        _ => return Err(invalid()),
    };
    let hidden = match args.next() {
        None => false,
        Some(option) if option == "--hidden" && args.len() == 0 => true,
        _ => return Err(invalid()),
    };
    browse(root, op, hidden, writer)
}

fn main() -> std::process::ExitCode {
    let mut writer = BufWriter::new(io::stdout().lock());
    match run(&mut writer) {
        Ok(()) => std::process::ExitCode::SUCCESS,
        Err(e) => {
            if e.kind() != io::ErrorKind::BrokenPipe {
                let _ = send(&mut writer, json!({"type": "error", "message": e.to_string()}));
            }
            std::process::ExitCode::FAILURE
        }
    }
}
