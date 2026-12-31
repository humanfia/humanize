//! The world a driver was recorded in, made again.

use std::collections::BTreeMap;
use std::os::unix::fs::{PermissionsExt, symlink};
use std::path::Path;

use serde_json::Value;

pub fn read(fixture: &Path) -> Value {
    serde_json::from_slice(&std::fs::read(fixture).unwrap()).unwrap()
}

fn placed(said: &str, root: &Path) -> String {
    said.replace("{root}", root.to_str().unwrap())
}

/// The variables a driver was recorded with.
pub fn environ(fixture: &Path, root: &Path) -> BTreeMap<String, String> {
    let recorded = read(fixture);
    let all = recorded["environ"].as_object().unwrap().iter();
    all.map(|(name, value)| (name.clone(), placed(value.as_str().unwrap(), root)))
        .collect()
}

/// Makes the files of one, in none of the directories that every fence writes.
pub fn made(fixture: &Path) -> tempfile::TempDir {
    let under = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../target");
    std::fs::create_dir_all(&under).unwrap();
    let under = under.canonicalize().unwrap();
    let root = tempfile::Builder::new()
        .prefix("composed-")
        .tempdir_in(under)
        .unwrap();
    // Sorted, each after the directory it is in.
    for (name, held) in read(fixture)["tree"].as_object().unwrap() {
        let at = root.path().join(name);
        if let Some(to) = held["link"].as_str() {
            symlink(placed(to, root.path()), at).unwrap();
        } else if held["directory"] == true {
            std::fs::create_dir(at).unwrap();
        } else {
            std::fs::write(&at, held["text"].as_str().unwrap()).unwrap();
            let mode = if held["runs"] == true { 0o755 } else { 0o644 };
            std::fs::set_permissions(at, PermissionsExt::from_mode(mode)).unwrap();
        }
    }
    root
}
