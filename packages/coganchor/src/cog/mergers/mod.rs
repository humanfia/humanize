//! The mergers a virtual home names: each folds what a driver manages into the copy of a CLI's
//! configuration in the home just built. Ports of the `@merger` functions in the built-in
//! harness drivers of agy, codex, grok, mcode, pi and qwen, under
//! `hmz.harnessdrivers.builtin`.
//! [Unit 14]
//!
//! Python finds a merger by its module and its name, importing the module where nothing has
//! yet (`homes._merging`); here the same names are matched, so a `Virtual` said by `hmz`
//! names the same merger on either side. Each writes the bytes its Python one writes.

mod agy;
mod codex;
mod grok;
mod mcode;
mod pi;
pub(crate) mod pyjson;
mod qwen;

use std::io;
use std::path::Path;

use serde_json::Value;

/// Every merger's name, as `homes.merger` registers it: `<module>:<qualified name>`.
pub const NAMES: [&str; 7] = [
    "hmz.harnessdrivers.builtin.agy.agy_agent:_agents",
    "hmz.harnessdrivers.builtin.codex.agent:_ruled",
    "hmz.harnessdrivers.builtin.grok.agent:_entered",
    "hmz.harnessdrivers.builtin.mcode.mcode_agent:_plugged",
    "hmz.harnessdrivers.builtin.mcode.mcode_agent:_unlinked",
    "hmz.harnessdrivers.builtin.pi.agent:_declare",
    "hmz.harnessdrivers.builtin.qwen.qwen_agent:_merged",
];

/// Runs the merger `name` on the virtual home `home`, built moments ago and not yet started
/// in, with `said`: its argument, as `homes.merged` said it (JSON, read back); and what the
/// agent the home is for may read and write (`homes.build`'s judges), by which a merger reads
/// the user's files and makes anything among them.
///
/// Returns what Python's merger answers (`homes.Merging`): the names directly in the home it
/// made a directory of the home's own in place of a link whose files are still the user's, to
/// be written back as the home is dropped -- none, for most.
///
/// # Errors
///
/// `InvalidInput` for a name no merger has (Python's `ValueError("no merger ...")`), and
/// whatever the merger could not merge: `InvalidData` for a file of the user's it refuses to
/// write over (Python's `Unrecoverable` or `ValueError`), any other for the file system's.
pub fn merge(
    name: &str,
    home: &Path,
    said: &Value,
    readable: &dyn Fn(&str) -> bool,
    writable: &dyn Fn(&str) -> bool,
) -> io::Result<Vec<String>> {
    let none = |done: io::Result<()>| done.map(|()| Vec::new());
    match name {
        "hmz.harnessdrivers.builtin.agy.agy_agent:_agents" => none(agy::agents(home)),
        "hmz.harnessdrivers.builtin.codex.agent:_ruled" => none(codex::ruled(home, said)),
        "hmz.harnessdrivers.builtin.grok.agent:_entered" => none(grok::entered(home, said)),
        "hmz.harnessdrivers.builtin.mcode.mcode_agent:_plugged" => none(mcode::plugged(home, said)),
        "hmz.harnessdrivers.builtin.mcode.mcode_agent:_unlinked" => {
            mcode::unlinked(home, said, readable, writable)
        }
        "hmz.harnessdrivers.builtin.pi.agent:_declare" => none(pi::declare(home, said)),
        "hmz.harnessdrivers.builtin.qwen.qwen_agent:_merged" => none(qwen::merged(home, said)),
        _ => Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            format!("no merger {name:?}"),
        )),
    }
}

/// A merger's refusal of what it was given or found: Python's `ValueError`/`Unrecoverable`.
pub(crate) fn refused(said: impl Into<String>) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, said.into())
}

/// `said[field]`, as Python reads a merger's argument, refusing what is not there.
pub(crate) fn said_field<'a>(said: &'a Value, field: &str) -> io::Result<&'a Value> {
    said.get(field)
        .ok_or_else(|| refused(format!("a merge was not given {field:?}")))
}

/// Replaces the link `into` (to the user's own directory) with a directory of the home's own
/// holding a link to each of that directory's entries but `ours`: what `agy._agents` and
/// `codex._ruled` both do before writing their own files beside them.
///
/// Returns nothing; the directory is there after it, the user's own untouched.
pub(crate) fn owned(into: &Path, ours: &[String]) -> io::Result<()> {
    use std::fs;
    // `into.resolve() if into.is_symlink() else None`.
    let theirs = if fs::symlink_metadata(into).is_ok_and(|one| one.file_type().is_symlink()) {
        Some(crate::cog::homes::realpath(into))
    } else {
        None
    };
    if theirs.is_some() {
        fs::remove_file(into)?;
    }
    // `mkdir(exist_ok=True)`: a directory already there is kept; anything else is refused.
    if let Err(error) = fs::create_dir(into)
        && !(error.kind() == io::ErrorKind::AlreadyExists && into.is_dir())
    {
        return Err(error);
    }
    if let Some(theirs) = theirs.filter(|one| one.is_dir()) {
        for entry in fs::read_dir(&theirs)? {
            let entry = entry?;
            let name = entry.file_name();
            if ours.iter().any(|one| *one.as_str() == *name) {
                continue;
            }
            std::os::unix::fs::symlink(theirs.join(&name), into.join(&name))?;
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_name_no_merger_has_is_refused() {
        let home = tempfile::tempdir().expect("a directory");
        let anything = |_: &str| true;
        let error = merge(
            "hmz.nowhere:_merge",
            home.path(),
            &Value::Null,
            &anything,
            &anything,
        )
        .expect_err("refused");
        assert_eq!(error.kind(), io::ErrorKind::InvalidInput);
        assert!(error.to_string().contains("no merger"));
    }
}
