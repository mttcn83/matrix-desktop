use serde_json::Value;
use std::ffi::OsStr;
use std::fs::{self, File};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{symlink, DirBuilderExt, MetadataExt, PermissionsExt};
use std::path::PathBuf;
use std::process::Command;
use std::sync::atomic::{AtomicUsize, Ordering};

struct Scratch(PathBuf);

impl Scratch {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let path = std::env::temp_dir().join(format!("matrix-{}-{}",
            std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
        fs::DirBuilder::new().mode(0o700).create(&path).unwrap();
        Self(path)
    }
    fn run(&self, command: &str, args: &[&str]) -> (Vec<Value>, Value) {
        let out = Command::new(env!("CARGO_BIN_EXE_matrix-engine"))
            .arg(command).arg(&self.0).args(args).output().unwrap();
        assert!(out.status.success(), "{out:?}");
        let mut items = vec![];
        let mut done = None;
        for line in String::from_utf8(out.stdout).unwrap().lines() {
            let message: Value = serde_json::from_str(line).unwrap();
            assert!(done.is_none(), "extra output after terminal message");
            match message["type"].as_str().unwrap() {
                "batch" => {
                    let batch = message["items"].as_array().unwrap();
                    assert!((1..=128).contains(&batch.len()));
                    items.extend(batch.iter().cloned());
                }
                "progress" => {
                    assert!(message["count"].is_number() && message["bytes"].is_number());
                    assert_eq!(command, "analyze");
                }
                "done" => {
                    assert_eq!(items.len(), message["count"].as_u64().unwrap() as usize);
                    done = Some(message);
                }
                "usage" => {
                    assert_eq!(command, "analyze");
                    done = Some(message);
                }
                x => panic!("unexpected event: {x}"),
            }
        }
        (items, done.unwrap())
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        fs::remove_dir_all(&self.0).unwrap();
    }
}

#[test]
fn listing_sorts_and_round_trips_linux_names() {
    let s = Scratch::new();
    fs::create_dir(s.0.join("docs folder")).unwrap();
    symlink("docs folder", s.0.join("Z shortcut")).unwrap();
    for name in [".secret", "copy~", "A.txt", "b \n#%é.txt"] {
        fs::write(s.0.join(name), "abc").unwrap();
    }
    File::create(s.0.join(OsStr::from_bytes(b"x\xff"))).unwrap();
    let (rows, done) = s.run("list", &[]);
    assert_eq!(done["skipped"], 0);
    let names = rows.iter().map(|i| i["name"].as_str().unwrap()).collect::<Vec<_>>();
    assert_eq!(names, ["docs folder", "Z shortcut", "A.txt", "b \n#%é.txt", "x�"]);
    assert_eq!(rows[1]["link"], true);
    assert_eq!(rows[1]["dir"], true);
    assert_eq!(rows[2]["size"], 3);
    assert!(rows[3]["mtime"].is_i64());
    assert!(rows[3]["uri"].as_str().unwrap().ends_with("/b%20%0A%23%25%C3%A9.txt"));
    assert!(rows[4]["uri"].as_str().unwrap().ends_with("/x%FF"));
    assert_eq!(s.run("list", &["--hidden"]).0.len(), 7);
}

#[test]
fn search_respects_visibility_and_does_not_loop_through_links() {
    let s = Scratch::new();
    for dir in ["photos", ".hide", "old~"] {
        fs::create_dir(s.0.join(dir)).unwrap();
        File::create(s.0.join(dir).join("CAFÉ.JPG")).unwrap();
    }
    symlink("..", s.0.join("photos/loop")).unwrap();
    symlink("photos", s.0.join("photos-link")).unwrap();
    symlink("missing", s.0.join("broken")).unwrap();
    let (items, done) = s.run("search", &["café"]);
    assert_eq!(done["truncated"], false);
    assert_eq!(done["skipped"], 0);
    assert_eq!(items.len(), 1);
    assert_eq!(items[0]["name"], "CAFÉ.JPG");
    assert_eq!(s.run("search", &[".jPg", "--hidden"]).0.len(), 3);
    assert_eq!(s.run("search", &["loop"]).0[0]["dir"], true);
    assert_eq!(s.run("search", &["broken"]).0[0]["dir"], false);
}

#[test]
fn allocated_sizes_match_du_and_distinct_files() {
    let s = Scratch::new();
    let dir = s.0.join(".nested");
    fs::create_dir(&dir).unwrap();
    fs::write(dir.join("original"), vec![1; 18_000]).unwrap();
    fs::hard_link(dir.join("original"), s.0.join("alias")).unwrap();
    symlink(".nested", s.0.join("link")).unwrap();
    let sparse = s.0.join("sparse");
    File::create(&sparse).unwrap().set_len(1 << 32).unwrap();
    let (_, usage) = s.run("analyze", &[]);
    let du = Command::new("du").arg("-sx").arg("--block-size=1").arg(&s.0).output().unwrap();
    assert!(du.status.success());
    let bytes: u64 = String::from_utf8(du.stdout).unwrap()
        .split_whitespace().next().unwrap().parse().unwrap();
    assert_eq!(usage["bytes"], bytes);
    assert_eq!(usage["count"], 3);
    assert_eq!(usage["child_count"], 4);
    assert_eq!(usage["skipped"], 0);
    let largest = usage["largest"].as_array().unwrap();
    assert_eq!(largest.len(), 2);
    let item = largest.iter().find(|v| v["name"] == "sparse").unwrap();
    assert_eq!(item["size"], sparse.metadata().unwrap().blocks() * 512);
    let children = usage["children"].as_array().unwrap();
    let sum: u64 = children.iter().map(|i| i["size"].as_u64().unwrap()).sum();
    assert_eq!(sum + s.0.metadata().unwrap().blocks() * 512, bytes);
    assert!(children.windows(2).all(|p| p[0]["size"].as_u64() >= p[1]["size"].as_u64()));
}

#[test]
fn limits_distinguish_full_from_truncated() {
    let s = Scratch::new();
    for i in 0..5000 {
        File::create(s.0.join(format!("hit-{i}"))).unwrap();
    }
    assert_eq!(s.run("search", &["hit"]).1["truncated"], false);
    fs::write(s.0.join("hit-large"), vec![7;65536]).unwrap();
    let (items, done) = s.run("search", &["hit"]);
    assert_eq!(items.len(), 5000);
    assert_eq!(done["truncated"], true);
    let (_, usage) = s.run("analyze", &[]);
    assert_eq!(usage["child_count"], 5001);
    assert_eq!(usage["children"].as_array().unwrap().len(), 500);
    assert_eq!(usage["largest"].as_array().unwrap().len(), 200);
    assert_eq!(usage["largest"][0]["name"], "hit-large");
}

#[test]
fn unreadable_children_are_reported_and_root_errors_are_fatal() {
    let s = Scratch::new();
    let locked = s.0.join("locked");
    fs::create_dir(&locked).unwrap();
    fs::set_permissions(&locked, fs::Permissions::from_mode(0)).unwrap();
    if fs::read_dir(&locked).is_err() {
        assert_eq!(s.run("analyze", &[]).1["skipped"], 1);
        assert_eq!(s.run("search", &["nothing"]).1["skipped"], 1);
    }
    fs::set_permissions(&locked, fs::Permissions::from_mode(0o700)).unwrap();
    for path in [s.0.join("missing"), PathBuf::from("relative")] {
        let out = Command::new(env!("CARGO_BIN_EXE_matrix-engine"))
            .arg("list").arg(path).output().unwrap();
        assert!(!out.status.success());
        let message: Value = serde_json::from_slice(&out.stdout).unwrap();
        assert_eq!(message["type"], "error");
        assert!(message["message"].is_string());
    }
}

#[test]
fn search_treats_hidden_in_the_query_slot_as_text() {
    let s = Scratch::new();
    for name in ["my--hidden.txt", ".--hidden.txt", "other"] {
        File::create(s.0.join(name)).unwrap();
    }
    let visible = s.run("search", &["--hidden"]).0;
    assert_eq!(visible.len(), 1);
    assert_eq!(visible[0]["name"], "my--hidden.txt");
    assert_eq!(s.run("search", &["--hidden", "--hidden"]).0.len(), 2);
}
