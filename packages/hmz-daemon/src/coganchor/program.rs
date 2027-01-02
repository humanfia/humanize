//! Where the `coganchor` program of this machine is.

use std::env;
use std::path::{Path, PathBuf};

use serde_json::Value;

const NAME: &str = "coganchor";

/// What gives this machine one: this release's among its programs, or a checkout's own.
const GIVES: &str = match env!("CARGO_PKG_VERSION").as_bytes() {
    b"0.0.0" => "build it in the checkout: cargo build --locked -p coganchor",
    _ => "run `hmz update --programs`",
};

/// The directory a build for this machine is in, under a `bin/`: `linux-x86_64`, say.
pub fn platform() -> String {
    let system = match env::consts::OS {
        "macos" => "darwin",
        system => system,
    };
    format!("{system}-{}", env::consts::ARCH)
}

/// The program to run: the one the setting `coganchor` names, or else the first there is beside
/// this program, in the `bin/` beside it, and on `PATH`. A release has its programs in one
/// directory, this one and a `bin/` of every build; a checkout has both flat in its `target/`.
pub fn find(settings: &Value) -> Result<PathBuf, String> {
    let home = crate::places::home();
    // Where it was started by a link to it, macOS says the link. One replaced since is at no path.
    let own = env::current_exe().map(|one| one.canonicalize().unwrap_or(one));
    let nearest = named(settings, home.as_deref()).or_else(|| beside(own.ok()?.parent()?));
    let found = nearest.or_else(|| {
        let path = env::var_os("PATH")?;
        let mut all = env::split_paths(&path).filter(|one| one.is_absolute());
        all.find_map(|one| file(one.join(NAME)))
    });
    found.ok_or_else(|| {
        format!(
            "no coganchor is built for this machine ({}); {GIVES}, or name one in the setting \
             coganchor",
            platform()
        )
    })
}

fn file(path: PathBuf) -> Option<PathBuf> {
    path.is_file().then_some(path)
}

/// The one the settings name, where it is a file.
fn named(settings: &Value, home: Option<&Path>) -> Option<PathBuf> {
    let said = settings
        .get(NAME)?
        .as_str()
        .filter(|said| !said.is_empty())?;
    file(match said.strip_prefix("~/") {
        Some(under) => home?.join(under),
        None => said.into(),
    })
}

fn beside(own: &Path) -> Option<PathBuf> {
    file(own.join(NAME)).or_else(|| file(own.join("bin").join(platform()).join(NAME)))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::fs;

    #[test]
    fn a_setting_names_a_file_or_nothing() {
        let held = tempfile::tempdir().unwrap();
        fs::write(held.path().join("mine"), "").unwrap();
        let whole = held.path().join("mine");
        let said = |said: &str| named(&json!({ "coganchor": said }), Some(held.path()));
        assert_eq!(said("~/mine"), Some(whole.clone()));
        assert_eq!(said(whole.to_str().unwrap()), Some(whole));
        assert_eq!(said("~/other"), None);
        assert_eq!(said("~nobody/mine"), None);
        assert_eq!(said(""), None);
        assert_eq!(said("  "), None);
        assert_eq!(named(&json!({}), Some(held.path())), None);
    }

    #[test]
    fn a_build_beside_the_daemon_comes_before_one_in_its_bin() {
        let held = tempfile::tempdir().unwrap();
        assert_eq!(beside(held.path()), None);
        let shelf = held.path().join("bin").join(platform());
        fs::create_dir_all(&shelf).unwrap();
        fs::write(shelf.join(NAME), "").unwrap();
        assert_eq!(beside(held.path()), Some(shelf.join(NAME)));
        fs::write(held.path().join(NAME), "").unwrap();
        assert_eq!(beside(held.path()), Some(held.path().join(NAME)));
    }
}
