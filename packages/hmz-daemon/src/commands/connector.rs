//! Where the `hmz-connector` program of this machine is.

use std::env;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use serde_json::Value;

use crate::api::workspace::expanded;
use crate::envs::is_program;
use crate::lifecycle::apart;
use crate::places::Places;
use crate::reach;
use crate::store::settings;

const NAME: &str = "hmz-connector";
const VERSION: &str = env!("CARGO_PKG_VERSION");

/// The most a program that says its version writes.
const SAID: usize = 4096;

/// What gives this machine one.
pub const GIVES: &str = match VERSION.as_bytes() {
    b"0.0.0" => {
        "build it in the checkout: cargo build --locked -p hmz-connector; or name one in the \
         setting connector"
    }
    _ => {
        "put the one of this release, from https://github.com/Humanfia/humanize/releases, on PATH, \
         or name one in the setting connector"
    }
};

/// The program to start: the one the setting `connector` names, or else the first there is beside
/// this program, among the programs of this version, and, of this version, on `PATH`.
pub fn find(held: &Value, places: &Places) -> Option<PathBuf> {
    let set = expanded(settings::text(held, &["connector"]));
    let set = set.filter(|at| at.is_absolute() && at.is_file());
    // Where it was started by a link to it, macOS says the link.
    let own = env::current_exe().map(|one| one.canonicalize().unwrap_or(one));
    let beside = || Some(own.ok()?.with_file_name(NAME)).filter(|one| is_program(one));
    let fetched = || {
        let at = places.programs_dir().join(VERSION).join(NAME);
        is_program(&at).then_some(at)
    };
    let on_path = || {
        let path = env::var_os("PATH")?;
        let all = env::split_paths(&path).filter(|one| one.is_absolute());
        let mut all = all.map(|one| one.join(NAME));
        all.find(|one| is_program(one) && is_of_this_version(one))
    };
    set.or_else(beside).or_else(fetched).or_else(on_path)
}

/// Whether a program says it is the connector of this version.
fn is_of_this_version(at: &Path) -> bool {
    let mut command = Command::new(at);
    apart(&mut command);
    command
        .arg("--version")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .process_group(0);
    let Ok(mut child) = command.spawn() else {
        return false;
    };
    let said = reach::answered(&mut child, SAID);
    said.is_ok_and(|(status, said)| {
        status.success() && said.trim_ascii() == format!("{NAME} {VERSION}").as_bytes()
    })
}
