//! The Python environment of the worker of a format 0 flow: made by one script,
//! which runs on whichever machine the worker is to run on.

use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

use serde_json::json;
use sha2::{Digest, Sha256};
use tokio_util::sync::CancellationToken;

use super::worker::unstarted;
use crate::catalog::git::Fetching;
use crate::catalog::manifest::{reason, requirement};
use crate::catalog::names::{plain, signed_out};
use crate::catalog::offloaded;
use crate::catalog::program::run_whole;
use crate::lifecycle::apart;
use crate::plugins::for_flows::{self, Base, FlowPython, Named};
use crate::seam::Failure;

/// The Python a flow written in it runs on there, and the release of its package.
const VERSION: &str = "3.13";
const RELEASE: &str = env!("CARGO_PKG_VERSION");
/// Why one that is first made may well not be, beyond what was tried says.
const FIRST: &str = match RELEASE.as_bytes() {
    b"0.0.0" => {
        "as no index has the hmz-flowrt of a checkout: have HMZ_PYTHON name a Python that has it"
    }
    _ => "which takes a network where a release is first used",
};
/// The one that makes it on another machine, where that has no `uv`.
pub const MAKES: &str = "python3";
/// How long making one may take.
pub const PROVISIONING: Duration = Duration::from_secs(900);
/// How many lines of why it could not be made are told: a build may say thousands.
const TOLD: usize = 40;

/// What is under the cache directory of the machine: every environment, and beside them the files
/// of the flows of another machine than this one.
pub const DIRECTORY: &str = "flow-workers";

/// Takes away what was being put there and never was, as where whoever put it was killed, or lost
/// the machine: a day old, which nothing being put there still is.
pub const SWEEPS: &str = r#"
find "$root" -mindepth 1 -maxdepth 1 -type d -name '.*.*' -mtime +0 -exec rm -rf {} + 2>/dev/null || :
find "$root/flows" -mindepth 1 -maxdepth 1 -type d -name '*.*' -mtime +0 -exec rm -rf {} + 2>/dev/null || :
"#;

/// Ends where the environment is there. What it is told is its name, that of the directory it is
/// made in, the version of Python, the Python that makes it where there is no `uv`, and all that is
/// installed. One whose Python is by now of another version than its packages were installed for, as
/// where the machine's own was upgraded, is none: `.hmz-ready` says which, but for one that an
/// earlier release made.
const FINDS: &str = r#"
venv="$root/$1" making="$root/$2" python="$3" makes="$4"
shift 4
version() { "$1/bin/python" -c 'import sys; print("%d.%d" % sys.version_info[:2])'; }
whole() {
  test -x "$1/bin/python" && test -f "$1/.hmz-ready" || return 1
  test ! -s "$1/.hmz-ready" || test "$(cat "$1/.hmz-ready")" = "$(version "$1" 2>/dev/null)"
}
if whole "$venv"; then printf '%s\n' "$root"; exit 0; fi
"#;

/// Makes the environment of a worker beside where it is to be, and puts it there whole: another
/// doing the same meanwhile finds one of the two, never half of one. What installs stands in an
/// empty directory, with no settings of a project's and no file that a name could be taken for.
const BUILDS: &str = r##"
mkdir -p "$root"
mkdir -m 700 "$making"
trap 'rm -rf "$making"' EXIT
mkdir "$making/empty"
cd "$making/empty"
if command -v uv >/dev/null 2>&1; then
  uv venv --python "$python" "$making/venv" --quiet >&2
  # The worker keeps nothing it compiles, and would compile all of it each time it starts: also
  # what it takes of a Python that uv downloaded, which comes with nothing compiled.
  uv pip install --quiet --compile-bytecode --python "$making/venv/bin/python" "$@" >&2
  "$making/venv/bin/python" -c '
import os, py_compile, sys
import hmz.flows.worker
if "/uv/python/" in sys.base_prefix:
    for one in list(sys.modules.values()):
        at, kept = getattr(one, "__file__", None), getattr(one, "__cached__", None)
        if at and kept and at.startswith(sys.base_prefix) and not os.path.exists(kept):
            py_compile.compile(at, kept)
' >/dev/null 2>&1 || :
else
  "$makes" -c '
import sys
if sys.version_info < (3, 13):
    sys.exit("%s is Python %d.%d, and there is no uv: a flow needs uv, or a Python of 3.13 or later"
             % (sys.executable, *sys.version_info[:2]))
' >&2
  "$makes" -m venv "$making/venv" >&2
  "$making/venv/bin/python" -m pip install --no-input --no-cache-dir "$@" >&2
fi
cd "$root"
# What starts a program that was installed names the Python where it was made.
"$making/venv/bin/python" -c '
import os, pathlib, sys
was, now = map(os.fsencode, sys.argv[1:])
for one in pathlib.Path(os.fsdecode(was), "bin").iterdir():
    if one.is_file() and not one.is_symlink():
        said = one.read_bytes()
        if said.startswith(b"#!") and was in said:
            one.write_bytes(said.replace(was, now))
' "$making/venv" "$venv"
version "$making/venv" > "$making/venv/.hmz-ready"
renames() {
  "$making/venv/bin/python" -c 'import os, sys; os.rename(*sys.argv[1:])' "$1" "$2" 2>/dev/null
}
if ! whole "$venv"; then
  if test -e "$venv" && renames "$venv" "$making/broken" && whole "$making/broken"; then
    renames "$making/broken" "$venv" || :
  fi
  renames "$making/venv" "$venv" || whole "$venv"
fi
printf '%s\n' "$root"
"##;

/// A name no other of its kind has.
pub fn random() -> String {
    hex::encode(rand::random::<[u8; 6]>())
}

/// An environment to be had, for a flow that depends on this much.
pub struct Provision {
    dependencies: Vec<String>,
    /// The Python it is made on, where that is one the user names.
    base: Option<Base>,
    digest: String,
    /// What it is made in, under the same directory.
    pub beside: String,
}

impl Provision {
    pub fn of(dependencies: &[String]) -> Self {
        Self::on(dependencies, None)
    }

    /// The same, made on one Python alone where it is given: an environment of its own.
    fn on(dependencies: &[String], base: Option<Base>) -> Self {
        let python = base.as_ref().map_or_else(
            || VERSION.to_owned(),
            |one| format!("{} {}", one.version, one.program.display()),
        );
        let mut of = vec![python, package()];
        of.extend_from_slice(dependencies);
        let digest = hex::encode(Sha256::digest(json!(of).to_string()))[..24].to_owned();
        Self {
            dependencies: dependencies.to_vec(),
            beside: format!(".{digest}.{}", random()),
            digest,
            base,
        }
    }

    /// What makes it where it is not there yet, and says where all of them are: a script that has
    /// `root`, and stops at the first thing that fails.
    pub fn script(&self) -> String {
        let told = if self.dependencies.is_empty() {
            String::new()
        } else {
            self.fetching().script()
        };
        format!("{SWEEPS}{FINDS}{told}{BUILDS}")
    }

    /// What that script is given: also the Python that makes it on a machine that has no `uv`.
    pub fn args(&self, makes: &str) -> Vec<String> {
        let named = self.base.as_ref().map(|one| one.program.to_string_lossy());
        let (python, makes) = match named.as_deref() {
            Some(named) => (named, named),
            None => (VERSION, makes),
        };
        let names = [&self.digest, &self.beside, python, makes].map(str::to_owned);
        let needed = self.dependencies.iter();
        let needed = needed.map(|one| requirement::unlike_a_file(one));
        names.into_iter().chain([package()]).chain(needed).collect()
    }

    /// The program of its Python, by what the script said.
    pub fn python(&self, said: &str) -> String {
        // Whatever a login shell greets with comes before it.
        let root = said.trim_end().lines().last().unwrap_or("");
        format!("{root}/{}/bin/python", self.digest)
    }

    /// Why there is none, by what the script said, without what signs in to any URL.
    pub fn failed(&self, said: &str) -> String {
        let urls = self.urls();
        let said = signed_out(said.trim(), urls.iter().map(String::as_str), "***");
        let said = shortened(&said);
        if self.dependencies.is_empty() {
            return said;
        }
        let all: Vec<_> = self.dependencies.iter().map(|one| plain(one)).collect();
        let all = all.join(", ");
        format!("what the flow depends on, {all}, could not be installed: {said}")
    }

    fn urls(&self) -> Vec<String> {
        let all = self.dependencies.iter();
        all.filter_map(|one| requirement::url(one)).collect()
    }

    fn fetching(&self) -> Fetching {
        Fetching::of(self.urls().iter().map(String::as_str))
    }

    /// The Python of it on this machine, where it is whole there, as can be told without a program
    /// being started: whether its Python is of the version it was made for is told by the name of
    /// the file that is.
    fn stands(&self, root: &Path) -> Option<FlowPython> {
        let venv = root.join(&self.digest);
        let version = fs::read_to_string(venv.join(".hmz-ready")).ok()?;
        let program = venv.join("bin/python");
        let runs = program.canonicalize().ok()?;
        let is_same = runs.file_name()?.to_str()? == format!("python{}", version.trim());
        is_same.then(|| found(program, &venv, version.trim()))
    }

    /// Makes it on this machine, under `root`, where it is not whole there, and answers its Python.
    fn made(&self, root: &Path) -> Result<FlowPython, String> {
        if let Some(stands) = self.stands(root) {
            return Ok(stands);
        }
        let mut command = Command::new("/bin/sh");
        apart(&mut command);
        let script = self.script();
        let script = format!("set -eu\nroot=\"$1\"\nshift\n{script}");
        command.args(["-c", &script, "sh"]).arg(root);
        command.args(self.args(MAKES));
        let ran = run_whole(&mut command, PROVISIONING);
        // The script does as much itself, unless it was killed.
        let _ = fs::remove_dir_all(root.join(&self.beside));
        let ran = ran.map_err(|why| reason(&why))?;
        match ran.well {
            Some(true) => {
                let venv = root.join(&self.digest);
                // Of one that an earlier release made it is not said.
                let version = fs::read_to_string(venv.join(".hmz-ready")).unwrap_or_default();
                Ok(found(venv.join("bin/python"), &venv, version.trim()))
            }
            Some(false) => {
                let said = [&ran.err, &ran.out].map(|one| one.trim());
                let said = said.into_iter().find(|one| !one.is_empty());
                let why = self.failed(said.unwrap_or("nothing says why"));
                Err(why + &self.fetching().withheld())
            }
            None => Err(self.failed(&format!("it took over {} s", PROVISIONING.as_secs()))),
        }
    }
}

/// The Python of an environment here, by where one of its version keeps its packages.
fn found(program: PathBuf, venv: &Path, version: &str) -> FlowPython {
    let site = venv.join(format!("lib/python{version}/site-packages"));
    FlowPython {
        program,
        flows: site.join("hmz/flows"),
        path: vec![site],
    }
}

fn package() -> String {
    format!("hmz-flowrt=={RELEASE}")
}

/// The first lines and the last, where there are many.
fn shortened(said: &str) -> String {
    let lines: Vec<&str> = said.lines().collect();
    if lines.len() <= TOLD {
        return said.to_owned();
    }
    let (first, last) = (&lines[..TOLD / 4], &lines[lines.len() - TOLD * 3 / 4..]);
    [first, &["..."], last].concat().join("\n")
}

/// The Python of the worker Humanize brings on this machine, for a flow that depends on this much:
/// the one the user names where it has the package, for which nothing is installed, and else that of
/// an environment under the `cache` directory of Humanize's, made where there is none yet, on the one
/// the user names where they do.
pub fn here(cache: &Path, dependencies: &[String]) -> Result<FlowPython, String> {
    // The first time, the one the user names is started to ask.
    let base = match for_flows::asked_named()? {
        Some(Named::Has(python)) => return Ok(python),
        Some(Named::Lacks(base)) => Some(base),
        None => None,
    };
    let made = Provision::on(dependencies, base).made(&cache.join(DIRECTORY));
    made.map_err(|why| {
        format!("the Python environment of the flow's worker could not be made, {FIRST}: {why}")
    })
}

/// The same for one that serves, given up where nobody waits for it any more.
pub async fn waited(cache: &Path, dependencies: &[String]) -> Result<FlowPython, Failure> {
    let (cache, dependencies) = (cache.to_owned(), dependencies.to_owned());
    let over = CancellationToken::new();
    let _gives_up = over.clone().drop_guard();
    let made = offloaded(&over, move || here(&cache, &dependencies)).await;
    made.map_err(unstarted)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// An environment is named by all that is in it.
    #[test]
    fn an_environment_is_named_by_what_is_in_it() {
        let named = |all: &[&str]| {
            let all: Vec<String> = all.iter().map(|one| (*one).to_owned()).collect();
            Provision::of(&all).digest
        };
        assert_eq!(named(&["a>=1"]), named(&["a>=1"]));
        let all = [
            named(&[]),
            named(&["a>=1"]),
            named(&["a>=2"]),
            named(&["a>=1", "b"]),
        ];
        for (at, one) in all.iter().enumerate() {
            assert!(!all[..at].contains(one), "{all:?}");
        }
    }

    #[test]
    fn why_there_is_none_names_what_was_asked_for_and_no_secret() {
        let on = ["dep @ git+https://me:s3cret@example.com/dep".to_owned()];
        let long: Vec<String> = (0..500).map(|one| format!("line {one}")).collect();
        let said = format!(
            "error: https://me:s3cret@example.com/dep: no\n{}\nthe end",
            long.join("\n")
        );
        let why = Provision::of(&on).failed(&said);
        assert!(!why.contains("s3cret"), "{why}");
        assert!(why.contains("dep @ git+https://***@example.com/dep, could not"));
        assert!(why.contains("error: ") && why.ends_with("the end"), "{why}");
        assert!(why.lines().count() <= TOLD + 1);
    }
}
