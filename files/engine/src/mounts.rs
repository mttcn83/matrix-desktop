//! Scope each recursive request to its starting mount. Fedora's Btrfs layout
//! is one special case: the root drive includes a separate /home subvolume.
use rustix::fs::Statx;
use std::path::Path;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Mount {
    id: u64,
    device: (u32, u32),
}

impl Mount {
    pub fn of(stat: &Statx) -> Self {
        Self {
            id: stat.stx_mnt_id,
            device: (stat.stx_dev_major, stat.stx_dev_minor),
        }
    }

    pub fn home_for_root(self, root: &Path) -> Option<u64> {
        if root != Path::new("/") || self.id == 0 {
            return None;
        }
        let table = std::fs::read("/proc/self/mountinfo").ok()?;
        shared_home(&String::from_utf8_lossy(&table), self.id)
    }

    pub fn permits(self, child: Self, top: bool, name: &[u8], home: Option<u64>) -> bool {
        self == child || (top && name == b"home" && home == Some(child.id))
    }
}

// In mountinfo the device identifies the superblock. statx's device can
// instead be different for each subvolume. Verify the visible mount ID at
// traversal time, so overmounting /home cannot expand an ongoing scan.
fn shared_home(table: &str, root_id: u64) -> Option<u64> {
    let mut root_device = None;
    let mut home = None;
    for line in table.lines() {
        let Some((fields, tail)) = line.split_once(" - ") else { continue };
        if tail.split_ascii_whitespace().next() != Some("btrfs") {
            continue;
        }
        let mut parts = fields.split_ascii_whitespace();
        let Some(id) = parts.next().and_then(|s| s.parse::<u64>().ok()) else { continue };
        let Some(parent) = parts.next().and_then(|s| s.parse::<u64>().ok()) else { continue };
        let Some(device) = parts.next() else { continue };
        match parts.nth(1) {
            Some("/") if id == root_id => root_device = Some(device),
            Some("/home") if parent == root_id => home = Some((id, device)),
            _ => {}
        }
    }
    let (id, device) = home?;
    (device == root_device?).then_some(id)
}

#[cfg(test)]
mod tests {
    use super::*;

    const ROOT: &str = "44 1 0:36 /root / rw shared:1 - btrfs /dev/nvme0n1p3 rw,subvol=/root";
    const HOME: &str = "68 44 0:36 /home /home rw shared:163 - btrfs /dev/nvme0n1p3 rw,subvol=/home";

    #[test]
    fn only_the_literal_home_on_the_same_btrfs_superblock_qualifies() {
        let table = format!("{HOME}\n{ROOT}\n46 44 0:26 / /sys rw - sysfs sysfs rw\n");
        assert_eq!(shared_home(&table, 44), Some(68));
        assert_eq!(shared_home(&table, 45), None);
        for other in [
            HOME.replace("0:36", "0:91"),
            HOME.replace("btrfs", "ext4"),
            HOME.replace("/home rw", "/home/other rw"),
            HOME.replace("/home rw", "/mnt/home rw"),
            HOME.replace("68 44", "68 61"),
            String::from("bad line"),
        ] {
            assert_eq!(shared_home(&format!("{ROOT}\n{other}"), 44), None);
        }
        assert_eq!(shared_home(&table.replace("btrfs", "ext4"), 44), None);
        assert_eq!(shared_home(&table.replacen("/root / rw", "/root /other rw", 1), 44), None);
    }

    #[test]
    fn crossing_is_allowed_only_at_the_root_home_boundary() {
        let root = Mount { id: 44, device: (0, 38) };
        let home = Mount { id: 68, device: (0, 54) };
        let unrelated = Mount { id: 87, device: (0, 54) };
        assert!(root.permits(home, true, b"home", Some(68)));
        assert!(home.permits(home, false, b"files", Some(68)));
        assert!(!root.permits(home, false, b"home", Some(68)));
        assert!(!root.permits(home, true, b"sys", Some(68)));
        assert!(!root.permits(home, true, b"home", None));
        assert!(!root.permits(unrelated, true, b"home", Some(68)));
        assert!(!home.permits(unrelated, false, b"usb", Some(68)));
        assert!(!home.permits(root, false, b"bind", Some(68)));
        assert!(!root.permits(Mount { id: 44, device: home.device }, false, b"subvol", None));
    }
}
