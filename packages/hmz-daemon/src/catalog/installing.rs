//! Flows installed out of a flowverse, switched to another version, and uninstalled.

use std::collections::{BTreeMap, HashMap};
use std::fs;
use std::io::{self, BufRead, Read};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

use serde::{Deserialize, Serialize};

use super::Catalog;
use super::index::{Index, Listed, prefix, versions};
use super::manifest::{Manifest, read, reason};
use super::names::{OFFICIAL, called, is_name, plain, quoted};
use super::placing::{Holding, Links, Turn, copied, keeps_private, put};
use super::program::{run_whole, told};
use super::source::{Source, key, name_of};
use super::verses::{INSTALLED, away, directories};
use crate::epic::whole;
use crate::flow::provisioning;
use crate::lifecycle::apart;
use crate::plugins::{self, Kind, PluginManifest};
use crate::walking::walk;

/// What an installed flow's or driver's directory holds that says what it was installed from.
pub const RECORD: &str = ".installed.json";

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

/// One flow installed, as the record in its directory says.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Installed {
    pub verse: String,
    pub id: String,
    pub version: String,
    /// The commit it was copied out of, or "" for what is of no repository.
    #[serde(default)]
    pub commit: String,
    /// Where it came from, as its flowverse said or where a path of it led.
    #[serde(default)]
    pub url: String,
    /// The directory it was in, of its repository or of the flowverse.
    #[serde(default)]
    pub path: String,
    /// The skills fetched into its own as it was installed, by the URL its roles name them by.
    #[serde(default)]
    pub skills: BTreeMap<String, Vec<String>>,
}

impl Installed {
    /// What it is run as.
    pub fn called(&self) -> String {
        called(&self.verse, &self.id)
    }

    /// Whether a flowverse still lists it from where it was installed from.
    fn matches(&self, listed: &Listed) -> bool {
        let recorded = self.recorded();
        !recorded.is_empty() && key(&listed.url).is_ok_and(|listed| listed == recorded)
    }

    /// The source it was installed from, or "" where its record says none that can be told.
    fn recorded(&self) -> String {
        key(&self.url).unwrap_or_default()
    }
}

/// An installed flow there is a newer version of, and that version.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Update {
    pub installed: Installed,
    pub version: String,
}

/// The record of what is installed in a directory, or None where there is none to be read.
pub fn recorded(at: &Path) -> Option<Installed> {
    serde_json::from_slice(&fs::read(at.join(RECORD)).ok()?).ok()
}

/// A flow's name, `[@<flowverse>/]<id>`, as its flowverse and its id.
pub fn parted(name: &str) -> Result<(String, String), String> {
    let (verse, id) = match name.strip_prefix('@') {
        Some(rest) => rest.split_once('/').unwrap_or((rest, "")),
        None => (OFFICIAL, name),
    };
    if !is_name(verse) || id.is_empty() || id.starts_with('.') || id.contains('/') {
        let name = quoted(name);
        return Err(format!(
            "{name} is not a flow's name, [@<flowverse>/]<flow>"
        ));
    }
    Ok((verse.to_owned(), id.to_owned()))
}

impl Catalog {
    /// Where one flow of a flowverse is, once it is installed.
    fn place(&self, verse: &str, id: &str) -> PathBuf {
        self.kept(verse).join(INSTALLED).join(id)
    }

    /// Every flow installed, by flowverse and by id. A directory with no record of its own, as one
    /// made by hand, is none.
    pub fn installed(&self) -> Vec<Installed> {
        let verses = directories(&self.places.flowverses_dir());
        let mut all = Vec::new();
        for verse in verses {
            for at in directories(&verse.join(INSTALLED)) {
                let one = recorded(&at);
                all.extend(
                    one.filter(|one| one.verse == name_of(&verse) && one.id == name_of(&at)),
                );
            }
        }
        all
    }

    /// Every installed flow whose own source tags a newer version. One installed at a version that
    /// is not in order is offered none.
    pub fn updates(&self) -> Vec<Update> {
        let mut indexes = HashMap::<String, Index>::new();
        let mut found = Vec::new();
        for one in self.installed() {
            let index = indexes.entry(one.verse.clone()).or_insert_with(|| {
                let verse = self.flowverse(&one.verse);
                verse.map(|verse| self.index(&verse)).unwrap_or_default()
            });
            let listed = index.flows.iter().find(|listed| listed.id == one.id);
            let Some(listed) = listed.filter(|listed| listed.kind == "ref" && one.matches(listed))
            else {
                continue;
            };
            let Ok(source) = Source::reached(&listed.url) else {
                continue;
            };
            let newer = versions::newer(&listed.versions, &one.version, prefix(&source));
            if let Some(version) = newer.map(|newer| newer.version.clone()) {
                let installed = one;
                found.push(Update { installed, version });
            }
        }
        found
    }

    /// Installs one version of a flow, "" for the default, in place of the one there is. What
    /// fails leaves that as it was.
    pub fn install(&self, name: &str, version: &str) -> Result<Installed, String> {
        let (verse, id) = parted(name)?;
        let place = self.place(&verse, &id);
        let _turn = Turn::at(&place)?;
        let (one, listed, chosen) = self.chosen(&verse, &id, version, Kind::Flow)?;
        if let Some(have) = recorded(&place) {
            let name = have.called();
            if have.recorded().is_empty() {
                return Err(format!(
                    "{name} has no usable source in its install record. Verify its source, then \
                     uninstall and reinstall it."
                ));
            }
            if !have.matches(&listed) {
                let (was, is) = (plain(&have.url), plain(&listed.url));
                return Err(format!(
                    "{name} was installed from {was}. The flowverse now lists a different source, \
                     {is}. Verify the new source, then uninstall and reinstall the flow to switch."
                ));
            }
            if !chosen.commit.is_empty()
                && (&have.version, &have.commit) == (&chosen.version, &chosen.commit)
            {
                // One that an earlier release installed is as the umask had it.
                keeps_private(&place)?;
                return Ok(have);
            }
        }
        let fetched = self.brought(&one, &listed, &chosen, Kind::Flow)?;
        let holding = Holding::beside(&place, STALE)?;
        let held = holding.0.join("flow");
        copied(
            &fetched.at,
            &held,
            &[".git", "__pycache__", RECORD],
            Links::Kept,
        )?;
        keeps_private(&held)?;
        if let Manifest::Package(flow) = read(&held)? {
            setup(&held, &flow, &self.places.cache)?;
        }
        // Fetched now, so that a run reads every skill it works by out of the flow itself.
        let called = format!("@{verse}/{id} {}", chosen.version);
        let skills = self.packed(&held, &called);
        let skills = skills
            .map_err(|why| format!("{called} names a skill that cannot be fetched: {why}"))?;
        let record = Installed {
            verse,
            id,
            version: chosen.version,
            commit: fetched.commit,
            url: key(&listed.url)?,
            path: fetched.path,
            skills,
        };
        written(&held, &record)?;
        put(&held, &place)?;
        Ok(record)
    }

    /// Takes one installed flow away. Whether there was one.
    pub fn uninstall(&self, name: &str) -> Result<bool, String> {
        let (verse, id) = parted(name)?;
        let place = self.place(&verse, &id);
        let _turn = Turn::at(&place)?;
        if recorded(&place).is_none_or(|one| one.id != id) {
            return Ok(false);
        }
        away(&place).map(|()| true)
    }
}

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
