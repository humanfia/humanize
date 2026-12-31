//! The Python interpreter drivers run on, and flows are asked on what they declare
//! (REQ-DAEMON-018).

use std::env;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

use serde_json::Value;

use super::process::{Unstarted, is_none_to_run};
use crate::session::lock;

/// The variable by which the user names one, alone. Whatever runs under this process has it as the
/// user set it, or not at all.
pub const NAMED: &str = "HMZ_PYTHON";
/// The variable by which the client that starts a daemon, or a daemon that starts a runner, says
/// which it found where the user names none.
pub const FILLED_IN: &str = "HMZ_PYTHON_FOUND";
/// How long one is given to say whether it has both packages.
const ANSWERING: Duration = Duration::from_secs(20);
/// How long it is kept that none was found. A call asks several times over, and each search may take
/// [`ANSWERING`] for every interpreter: this is longer than a call takes between two of them, and
/// short enough for whoever installs the packages into one, which leaves its file as it was.
const AGAIN: Duration = Duration::from_secs(10);

/// Prints where Humanize's own drivers are, where both packages are installed and where packages are
/// looked for, and which Python it is. Of the last it says all or nothing: those directories of its
/// own that it would look in were they there are among them, and one that is no text is told nobody.
const ASKS: &str = r#"
import importlib.util as u, json, platform, site, sys
def at(name):
    try:
        one = u.find_spec(name)
    except ImportError:
        return None
    return next(iter(one.submodule_search_locations or []), None) if one else None
said = {one: at(one) for one in ("hmz.flows", "hmz.drivers", "hmz.harnessdrivers", "hmz.envdrivers")}
try:
    own = site.getsitepackages() + [site.getusersitepackages()] * bool(site.ENABLE_USER_SITE)
    said["path"] = [one.encode().decode() for one in sys.path + own]
except (AttributeError, UnicodeError):
    pass
said["version"] = platform.python_version()
said["implementation"] = sys.implementation.name
said["platform"] = f"{sys.platform}-{platform.machine()}"
json.dump(said, sys.stdout)
"#;

/// An interpreter that has both `hmz-flowrt` and `hmz-drivers`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Python {
    pub program: PathBuf,
    /// The directory of the package `hmz.flows`, and those it looks for packages in, whether or not
    /// they are there: none where it did not say.
    pub flows: PathBuf,
    pub path: Vec<PathBuf>,
    /// The directories of the packages `hmz.harnessdrivers` and `hmz.envdrivers`.
    pub harnessdrivers: PathBuf,
    pub envdrivers: PathBuf,
    /// Its `platform.python_version()`, `sys.implementation.name`, and `sys.platform` and
    /// `platform.machine()` with a `-` between.
    pub version: String,
    pub implementation: String,
    pub platform: String,
}

/// What came of looking for one.
enum Looked {
    Not,
    /// The one found, which stays the one for as long as this process runs.
    Found(Python),
    /// Why there is none, for [`AGAIN`] after `at`, when they had all been tried, and only while
    /// every candidate stands as it did before.
    None {
        of: Vec<Candidate>,
        why: String,
        at: Instant,
    },
}

/// Where one may be, and how what is there stands: the file a link leads to, and the link itself,
/// which is made anew with a virtual environment where the file stays. None where there is none.
type Candidate = (PathBuf, [Option<(u64, u64, i64, i64)>; 2]);

fn standing(at: PathBuf) -> Candidate {
    let stands = [at.metadata(), at.symlink_metadata()].map(|said| {
        let said = said.ok()?;
        Some((said.ino(), said.size(), said.ctime(), said.ctime_nsec()))
    });
    (at, stands)
}

static LOOKED: Mutex<Looked> = Mutex::new(Looked::Not);

/// What this process was told by [`FILLED_IN`].
static TOLD: OnceLock<Option<PathBuf>> = OnceLock::new();

/// Takes [`FILLED_IN`] out of the environment, for this process alone to know: what it starts is
/// not told of it.
///
/// # Safety
/// No other thread may run.
pub unsafe fn takes_filled_in() {
    let said = env::var_os(FILLED_IN).filter(|one| !one.is_empty());
    let _ = TOLD.set(said.map(PathBuf::from));
    // SAFETY: the caller's to hold.
    unsafe { env::remove_var(FILLED_IN) };
}

/// What a runner is told by [`FILLED_IN`]: the interpreter found or, where it did not answer, the one
/// this process was told of, which that one then tries alone as this did.
pub fn fills_in() -> Option<PathBuf> {
    let found = find().ok().map(|one| one.program);
    found.or_else(told)
}

fn told() -> Option<PathBuf> {
    TOLD.get().cloned().flatten()
}

/// The interpreter to run Python on, or why there is none, naming those tried.
pub fn find() -> Result<Python, String> {
    // Held while one is looked for: whoever asks meanwhile is answered with what comes of it.
    let mut looked = lock(&LOOKED);
    if let Looked::Found(python) = &*looked {
        return Ok(python.clone());
    }
    // Before they are asked: one that is changed meanwhile is asked again.
    let now: Vec<_> = candidates().into_iter().map(standing).collect();
    if let Looked::None { of, why, at } = &*looked
        && *of == now
        && at.elapsed() < AGAIN
    {
        return Err(why.clone());
    }
    let mut tried = Vec::new();
    let mut passes = false;
    for (program, _) in &now {
        match asked(program) {
            Ok(python) => {
                *looked = Looked::Found(python.clone());
                return Ok(python);
            }
            Err(why) => {
                passes |= why.passes;
                tried.push(format!("{} ({})", program.display(), why.why));
            }
        }
    }
    let why = if tried.is_empty() {
        "There is no Python with hmz-flowrt and hmz-drivers: no python3 is beside hmz-daemon, \
         and no hmz is on PATH."
            .to_owned()
    } else {
        let tried = tried.join(", ");
        format!("There is no Python with hmz-flowrt and hmz-drivers; tried {tried}.")
    };
    // One the machine was short of something to start was not asked, and is again.
    *looked = if passes {
        Looked::Not
    } else {
        Looked::None {
            of: now,
            why: why.clone(),
            at: Instant::now(),
        }
    };
    Err(why)
}

/// The one the user names, whatever is there.
pub fn named() -> Option<PathBuf> {
    let named = env::var_os(NAMED).filter(|one| !one.is_empty());
    named.map(PathBuf::from)
}

fn candidates() -> Vec<PathBuf> {
    if let Some(one) = named().or_else(told) {
        return vec![one];
    }
    let mut all = Vec::new();
    let own = env::current_exe().ok();
    all.extend(own.as_deref().and_then(beside));
    let path = env::var_os("PATH").unwrap_or_default();
    let mut on_path = env::split_paths(&path).filter(|one| one.is_absolute());
    let hmz = on_path.find_map(|one| {
        let hmz = one.join("hmz");
        nix::unistd::access(&hmz, nix::unistd::AccessFlags::X_OK).ok()?;
        hmz.is_file().then(|| hmz.canonicalize().ok()).flatten()
    });
    all.extend(hmz.as_deref().and_then(beside));
    all.dedup();
    all
}

fn beside(program: &Path) -> Option<PathBuf> {
    // Not followed itself: in a virtual environment it is a link, which says which one it is.
    let python = program.parent()?.join("python3");
    python.is_file().then_some(python)
}

/// What an interpreter answered [`ASKS`].
pub(super) struct Said(Value);

impl Said {
    fn text(&self, name: &str) -> Option<String> {
        self.0[name].as_str().map(str::to_owned)
    }

    /// Where a package of its own is, by the name of what is to be installed for it.
    fn at(&self, name: &str, package: &str) -> Result<PathBuf, String> {
        let at = self.text(name).map(PathBuf::from);
        at.ok_or_else(|| format!("it has no {package}"))
    }

    pub(super) fn flows(&self) -> Result<PathBuf, String> {
        self.at("hmz.flows", "hmz-flowrt")
    }

    pub(super) fn path(&self) -> Vec<PathBuf> {
        let path = self.0["path"].as_array().into_iter().flatten();
        path.filter_map(Value::as_str).map(PathBuf::from).collect()
    }

    fn which(&self, name: &str) -> Result<String, String> {
        self.text(name)
            .ok_or_else(|| format!("it did not say its {name}"))
    }

    pub(super) fn version(&self) -> Result<String, String> {
        self.which("version")
    }
}

/// Starts an interpreter to ask what it has, and which it is.
pub(super) fn says(program: &Path) -> Result<Said, Unstarted> {
    if !program.is_absolute() {
        return Err("not an absolute path".to_owned().into());
    }
    let mut child = Command::new(program)
        .args(["-BPc", ASKS])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|why| Unstarted {
            passes: !is_none_to_run(&why),
            why: why.to_string(),
        })?;
    let until = Instant::now() + ANSWERING;
    while matches!(child.try_wait(), Ok(None)) {
        if Instant::now() > until {
            let _ = child.kill();
            let _ = child.wait();
            return Err("it did not answer".to_owned().into());
        }
        std::thread::sleep(Duration::from_millis(5));
    }
    let said = child.wait_with_output().map_err(|why| why.to_string())?;
    let answer = serde_json::from_slice(&said.stdout)
        .map_err(|_| format!("it ended with {} and said nothing", said.status))?;
    Ok(Said(answer))
}

fn asked(program: &Path) -> Result<Python, Unstarted> {
    let said = says(program)?;
    let flows = said.flows()?;
    said.at("hmz.drivers", "hmz-drivers")?;
    Ok(Python {
        program: program.to_owned(),
        flows,
        path: said.path(),
        harnessdrivers: said.at("hmz.harnessdrivers", "hmz-drivers")?,
        envdrivers: said.at("hmz.envdrivers", "hmz-drivers")?,
        version: said.version()?,
        implementation: said.which("implementation")?,
        platform: said.which("platform")?,
    })
}
