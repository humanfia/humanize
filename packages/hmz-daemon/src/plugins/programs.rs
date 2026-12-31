//! What is started for the command a package of format 1 names.

use std::path::{Path, PathBuf};

use super::for_flows;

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
/// Humanize's own worker is the interpreter Python runs on here instead, which may first be looked
/// for now, and is refused where there is none (REQ-DAEMON-018). No script of that name is started:
/// which Python one runs on is not told by where it is.
pub fn started(home: &Path, command: &[String]) -> Result<(PathBuf, Vec<String>), String> {
    let (named, args) = command.split_first().ok_or("The command is empty.")?;
    let own = home.join(named);
    if own.is_file() {
        return Ok((own, args.to_vec()));
    }
    if !is_our_worker(home, command) {
        return Ok((named.into(), args.to_vec()));
    }
    let works = WORKS.map(str::to_owned).into_iter();
    Ok((
        for_flows::find()?.program,
        works.chain(args.iter().cloned()).collect(),
    ))
}
