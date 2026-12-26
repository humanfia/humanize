//! The accounts saved, each a directory of its own under `providers/<cli>/<name>/`.

use std::fmt;
use std::fs;
use std::io;
use std::os::unix::fs::{DirBuilderExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use hmz_wire::harness::{Account, Profile};
use hmz_wire::pyjson::quoted;
use regex::Regex;
use serde_json::{Map, Value, json};

use super::known::Known;
use super::profile::{ENV, credentials, normal};
use crate::api::workspace::resolved;
use crate::places::{Places, atomic_write};
use crate::seam::reach::Offered;
use crate::store::secrets::utc_stamp;

/// Variables and what they are set to, in the order they were set.
#[derive(Clone, Default, PartialEq, Eq)]
pub struct Variables(Vec<(String, String)>);

impl fmt::Debug for Variables {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_set().entries(self.iter().map(|one| one.0)).finish()
    }
}

impl Variables {
    pub fn get(&self, name: &str) -> Option<&str> {
        self.iter().find(|one| one.0 == name).map(|one| one.1)
    }

    pub fn set(&mut self, name: &str, value: &str) {
        match self.0.iter_mut().find(|one| one.0 == name) {
            Some(held) => value.clone_into(&mut held.1),
            None => self.0.push((name.to_owned(), value.to_owned())),
        }
    }

    pub fn iter(&self) -> impl Iterator<Item = (&str, &str)> {
        self.0.iter().map(|(name, value)| (&**name, &**value))
    }

    pub fn is_empty(&self) -> bool {
        self.0.is_empty()
    }

    pub fn to_json(&self) -> Value {
        let all = self.iter().map(|(name, value)| (name.into(), value.into()));
        Value::Object(all.collect())
    }
}

impl<N: AsRef<str>, V: AsRef<str>> FromIterator<(N, V)> for Variables {
    fn from_iter<T: IntoIterator<Item = (N, V)>>(all: T) -> Self {
        let mut held = Self::default();
        for (name, value) in all {
            held.set(name.as_ref(), value.as_ref());
        }
        held
    }
}

/// An account: what a turn under it is run with.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Saved {
    pub cli: String,
    /// "" for the one this machine is signed into outside Humanize, which nobody saved.
    pub name: String,
    /// The way in it was made by.
    pub way: String,
    pub env: Variables,
    pub args: Vec<String>,
    pub made: String,
}

/// Why a name is not one an account may be kept under.
pub fn name_refused(name: &str) -> Option<String> {
    static NAMED: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"\A[A-Za-z0-9][A-Za-z0-9._-]*\z").expect("a pattern"));
    (!NAMED.is_match(name)).then(|| {
        format!(
            "{} is not a valid account name: letters, digits, dot, dash and underscore, \
             starting with a letter or a digit",
            quoted(name)
        )
    })
}

/// Fills `{VARIABLE}` with what each was answered.
pub fn filled(said: &str, answers: &Variables) -> String {
    let answers = answers.iter();
    answers.fold(said.to_owned(), |said, (name, value)| {
        said.replace(&format!("{{{name}}}"), value)
    })
}

/// Where accounts are saved.
#[derive(Debug, Clone)]
pub struct Store {
    under: PathBuf,
    places: Places,
}

impl Store {
    pub fn new(places: Places) -> Self {
        let under = places.data.join("providers");
        Self { under, places }
    }

    /// The directory of an account, whether or not there is one, or why there can be none.
    pub fn at(&self, cli: &str, name: &str) -> Result<PathBuf, String> {
        match name_refused(name) {
            Some(why) => Err(why),
            None => Ok(self.under.join(cli).join(name)),
        }
    }

    /// An account of a harness, by its id, or the machine's own for "".
    pub fn find(&self, cli: &str, name: &str) -> Option<Saved> {
        if name.is_empty() {
            return Some(Saved {
                cli: cli.to_owned(),
                ..Saved::default()
            });
        }
        read(cli, name, &self.at(cli, name).ok()?)
    }

    /// Every account of the harnesses there are, by harness and by name.
    pub fn all(&self, known: &Known) -> Vec<Saved> {
        let mut all = Vec::new();
        for folder in directories(&self.under) {
            let Some(cli) = known.named(&folder) else {
                continue;
            };
            let within = self.under.join(&folder);
            let names = directories(&within).into_iter();
            let names = names.filter(|name| name_refused(name).is_none());
            all.extend(names.filter_map(|name| read(&cli.id, &name, &within.join(&name))));
        }
        all
    }

    /// Writes an account down in place of any of its name, and makes the directories its
    /// credentials land in. Those there already are left alone.
    pub fn write(&self, mut one: Saved, profile: &Profile) -> Result<Saved, String> {
        let at = self.at(&one.cli, &one.name)?;
        one.made = utc_stamp();
        private(&at).map_err(|why| said(&at, &why))?;
        let whole = json!({
            "cli": one.cli, "name": one.name, "way": one.way, "env": one.env.to_json(),
            "args": one.args, "made": one.made,
        });
        let file = at.join("provider.json");
        atomic_write(&file, indented(&whole).as_bytes(), 0o600)
            .map_err(|why| format!("{why:#}"))?;
        self.ready(&one, profile)?;
        Ok(one)
    }

    /// Makes the directories the credentials of an account land in.
    pub fn ready(&self, one: &Saved, profile: &Profile) -> Result<(), String> {
        for (_, instead) in self.swaps(one, profile)? {
            if let Some(above) = instead.parent() {
                private(above).map_err(|why| said(above, &why))?;
            }
        }
        Ok(())
    }

    /// Takes an account away with all in its directory; whether there was one.
    pub fn remove(&self, cli: &str, name: &str) -> Result<bool, String> {
        let at = self.at(cli, name)?;
        if !at.is_dir() {
            return Ok(false);
        }
        fs::remove_dir_all(&at).map_err(|why| said(&at, &why))?;
        Ok(true)
    }

    /// Each path the CLI names its credentials by, and the one of the account in its place: what
    /// names most first. None for the machine's own.
    pub fn swaps(&self, one: &Saved, profile: &Profile) -> Result<Vec<(PathBuf, PathBuf)>, String> {
        if one.name.is_empty() {
            return Ok(Vec::new());
        }
        let at = self.at(&one.cli, &one.name)?;
        let mut held = Vec::new();
        for (real, under) in credentials(profile) {
            let instead = normal(&at.join(under));
            let settled = PathBuf::from(resolved(&real));
            // A CLI that settles a path before it opens it names the same file by another.
            if settled != real {
                held.push((normal(&real), instead.clone()));
                held.push((settled, instead));
            } else {
                held.push((normal(&real), instead));
            }
        }
        held.sort_by_key(|one| std::cmp::Reverse(one.0.to_string_lossy().chars().count()));
        Ok(held)
    }

    /// The account as a driver is handed it, or None for the machine's own.
    pub fn handed(&self, one: &Saved) -> Option<Account> {
        let at = self.at(&one.cli, &one.name).ok()?;
        let env = one.env.iter();
        Some(Account {
            cli: one.cli.clone(),
            name: one.name.clone(),
            way: Some(one.way.clone()),
            env: Some(env.map(|(name, one)| (name.into(), one.into())).collect()),
            args: Some(one.args.clone()),
            made: Some(one.made.clone()),
            directory: Some(at.to_string_lossy().into_owned()),
        })
    }

    pub fn places(&self) -> &Places {
        &self.places
    }
}

impl crate::seam::reach::Accounts for Store {
    fn find(&self, harness: &str, name: &str) -> Result<Option<Account>, crate::seam::Failure> {
        let known = Known::read(&self.places);
        let one = known.named(harness);
        let one = one.and_then(|one| Self::find(self, &one.id, name));
        Ok(one.and_then(|one| self.handed(&one)))
    }
}

impl crate::seam::reach::Models for Store {
    fn offered(&self, harness: &str, account: &str) -> Option<Offered> {
        let kept = crate::catalogue::models::kept(&self.places, harness, account);
        let asked = kept.asked.split('T').next().unwrap_or_default().to_owned();
        (!kept.models.is_empty()).then_some(Offered {
            models: kept.models,
            asked,
        })
    }
}

fn said(at: &Path, why: &io::Error) -> String {
    format!("{}: {why}", at.display())
}

/// `json.dumps(value, indent=2)`, and the end of the line.
pub fn indented(value: &Value) -> String {
    let whole = serde_json::to_string_pretty(value).expect("JSON is written");
    let mut out = String::with_capacity(whole.len() + 1);
    for one in whole.chars() {
        if one <= '~' {
            out.push(one);
            continue;
        }
        for unit in one.encode_utf16(&mut [0; 2]) {
            out.push_str(&format!("\\u{unit:04x}"));
        }
    }
    out.push('\n');
    out
}

/// Makes a directory and each missing above it, every one kept to its owner whatever the umask.
fn private(at: &Path) -> io::Result<()> {
    if at.is_dir() {
        return Ok(());
    }
    if let Some(above) = at.parent() {
        private(above)?;
    }
    match fs::DirBuilder::new().mode(0o700).create(at) {
        Err(why) if why.kind() == io::ErrorKind::AlreadyExists => Ok(()),
        Err(why) => Err(why),
        Ok(()) => fs::set_permissions(at, fs::Permissions::from_mode(0o700)),
    }
}

/// The names of the directories in one, in order.
fn directories(at: &Path) -> Vec<String> {
    let within = fs::read_dir(at).into_iter().flatten().flatten();
    let within = within.filter(|one| one.path().is_dir());
    let mut names: Vec<_> = within
        .filter_map(|one| one.file_name().into_string().ok())
        .collect();
    names.sort();
    names
}

/// The account a directory holds, or None where it holds nothing readable. Whose it is and what
/// it is called is where it is kept, whatever the file says.
fn read(cli: &str, name: &str, at: &Path) -> Option<Saved> {
    let said = fs::read_to_string(at.join("provider.json")).ok()?;
    let said: Map<String, Value> = serde_json::from_str(&said).ok()?;
    let text = |one: &Value| one.as_str().map_or_else(|| one.to_string(), str::to_owned);
    let member = |name: &str| said.get(name).and_then(Value::as_str).unwrap_or_default();
    let env = said.get("env").and_then(Value::as_object);
    let env = env.into_iter().flatten();
    let args = said.get("args").and_then(Value::as_array);
    Some(Saved {
        cli: cli.to_owned(),
        name: name.to_owned(),
        way: Some(member("way"))
            .filter(|way| !way.is_empty())
            .unwrap_or(ENV)
            .to_owned(),
        env: env.map(|(name, one)| (name, text(one))).collect(),
        args: args.into_iter().flatten().map(text).collect(),
        made: member("made").to_owned(),
    })
}
