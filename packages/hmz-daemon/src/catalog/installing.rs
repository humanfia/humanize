//! What an installed driver is set up by, the record its copy holds, and how a copy is taken away.

use std::fs;
use std::io::{self, BufRead, Read};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

use serde::Serialize;

use super::manifest::reason;
use super::placing::{Holding, unmoved};
use super::program::{run_whole, told};
use super::source::name_of;
use crate::epic::whole;
use crate::flow::provisioning;
use crate::lifecycle::apart;
use crate::plugins::{self, PluginManifest};
use crate::walking::walk;

pub use crate::plugins::finding::RECORD;

/// How long the command a package is set up by is given.
const SETTING_UP: Duration = Duration::from_secs(900);
/// All that command is told of this process's environment: where things are, who it is run by and
/// the language it speaks. No secret is among it, and nothing of Humanize's own.
const TOLD: [&str; 13] = [
    "PATH",
    "HOME",
    "TMPDIR",
    "USER",
    "LOGNAME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "XDG_CACHE_HOME",
    "XDG_RUNTIME_DIR",
];
/// How much of a file is looked through for where it was made: scripts and settings are small.
const SMALL: u64 = 256 << 10;
/// How old what a killed install left is before the next one of its name sweeps it away: longer
/// than an install takes.
pub const STALE: Duration = Duration::from_secs(3600);

/// Writes the record of what is about to be installed into its copy.
pub fn written(held: &Path, record: &impl Serialize) -> Result<(), String> {
    let text = serde_json::to_vec_pretty(record).expect("text and lists of it");
    let at = held.join(RECORD);
    fs::write(&at, text).map_err(|why| whole(&why, &at))
}

/// Runs, in the copy of a format 1 package about to be installed, the one command it is set up by.
/// The copy is moved to its place after, so that one that is run by where it was is refused. The
/// worker Humanize brings is the one a flow would have, on a Python kept under `cache`.
pub fn setup(held: &Path, manifest: &PluginManifest, cache: &Path) -> Result<(), String> {
    let said = manifest.exec.as_ref().and_then(|exec| exec.setup.as_ref());
    let Some((said, program)) = said.and_then(|all| Some((all, all.first()?))) else {
        return Ok(());
    };
    let id = &manifest.id;
    let failed = |why: String| format!("{id} could not be set up by {program}: {why}");
    let (started, args) = if plugins::is_our_worker(held, said) {
        let python = provisioning::here(cache, &[]).map_err(failed)?;
        let works = plugins::WORKS.map(str::to_owned).into_iter();
        (python.program, works.chain(said[1..].to_vec()).collect())
    } else {
        plugins::started(held, said).map_err(failed)?
    };
    let mut command = Command::new(started);
    apart(&mut command);
    told(&mut command, &TOLD).args(args).current_dir(held);
    let ran = run_whole(&mut command, SETTING_UP).map_err(|why| failed(reason(&why)))?;
    let told: Vec<&str> = ran.err.trim().lines().rev().take(3).collect();
    match ran.well {
        Some(true) => match unmovable(held) {
            None => Ok(()),
            Some(at) => Err(failed(format!(
                "the directory it ran in is named in {}; what [exec].setup leaves must be able to \
                 be moved",
                at.display()
            ))),
        },
        Some(false) if told.is_empty() => Err(failed("it failed".to_owned())),
        Some(false) => {
            let told: Vec<&str> = told.into_iter().rev().collect();
            Err(failed(told.join(" ")))
        }
        None => Err(failed(format!("it took over {} s", SETTING_UP.as_secs()))),
    }
}

/// The first file or link in a copy, by its path there, that will be looked up from its place by
/// the directory it was made in. That is told by the name of the directory made for the copy, which
/// nothing else is called. What else names it, as what a build keeps of itself does, is let be.
fn unmovable(held: &Path) -> Option<PathBuf> {
    let made = name_of(held.parent()?);
    let says = |text: &[u8]| text.windows(made.len()).any(|some| some == made.as_bytes());
    let mut files = walk(held).sort_by_file_name().into_iter().flatten();
    let one = files.find(|one| {
        if one.path_is_symlink() {
            let to = one.path().read_link().unwrap_or_default();
            says(to.as_os_str().as_encoded_bytes())
        } else {
            one.file_type().is_file() && says(&looked_up(one.path()).unwrap_or_default())
        }
    })?;
    Some(one.path().strip_prefix(held).ok()?.to_owned())
}

/// What a file says of where other files are to whoever starts a program there: the settings of a
/// Python, and the line a script is run by.
fn looked_up(at: &Path) -> io::Result<Vec<u8>> {
    let mut from = fs::File::open(at)?.take(SMALL);
    let mut text = Vec::new();
    if at.extension().is_some_and(|one| one == "pth") || name_of(at) == "pyvenv.cfg" {
        from.read_to_end(&mut text)?;
        return Ok(text);
    }
    from.by_ref().take(2).read_to_end(&mut text)?;
    if text != b"#!" {
        return Ok(Vec::new());
    }
    let mut from = io::BufReader::new(from);
    from.read_until(b'\n', &mut text)?;
    // One whose line would be too long has a shell run what its next one names.
    let mut next = Vec::new();
    from.read_until(b'\n', &mut next)?;
    if next.starts_with(b"'''exec' ") {
        text.extend(next);
    }
    Ok(text)
}

/// Moves a directory out of its place in one rename, and only then takes it away.
pub fn away(place: &Path) -> Result<(), String> {
    let holding = Holding::beside(place, STALE)?;
    let gone = holding.0.join("gone");
    fs::rename(place, &gone).map_err(|why| unmoved(&why, place, &gone))
}
