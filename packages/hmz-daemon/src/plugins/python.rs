//! The Python every driver of format 0 is hosted on (REQ-DAEMON-018): an environment of its own,
//! which holds what the lock file beside the hosts names, on a Python that the user or `uv` names, or
//! that is on `PATH`.

use std::collections::{HashMap, HashSet};
use std::env;
use std::ffi::OsStr;
use std::fs;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use tokio::sync::watch;
use tokio_util::sync::CancellationToken;

use super::own::{self, AGAIN, Joined, KIT};
use crate::catalog::manifest::reason;
use crate::catalog::placing::{Holding, put};
use crate::catalog::program::{GIVEN_UP, run, run_whole};
use crate::epic::whole;
use crate::lifecycle::{apart, logs};
use crate::places::Places;
use crate::session::lock;

/// The variable by which the user names one, alone. Whatever runs under this process has it as the
/// user set it, or not at all.
pub const NAMED: &str = "HMZ_PYTHON";
/// The file beside the hosts that names every package they need, and the SHA-256 of its archives.
const LOCK: &str = "requirements.lock";
/// The least a base may be, and what `uv` is asked for: first the one the packages were locked on.
const LEAST: (u32, u32) = (3, 13);
const ASKED_OF_UV: [&str; 2] = ["3.13", ">=3.13"];
/// How long one is given to say what it is.
const ANSWERING: Duration = Duration::from_secs(20);
/// How long making an environment may take.
const MAKING: Duration = Duration::from_secs(900);
/// What a finished environment holds beside its packages: the SHA-256 of the lock file it is of.
const MADE: &str = ".hmz-lock";
/// The most of why one could not be made that is told.
const TOLD: usize = 2000;

/// Says which Python it is, where packages are looked for on it, and whether it has all that the
/// lock file it is told names.
const ASKS: &str = r#"
import importlib.metadata as has, json, os, platform, re, sys
def holds(marker):
    from packaging.markers import Marker
    return Marker(marker).evaluate()
def met(lock):
    for line in open(lock, encoding="utf-8"):
        one = re.match(r"([\w.-]+)==([^\s;\\]+)\s*(?:;([^\\]*))?", line)
        if one and (not one[3] or holds(one[3].strip())) and has.version(one[1]) != one[2]:
            return False
    return True
said = {
    "version": platform.python_version(),
    "implementation": sys.implementation.name,
    "platform": f"{sys.platform}-{platform.machine()}",
    "home": os.path.dirname(getattr(sys, "_base_executable", None) or sys.executable),
    "path": [one for one in sys.path if os.path.isabs(one)],
}
try:
    said["met"] = met(sys.argv[1])
except Exception:
    said["met"] = False
json.dump(said, sys.stdout)
"#;

/// The Python of an environment for driver hosts.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Python {
    pub program: PathBuf,
    /// The directories it looks for packages in.
    pub path: Vec<PathBuf>,
    /// Its `platform.python_version()`, `sys.implementation.name`, and `sys.platform` and
    /// `platform.machine()` with a `-` between.
    pub version: String,
    pub implementation: String,
    pub platform: String,
}

/// Why there is none.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Lacking {
    pub why: String,
    /// Whether there may be one the next time as this machine is: what is brought was not.
    pub passes: bool,
}

impl From<String> for Lacking {
    fn from(why: String) -> Self {
        Self { why, passes: true }
    }
}

impl From<Lacking> for String {
    fn from(lacks: Lacking) -> Self {
        lacks.why
    }
}

/// What one said of itself.
struct Said(Value);

impl Said {
    fn text(&self, name: &str) -> Result<String, String> {
        let said = self.0[name].as_str().map(str::to_owned);
        said.ok_or_else(|| format!("it did not say its {name}"))
    }

    /// Its version as `3.13`, refused where that is too old.
    fn release(&self) -> Result<String, String> {
        let version = self.text("version")?;
        let mut parts = version.split('.').map(str::parse::<u32>);
        let (Some(Ok(major)), Some(Ok(minor))) = (parts.next(), parts.next()) else {
            return Err(format!("it says that it is Python {version}"));
        };
        match (major, minor) >= LEAST {
            true => Ok(format!("{major}.{minor}")),
            false => Err(format!("it is Python {version}, and not 3.13 or later")),
        }
    }

    fn path(&self) -> Vec<PathBuf> {
        let path = self.0["path"].as_array().into_iter().flatten();
        path.filter_map(Value::as_str).map(PathBuf::from).collect()
    }

    fn python(&self, program: PathBuf) -> Result<Python, String> {
        Ok(Python {
            program,
            path: self.path(),
            version: self.text("version")?,
            implementation: self.text("implementation")?,
            platform: self.text("platform")?,
        })
    }
}

/// The one the user names, whatever is there.
pub fn named() -> Option<PathBuf> {
    let named = env::var_os(NAMED).filter(|one| !one.is_empty());
    named.map(PathBuf::from)
}

/// What an environment is made on.
#[derive(Debug, Clone, PartialEq, Eq)]
enum Base {
    Named(PathBuf),
    /// One that this `uv` answers.
    Uv(PathBuf),
    OnPath(PathBuf),
    None,
}

impl Base {
    fn here() -> Self {
        named()
            .map(Self::Named)
            .or_else(|| on_path("uv").map(Self::Uv))
            .or_else(|| on_path("python3").map(Self::OnPath))
            .unwrap_or(Self::None)
    }

    fn program(&self) -> Option<&Path> {
        match self {
            Self::Named(at) | Self::Uv(at) | Self::OnPath(at) => Some(at),
            Self::None => None,
        }
    }
}

/// The first program of a name on `PATH`.
fn on_path(name: &str) -> Option<PathBuf> {
    use nix::unistd::{AccessFlags, access};
    let path = env::var_os("PATH").unwrap_or_default();
    let mut all = env::split_paths(&path).filter(|one| one.is_absolute());
    all.find_map(|one| {
        let at = one.join(name);
        (at.is_file() && access(&at, AccessFlags::X_OK).is_ok()).then_some(at)
    })
}

/// A program that is, or runs, a Python for this process itself. The user's own variables have it take
/// modules from elsewhere before those installed for it, and an empty entry among them has it take
/// them from the directory it is started in.
pub fn bare(program: &Path) -> Command {
    let mut command = Command::new(program);
    command.env_remove("PYTHONPATH").env_remove("PYTHONHOME");
    command
}

/// How a program stands: the file a link leads to, and the link itself, which is made anew with a
/// virtual environment where the file stays. None where there is none.
type Stands = [Option<(u64, u64, i64, i64)>; 2];

fn stands(at: &Path) -> Stands {
    [at.metadata(), at.symlink_metadata()].map(|said| {
        let said = said.ok()?;
        Some((said.ino(), said.size(), said.ctime(), said.ctime_nsec()))
    })
}

static MAKES: Joined<(Base, Stands), Lacking> = Joined::new(AGAIN);
/// Those found, by where their hosts are found on each, and how the program of each stood.
static FOUND: Mutex<Option<HashMap<PathBuf, (Python, Stands)>>> = Mutex::new(None);

/// The directory every environment is kept in.
fn kept(places: &Places) -> PathBuf {
    places.data.join("python")
}

pub(super) fn sum(of: &[u8]) -> String {
    hex::encode(Sha256::digest(of))
}

/// The Python driver hosts run on, once Humanize's own drivers are there: its environment is made
/// where there is none. Or why there is none, naming those tried.
pub fn find(places: &Places) -> Result<Python, Lacking> {
    let base = Base::here();
    let making = Making::of(places, &own::brought(places)?, &base)?;
    let stands = base.program().map(stands).unwrap_or_default();
    let (view, there) = (making.view.clone(), making.clone());
    MAKES.on(
        &view,
        &(base.clone(), stands),
        || there.known(),
        move || {
            let python = making.done(&base)?;
            making.keeps(python);
            Ok(())
        },
    )
}

/// The looks that go on, by the data directory each is for.
static LOOKS: Mutex<Option<HashMap<PathBuf, Looked>>> = Mutex::new(None);
type Looked = watch::Receiver<Option<Result<Python, Lacking>>>;

/// As [`find`], for one that serves: all who ask while it is looked for wait for one look, on one
/// thread. Whoever gives up meanwhile ends it for nobody.
pub async fn hosted(places: &Places) -> Result<Python, Lacking> {
    /// Has the next who asks look anew, however this one ended.
    struct Over(PathBuf);
    impl Drop for Over {
        fn drop(&mut self) {
            lock(&LOOKS).get_or_insert_default().remove(&self.0);
        }
    }
    let mut looked = {
        let mut looks = lock(&LOOKS);
        let looks = looks.get_or_insert_default();
        let starts = || {
            let (says, looked) = watch::channel(None);
            let places = places.clone();
            tokio::task::spawn_blocking(move || {
                let over = Over(places.data.clone());
                let found = find(&places);
                drop(over);
                let _ = says.send(Some(found));
            });
            looked
        };
        let looked = looks.entry(places.data.clone()).or_insert_with(starts);
        looked.clone()
    };
    let found = looked.wait_for(Option::is_some).await;
    let found = found.ok().and_then(|found| found.clone());
    found.unwrap_or_else(|| Err("it was not looked for to the end".to_owned().into()))
}

/// The same for a call, until that is `cancelled`.
pub async fn hosted_for(cancelled: &CancellationToken, places: &Places) -> Result<Python, Lacking> {
    tokio::select! {
        found = hosted(places) => found,
        () = cancelled.cancelled() => Err(GIVEN_UP.to_owned().into()),
    }
}

/// The one [`find`] answers where it is there already, for who only asks which it is: nothing is
/// fetched or made for it.
pub fn there(places: &Places) -> Option<Python> {
    if !own::is_there(places) {
        return None;
    }
    let making = Making::of(places, &own::at(places), &Base::here()).ok()?;
    making.known().or_else(|| {
        let found = making.is_there().then(|| making.found().ok()).flatten()?;
        making.keeps(found.clone());
        Some(found)
    })
}

/// One environment, and a view of it that has the hosts of one tree of drivers.
#[derive(Debug, Clone)]
struct Making {
    at: PathBuf,
    /// The lock file, and its SHA-256.
    lock: PathBuf,
    locked: String,
    hosts: PathBuf,
    /// Releases with one lock file share an environment, and each has hosts of its own: what is
    /// run is an environment that has nothing but where both are.
    view: PathBuf,
}

impl Making {
    /// That of the drivers in a directory, on a base.
    fn of(places: &Places, drivers: &Path, base: &Base) -> Result<Self, String> {
        let hosts = drivers.join(KIT);
        let lock = hosts.join(LOCK);
        let locked = fs::read(&lock).map_err(|why| format!("{}: {why}", lock.display()))?;
        let locked = sum(&locked);
        let named = match base {
            Base::Named(at) => at.to_string_lossy(),
            _ => "".into(),
        };
        // The data directory may be one that machines share.
        let of = json!([locked, named, env::consts::OS, env::consts::ARCH]);
        let at = kept(places).join(&sum(of.to_string().as_bytes())[..24]);
        let hosted = &sum(hosts.as_os_str().as_encoded_bytes())[..12];
        Ok(Self {
            view: at.join("hosts").join(hosted),
            at,
            lock,
            locked,
            hosts,
        })
    }

    /// The Python of it that this process found before.
    fn known(&self) -> Option<Python> {
        let found = lock(&FOUND);
        let (found, stood) = found.as_ref()?.get(&self.view)?;
        let now = stands(&found.program);
        // Another by now, it may be of another version, whose packages are elsewhere.
        (now[0].is_some() && now == *stood).then(|| found.clone())
    }

    fn keeps(&self, python: Python) {
        let mut found = lock(&FOUND);
        let found = found.get_or_insert_default();
        let stands = stands(&python.program);
        found.insert(self.view.clone(), (python, stands));
    }

    fn done(&self, base: &Base) -> Result<Python, Lacking> {
        let tried = |at: &Path, why: String| {
            let at = at.display();
            format!(
                "There is no Python of 3.13 or later that drivers can be hosted on; tried {at} \
                 ({why})."
            )
        };
        let never = |why: String| Lacking { why, passes: false };
        // One made before needs no base but its own, which the user may have named another than.
        if !matches!(base, Base::Named(_))
            && self.is_there()
            && let Ok(python) = self.found()
        {
            return Ok(python);
        }
        let program = match base {
            Base::None => {
                return Err(never(
                    "There is no Python of 3.13 or later that drivers can be hosted on: there is \
                     neither a uv nor a python3 on PATH."
                        .to_owned(),
                ));
            }
            Base::Named(at) | Base::OnPath(at) => {
                let said = self.asks(at).and_then(|said| Ok((said.release()?, said)));
                let (release, said) = said.map_err(|why| never(tried(at, why)))?;
                // A checkout's own environment has all of it, and its developers no network at
                // times.
                if own::is_of_a_checkout() && said.0["met"] == true {
                    let site = said.path();
                    let home = said.text("home").map_err(|why| tried(at, why))?;
                    let says = format!("home = {home}\ninclude-system-site-packages = false\n");
                    fs::create_dir_all(&self.at).map_err(|why| whole(&why, &self.at))?;
                    let made = self.at.join(MADE);
                    fs::write(&made, &self.locked).map_err(|why| whole(&why, &made))?;
                    self.lays(&release, &says, at, &site)?;
                    return Ok(said.python(self.program())?);
                }
                Some(at.as_path())
            }
            Base::Uv(_) => None,
        };
        let mut is_new = false;
        loop {
            if is_new || !self.is_there() {
                self.makes(program)?;
                is_new = true;
            }
            match self.found() {
                Ok(python) => return Ok(python),
                Err(why) if is_new => return Err(tried(&self.at.join("bin/python"), why).into()),
                // Its base is gone since, or is another.
                Err(_) => is_new = true,
            }
        }
    }

    fn program(&self) -> PathBuf {
        self.view.join("bin/python")
    }

    fn is_there(&self) -> bool {
        let made = fs::read_to_string(self.at.join(MADE));
        made.is_ok_and(|made| made == self.locked) && self.at.join("bin/python").exists()
    }

    /// Its Python as the hosts have it, where it runs and finds them.
    fn found(&self) -> Result<Python, String> {
        let says = self.at.join("pyvenv.cfg");
        let says = fs::read_to_string(&says).map_err(|why| whole(&why, &says))?;
        let program = self.at.join("bin/python");
        let said = self.asks(&program)?;
        let release = said.release()?;
        if said.0["met"] != true {
            return Err("it has not all that its lock file names".to_owned());
        }
        let site = self.at.join(format!("lib/python{release}/site-packages"));
        if !site.is_dir() {
            return Err(format!("it is Python {release} by now"));
        }
        self.lays(&release, &says, &program, &[site])?;
        let said = self.asks(&self.program())?;
        if !said.path().contains(&self.hosts) {
            return Err(format!("it does not look in {}", self.hosts.display()));
        }
        said.python(self.program())
    }

    fn asks(&self, program: &Path) -> Result<Said, String> {
        if !program.is_absolute() {
            return Err("not an absolute path".to_owned());
        }
        let mut command = bare(program);
        command.args(["-BPc", ASKS]).arg(&self.lock);
        let ran = run(&mut command, ANSWERING).map_err(|why| why.to_string())?;
        if ran.well.is_none() {
            return Err("it did not answer".to_owned());
        }
        let said = serde_json::from_str(&ran.out);
        said.map(Said)
            .map_err(|_| "it says nothing of itself".to_owned())
    }

    /// Puts the view in its place, where it is not there as it is to be.
    fn lays(
        &self,
        release: &str,
        says: &str,
        python: &Path,
        site: &[PathBuf],
    ) -> Result<(), String> {
        let mut looks = String::new();
        for one in std::iter::once(&self.hosts).chain(site) {
            let one = one.to_str().filter(|one| !one.contains(['\n', '\r']));
            let one = one.ok_or_else(|| "Python cannot be told where it is".to_owned())?;
            looks.push_str(&format!("{one}\n"));
        }
        let paths = format!("lib/python{release}/site-packages/hmz.pth");
        let is = |at: &Path| {
            let holds = |name: &str, text: &str| {
                fs::read_to_string(at.join(name)).is_ok_and(|said| said == text)
            };
            holds("pyvenv.cfg", says)
                && holds(&paths, &looks)
                && at
                    .join("bin/python")
                    .read_link()
                    .is_ok_and(|to| to == python)
        };
        if is(&self.view) {
            return Ok(());
        }
        let holding = Holding::beside(&self.view, MAKING)?;
        let made = holding.0.join("view");
        let lays = || {
            fs::create_dir_all(made.join("bin"))?;
            fs::create_dir_all(made.join(&paths).parent().unwrap_or(&made))?;
            fs::write(made.join("pyvenv.cfg"), says)?;
            fs::write(made.join(&paths), &looks)?;
            std::os::unix::fs::symlink(python, made.join("bin/python"))
        };
        lays().map_err(|why| whole(&why, &made))?;
        match fs::rename(&made, &self.view) {
            Err(_) if is(&self.view) => Ok(()),
            Err(_) => put(&made, &self.view),
            Ok(()) => Ok(()),
        }
    }

    /// Makes the environment and puts it in its place whole: on a `program`, or else on the one `uv`
    /// answers. Only archives go in whose SHA-256 the lock file states (REQ-DAEMON-106).
    fn makes(&self, program: Option<&Path>) -> Result<(), String> {
        let holding = Holding::beside(&self.at, MAKING * 2)?;
        let (made, empty) = (holding.0.join("venv"), holding.0.join("empty"));
        fs::create_dir(&empty).map_err(|why| whole(&why, &empty))?;
        let until = Instant::now() + MAKING;
        let python = made.join("bin/python");
        let runs = |program: &Path, words: &[&OsStr]| {
            let mut command = bare(program);
            // Where no settings of a project's are, and no file that a name is taken for.
            command.current_dir(&empty).args(words);
            apart(&mut command);
            let left = until.saturating_duration_since(Instant::now());
            let ran = run_whole(&mut command, left).map_err(|why| reason(&why))?;
            let said = [&ran.err, &ran.out].map(|one| one.trim());
            let said = said.into_iter().find(|one| !one.is_empty());
            match ran.well {
                Some(true) => Ok(()),
                Some(false) => Err(last(said.unwrap_or("nothing says why")).to_owned()),
                None => Err(format!("it took over {} s", MAKING.as_secs())),
            }
        };
        let failed = |why: String| {
            format!("The Python environment that drivers are hosted in could not be made: {why}")
        };
        let only = ["--require-hashes", "--only-binary", ":all:"].map(OsStr::new);
        let from = [OsStr::new("-r"), self.lock.as_os_str()];
        if let Some(uv) = on_path("uv") {
            let asked: Vec<&OsStr> = match program {
                Some(program) => vec![program.as_os_str()],
                None => ASKED_OF_UV.map(OsStr::new).into(),
            };
            let mut done = Err(String::new());
            for one in asked {
                let venv = ["venv", "--quiet", "--no-project", "--python"].map(OsStr::new);
                let venv = [&venv[..], &[one, made.as_os_str()]].concat();
                let _ = fs::remove_dir_all(&made);
                // The first says it best: it is the one that is fetched.
                match runs(&uv, &venv) {
                    Ok(()) => done = Ok(()),
                    Err(why) if done.as_ref().is_err_and(String::is_empty) => done = Err(why),
                    Err(_) => {}
                }
                if done.is_ok() {
                    break;
                }
            }
            done.map_err(failed)?;
            let words = [
                "pip",
                "install",
                "--quiet",
                "--compile-bytecode",
                "--python",
            ];
            let words = words.map(OsStr::new);
            let words = [&words[..], &[python.as_os_str()], &only, &from].concat();
            runs(&uv, &words).map_err(failed)?;
        } else {
            let program = program.ok_or_else(|| failed("uv is gone".to_owned()))?;
            let venv = ["-m", "venv"].map(OsStr::new);
            runs(program, &[&venv[..], &[made.as_os_str()]].concat()).map_err(failed)?;
            let words = [
                "-m",
                "pip",
                "install",
                "--quiet",
                "--no-input",
                "--no-cache-dir",
                "--disable-pip-version-check",
                // Which a user may have set for every install, and by which it goes elsewhere or
                // nowhere.
                "--no-user",
                "--target=",
                "--root=/",
                "--prefix",
            ];
            let words = words.map(OsStr::new);
            let words = [&words[..], &[made.as_os_str()], &only, &from].concat();
            runs(&python, &words).map_err(failed)?;
        }
        if self.asks(&python).map_err(failed)?.0["met"] != true {
            let why = "what was installed is not all that its lock file names";
            return Err(failed(why.to_owned()));
        }
        let marks = made.join(MADE);
        fs::write(&marks, &self.locked).map_err(|why| whole(&why, &marks))?;
        // Another process may have made the same meanwhile, and runs hosts on it.
        match fs::rename(&made, &self.at) {
            Err(_) if self.is_there() && self.found().is_ok() => Ok(()),
            Err(_) => put(&made, &self.at),
            Ok(()) => Ok(()),
        }
    }
}

/// The end of what a program said, which says why it failed.
fn last(said: &str) -> &str {
    let from = said.len().saturating_sub(TOLD);
    let from = (from..said.len()).find(|at| said.is_char_boundary(*at));
    &said[from.unwrap_or(0)..]
}

/// Removes what those that were killed left of environments.
pub fn sweeps(places: &Places) {
    own::left_in(&kept(places), MAKING * 2);
}

/// Removes every environment that was made from the lock file of none of the drivers in a directory
/// (REQ-DAEMON-092).
pub fn clears(places: &Places, drivers: &Path) {
    let entries = |at: &Path| {
        let all = fs::read_dir(at).into_iter().flatten().flatten();
        let all = all.filter(|one| !one.file_name().to_string_lossy().starts_with('.'));
        all.map(|one| one.path()).collect::<Vec<_>>()
    };
    let left = entries(drivers).into_iter();
    let left = left.filter_map(|one| fs::read(one.join(KIT).join(LOCK)).ok());
    let left: HashSet<String> = left.map(|said| sum(&said)).collect();
    for one in entries(&kept(places)) {
        let made = fs::read_to_string(one.join(MADE)).unwrap_or_default();
        if left.contains(&made) {
            continue;
        }
        if let Err(why) = own::goes(&one) {
            logs(format_args!("{} is not removed: {why}", one.display()));
        }
    }
}
