//! Where the program a package of format 1 names is.

use std::env;
use std::path::{Path, PathBuf};

use super::python;

/// The worker `hmz-flowrt` brings, which runs on the interpreter of the environment it is in.
const WORKER: &str = "hmz-flowrt-worker";

/// The program a package kept in `home` names: one of its own, one beside this program, or one on
/// `PATH`. The worker Humanize brings is, before those two, the one beside the interpreter Python
/// is run on (REQ-DAEMON-018), which may first be looked for here; where there is neither, it is
/// said which interpreters were tried.
pub fn program(home: &Path, named: &str) -> Result<PathBuf, String> {
    let within = |dir: &Path| Some(dir.join(named)).filter(|one| one.is_file());
    if let Some(own) = within(home) {
        return Ok(own);
    }
    let python = (named == WORKER).then(python::find).transpose();
    let interpreter = python.as_ref().ok().and_then(Option::as_ref);
    let own = env::current_exe().ok();
    let beside = [interpreter.map(|one| one.program.as_path()), own.as_deref()];
    let mut beside = beside.into_iter().flatten().filter_map(Path::parent);
    if let Some(found) = beside.find_map(within) {
        return Ok(found);
    }
    let path = env::var_os("PATH").unwrap_or_default();
    match python {
        Err(why) if !env::split_paths(&path).any(|one| within(&one).is_some()) => {
            Err(format!("There is no {named}. {why}"))
        }
        _ => Ok(named.into()),
    }
}
