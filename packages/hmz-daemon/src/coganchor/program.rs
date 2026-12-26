//! Where the `coganchor` program of this machine is.

use std::env;
use std::path::{Path, PathBuf};

use serde_json::Value;

use crate::plugins;

const NAME: &str = "coganchor";

/// The directory a build for this machine is in, under a `bin/`: `linux-x86_64`, say.
pub fn platform() -> String {
    let system = match env::consts::OS {
        "macos" => "darwin",
        system => system,
    };
    format!("{system}-{}", env::consts::ARCH)
}

/// The program to run: the one the setting `coganchor` names, or else the first there is beside
/// this program, in the `bin/` beside it, in the Python package, and on `PATH`.
///
/// Asking the Python package may take as long as starting an interpreter.
pub fn find(settings: &Value) -> Result<PathBuf, String> {
    let home = env::var_os("HOME").map(PathBuf::from);
    let own = env::current_exe().ok();
    let nearest = named(settings, home.as_deref()).or_else(|| beside(own.as_deref()?.parent()?));
    let found = nearest.or_else(packaged).or_else(|| {
        let path = env::var_os("PATH")?;
        let mut all = env::split_paths(&path).filter(|one| one.is_absolute());
        all.find_map(|one| file(one.join(NAME)))
    });
    found.ok_or_else(|| {
        format!(
            "no coganchor is built for this machine ({}); build packages/hmz-coganchor or name \
             one in the setting coganchor",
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
    file(own.join(NAME)).or_else(|| shelved(&own.join("bin")))
}

fn shelved(bin: &Path) -> Option<PathBuf> {
    file(bin.join(platform()).join(NAME))
}

/// The build the Python package carries.
fn packaged() -> Option<PathBuf> {
    let python = plugins::python().ok()?;
    shelved(&python.harnessdrivers.parent()?.join(NAME).join("bin"))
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
        assert_eq!(said(""), None);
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
