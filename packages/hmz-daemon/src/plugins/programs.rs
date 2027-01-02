//! What is started for the command a package of format 1 names.

use std::path::{Path, PathBuf};

use super::NAMED;
use super::for_flows::{self, Named};

/// The worker of `hmz-flowrt`, by the name of its script.
const WORKER: &str = "hmz-flowrt-worker";
/// What an interpreter that has `hmz-flowrt` is that worker by.
pub const WORKS: [&str; 2] = ["-Pm", "hmz.flows.worker"];

/// Whether a command of the package kept in `home` is Humanize's own worker, and no program of the
/// package's by that name.
pub fn is_our_worker(home: &Path, command: &[String]) -> bool {
    let named = command.first();
    named.is_some_and(|named| named == WORKER && !home.join(named).is_file())
}

/// The program and the arguments a command of the package kept in `home` is started by: a program
/// of the package's own, or else one on `PATH`.
///
/// Humanize's own worker is the interpreter the user names instead, which is asked now whether it has
/// the package, and is refused where it has not. No script of that name is started: which Python one
/// runs on is not told by where it is. A flow has more to be run by, which is not looked for here.
pub fn started(home: &Path, command: &[String]) -> Result<(PathBuf, Vec<String>), String> {
    let (named, args) = command.split_first().ok_or("The command is empty.")?;
    let own = home.join(named);
    if own.is_file() {
        return Ok((own, args.to_vec()));
    }
    if !is_our_worker(home, command) {
        return Ok((named.into(), args.to_vec()));
    }
    let Some(Named::Has(python)) = for_flows::asked_named()? else {
        return Err(format!("{NAMED} names no Python that has hmz-flowrt"));
    };
    let works = WORKS.map(str::to_owned).into_iter();
    Ok((python.program, works.chain(args.iter().cloned()).collect()))
}
