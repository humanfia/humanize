//! One recorded case composed here, and how the two differ.

use std::collections::{BTreeMap, BTreeSet};
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use serde::Deserialize;
use serde_json::{Map, Value, json};

use super::world;
use crate::coganchor::turns::Taking;
use crate::harness::composing::account::environment;
use crate::harness::composing::fence::{Fence, Machine, rules};
use crate::harness::composing::install::{Own, found, placed};
use crate::harness::composing::wrapping::{Beside, Far, Wrapped};
use crate::harness::composing::{Environment, Held, Made, Place, Rooms};
use crate::harness::process::{Afar, Route};
use crate::harness::programs::attended;
use crate::harness::tests::callbacks::Side;
use crate::session::lock;
use crate::wire::Fault;
use crate::wire::harness::{Access, Account, Mirroring, Needs, Permission, Profile};

/// A difference that there may be, with why it is one: what the engine said and this does not,
/// or this and not the engine, of one part of what a program is started with.
#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Difference {
    /// Which part: `fence.read`, say.
    of: String,
    /// What is only the engine's, and what is only this one's: each with `*` for anything.
    #[serde(default)]
    without: Vec<String>,
    #[serde(default)]
    with: Vec<String>,
    /// The drivers and the placements it is of. None for any.
    #[serde(default)]
    drivers: Vec<String>,
    #[serde(default)]
    places: Vec<String>,
    #[expect(dead_code, reason = "it is for whoever reads the list")]
    why: String,
}

/// What each case is composed to, part by part, each of a set of things.
type Parts = BTreeMap<String, BTreeSet<String>>;

fn globbed(said: &str, glob: &str) -> bool {
    let mut parts = glob.split('*');
    let first = parts.next().unwrap_or_default();
    let Some(mut rest) = said.strip_prefix(first) else {
        return false;
    };
    let mut parts: Vec<_> = parts.collect();
    let Some(last) = parts.pop() else {
        return rest.is_empty();
    };
    for part in parts {
        match rest.find(part) {
            Some(at) => rest = &rest[at + part.len()..],
            None => return false,
        }
    }
    rest.ends_with(last)
}

/// A driver, as it was recorded and as it is composed for here.
struct Recorded {
    profile: Profile,
    own: Own,
    accounts: BTreeMap<String, Option<Account>>,
    machine: Machine,
    rooms: Rooms,
    root: PathBuf,
    /// Paths by the names the record has for them, the longest first.
    names: Vec<(String, &'static str)>,
}

fn read<T: for<'de> Deserialize<'de>>(said: &Value) -> T {
    serde_json::from_value(said.clone()).unwrap()
}

impl Recorded {
    fn of(fixture: &Value, root: &Path) -> Self {
        let info = &fixture["info"];
        let machine = Machine::of(false);
        let homes = root.join("run/hmz/homes/hmz.session");
        let scratch = root.join("tmp/hmz.scratch");
        let rooms = Rooms {
            given: homes.join("given"),
            unpacked: homes.join("unpacked"),
            staged: homes.join("staged"),
            scratch: scratch.clone(),
        };
        for one in [&rooms.given, &rooms.unpacked, &rooms.staged, &scratch] {
            std::fs::create_dir_all(one).unwrap();
        }
        // As the daemon makes it, whatever this user's umask.
        let own = std::fs::Permissions::from_mode(0o700);
        std::fs::set_permissions(root.join("run/hmz"), own).unwrap();
        let at = |one: &Path| one.to_str().unwrap().to_owned();
        let mut names = vec![
            (at(&homes), "{homes}"),
            (at(&scratch), "{scratch}"),
            (at(root), "{root}"),
        ];
        names.sort_by_key(|one| std::cmp::Reverse(one.0.len()));
        let mut recorded = Self {
            profile: read(&info["profile"]),
            own: Own::default(),
            accounts: BTreeMap::new(),
            machine,
            rooms,
            root: root.to_owned(),
            names,
        };
        recorded.accounts = read(&recorded.placed(&fixture["accounts"]));
        let mirror: Option<Mirroring> = read(&info["mirror"]);
        let programs = |at: usize| -> Vec<String> {
            read(&recorded.placed(&fixture["programs"][at]["programs"]))
        };
        let state = mirror.map(|one| one.state_paths).unwrap_or_default();
        recorded.own = Own {
            state: placed(&state, &recorded.machine).unwrap(),
            programs: placed(&programs(0), &recorded.machine).unwrap(),
            anywhere: placed(&programs(1), &recorded.machine).unwrap(),
        };
        recorded
    }

    /// The names of a record as the paths they are here.
    fn placed(&self, said: &Value) -> Value {
        each(said, &|said| {
            let named = self.names.iter();
            named.fold(said.to_owned(), |said, (path, name)| {
                said.replace(name, path)
            })
        })
    }

    /// The paths of here as the names a record has for them.
    fn named(&self, said: &Value) -> Value {
        each(said, &|said| {
            let named = self.names.iter();
            named.fold(said.to_owned(), |said, (path, name)| {
                said.replace(path, name)
            })
        })
    }

    fn composed(&self, case: &Case, asked: &Asked) -> Result<Value, Fault> {
        let place = case.place;
        let at = match place {
            Place::Here => self.root.join("work"),
            Place::Mirror => self.root.join("mirror"),
            Place::There | Place::Apart => PathBuf::from("/srv/project"),
        };
        let permission: Permission = read(&case.permission);
        let account = self.accounts[&case.account].as_ref();
        let own: Environment = std::env::vars().collect();
        let env = environment(own.clone(), &self.profile, account, &BTreeMap::new());
        let rules = rules(&permission)?;
        let held = Held {
            profile: &self.profile,
            account,
            places: &crate::places::Places::resolve().unwrap(),
            accounts: &self.root.join("home/.local/share/hmz/providers"),
            rules: &rules,
            online: permission.network,
            place,
            at,
            skills: &[self.root.join("skills/note")],
            kept: Some(self.root.join("epic/sessions").join(&self.profile.name)),
            memory: None,
            rooms: &self.rooms,
            anchor: Some(&self.root.join("bin/coganchor")),
            machine: &self.machine,
            env: &env,
            signed: &env,
            placed: &BTreeMap::new(),
        };
        let installed = found(&self.profile.name, env.get("PATH").map(String::as_str));
        let made = Made {
            own: &self.own,
            cli: installed.as_ref(),
        };
        let fence = held.settles(made, &asked.needs, installed.as_ref(), asked.native)?;
        let far = match place {
            Place::Here => Far::default(),
            _ => Far {
                target: "ssh://box".to_owned(),
                workspace: Some("/srv/project".to_owned()),
                shadow: (place == Place::Mirror).then(|| held.at.to_str().unwrap().to_owned()),
                harness: (place == Place::Apart).then(|| "ssh://third".to_owned()),
                ..Far::default()
            },
        };
        let beside = Beside {
            fence,
            answered: &asked.answered,
            home: None,
            cwd: "/srv/project",
        };
        let wrapped = held.wraps(beside, &far, made, "auto")?;
        let afar = (place == Place::There).then(|| Afar {
            target: far.target.clone(),
            home: "/home/there".to_owned(),
            kept: held.kept.clone().unwrap(),
            conversation: None,
        });
        let wrapped = self.attended(wrapped, afar)?;
        let set = env
            .iter()
            .filter(|(name, value)| own.get(*name) != Some(value));
        let unset = own.keys().filter(|name| !env.contains_key(*name));
        Ok(json!({
            "set": set.collect::<BTreeMap<_, _>>(),
            "unset": unset.collect::<Vec<_>>(),
            "fence": wrapped.fence,
            "cred": wrapped.cred,
            "cog": Some(wrapped.cog).filter(|one| !one.is_empty()),
        }))
    }

    /// The same once somebody answers and copies for it, as every program of a session is started.
    fn attended(&self, wrapped: Wrapped, afar: Option<Afar>) -> Result<Wrapped, Fault> {
        let mut taking = Taking {
            cog: wrapped.cog,
            fence: wrapped.fence,
            cred: wrapped.cred,
            home: wrapped.home,
            ..Taking::default()
        };
        let side = Side::in_turn();
        *lock(&side.afar) = afar;
        let route: Arc<dyn Route> = Arc::new(side);
        let profile = Arc::new(self.profile.clone());
        let runtime = tokio::runtime::Builder::new_current_thread();
        let runtime = { runtime }.enable_all().build().unwrap();
        runtime.block_on(attended(&route, &profile, &mut taking))?;
        assert!(taking.callbacks.is_some() && taking.clis == ["ask"]);
        assert_eq!(
            taking.preload,
            self.profile.preloads.clone().filter(|one| !one.is_empty())
        );
        if let Some(told) = taking.cog.get_mut("tell") {
            let machine = self.root.join("run/hmz/told");
            assert!(
                Path::new(told.as_str().unwrap()).starts_with(machine),
                "{told}"
            );
            *told = "{told}".into();
        }
        Ok(Wrapped {
            cog: taking.cog,
            fence: taking.fence,
            cred: taking.cred,
            home: taking.home,
        })
    }
}

/// What a driver asks beside the program: what its engine recorded that only it knows.
struct Asked {
    needs: Needs,
    native: bool,
    answered: Vec<(String, String)>,
}

impl Recorded {
    fn asked(&self, said: &Value) -> Asked {
        let needs = self.placed(&said["needs"]);
        let native = needs["native"] == true;
        let mut answered: Vec<(String, String)> = match &said["cred"]["keep"] {
            Value::Null => Vec::new(),
            kept => read(kept),
        };
        let redirected = said["cog"]["redirect"].as_array().into_iter().flatten();
        let redirected = redirected.map(|one| one.as_str().unwrap().split_once('=').unwrap());
        answered.extend(redirected.map(|(from, to)| (from.to_owned(), to.to_owned())));
        // Those of the account and of the home are the owner's and the controller's to say.
        answered.retain(|(from, to)| to.starts_with(KEPT) && !from.starts_with("{home}"));
        Asked {
            needs: match native || needs.is_null() {
                true => Needs::default(),
                false => read(&needs),
            },
            native,
            answered: read(&self.placed(&json!(answered))),
        }
    }
}

/// Where the conversations of a run are kept.
const KEPT: &str = "{root}/epic/sessions/";

fn each(said: &Value, does: &dyn Fn(&str) -> String) -> Value {
    match said {
        Value::String(said) => Value::String(does(said)),
        Value::Array(all) => all.iter().map(|one| each(one, does)).collect(),
        Value::Object(all) => {
            let all = all.iter().map(|(name, one)| (does(name), each(one, does)));
            Value::Object(all.collect::<Map<_, _>>())
        }
        said => said.clone(),
    }
}

/// One case, by the words it is recorded under.
struct Case {
    name: String,
    permission: Value,
    place: Place,
    account: String,
}

/// The permissions by their names, as `PERMISSIONS` of the recorder has them.
fn permission(name: &str) -> Value {
    let (name, network) = match name.strip_suffix(" offline") {
        Some(name) => (name, false),
        None => (name, name != "nothing else"),
    };
    let (preset, granular) = match name {
        "workspace-write carved" => (
            "workspace-write",
            json!([
                ["~/.ssh", "none"],
                ["./.env", "none"],
                ["./vendor", "read"],
                ["~/notes", "write"]
            ]),
        ),
        "nothing else" => ("read-only", json!([["/", "none"], [".", "write"]])),
        "home" => ("read-only", json!([["~", "write"]])),
        preset => (preset, json!([])),
    };
    let granular = granular.as_array().unwrap().iter();
    let granular: Vec<_> = granular
        .map(|one| json!({"path": one[0], "access": one[1]}))
        .collect();
    json!({"preset": preset, "network": network, "granular": granular})
}

impl Case {
    fn of(name: &str) -> Self {
        let words: Vec<_> = name.split(" | ").collect();
        let place = match words[1] {
            "here" => Place::Here,
            "mirror" => Place::Mirror,
            "there" => Place::There,
            _ => Place::Apart,
        };
        Self {
            name: name.to_owned(),
            permission: permission(words[0]),
            place,
            account: words[2].to_owned(),
        }
    }
}

/// What a program was started with part by part, each thing of a part by itself.
fn parts(said: &Value) -> Parts {
    let mut parts = Parts::new();
    let mut adds = |of: String, one: &Value| {
        let all = match one {
            Value::Null => return,
            Value::Array(all) => all.clone(),
            one => vec![one.clone()],
        };
        let all = all.iter().map(|one| match one {
            Value::String(said) => said.clone(),
            one => one.to_string(),
        });
        // An empty text is nothing said.
        let all = all.filter(|one| !one.is_empty());
        parts.entry(of).or_default().extend(all);
    };
    let named = |of: &str| said[of].as_object().into_iter().flatten();
    for (name, one) in fence_of(said).as_object().into_iter().flatten() {
        adds(format!("fence.{name}"), one);
    }
    for (name, one) in named("cred") {
        adds(format!("cred.{name}"), one);
    }
    for (name, one) in named("cog").filter(|one| one.0 != "fence") {
        adds(format!("cog.{name}"), one);
    }
    for (name, one) in named("set") {
        adds(
            "set".to_owned(),
            &json!(format!("{name}={}", one.as_str().unwrap())),
        );
    }
    adds("unset".to_owned(), &said["unset"]);
    parts.retain(|_, all| !all.is_empty());
    parts
}

/// The fence of a program, wherever it is said: beside its words, or to who runs it elsewhere.
fn fence_of(said: &Value) -> Value {
    match (&said["fence"]["policy"], &said["cog"]["fence"]) {
        (Value::Null, Value::String(said)) => serde_json::from_str(said).unwrap(),
        (Value::Null, one) | (one, _) => one.clone(),
    }
}

/// Where something may be reached by one of these and not by the other: at each path that either
/// names, just beneath it, and in a few places that neither may have.
fn widened(was: &Fence, now: &Fence) -> Vec<String> {
    let mut paths: BTreeSet<String> = ["/", "/somewhere/else", "{root}/home/other", "/etc/shadow"]
        .map(str::to_owned)
        .into();
    for fence in [was, now] {
        let all = [&fence.read, &fence.write, &fence.keep, &fence.deny];
        for one in all.into_iter().flatten().chain([&fence.tmp]) {
            paths.insert(one.clone());
            paths.insert(format!("{}/beneath/it", one.trim_end_matches('/')));
        }
    }
    let rank = |one: Access| match one {
        Access::None => 0,
        Access::Read => 1,
        Access::Write => 2,
    };
    let level = |fence: &Fence, at: &str| {
        let is_scratch = !fence.tmp.is_empty() && Path::new(at).starts_with(&fence.tmp);
        if is_scratch { 2 } else { rank(fence.level(at)) }
    };
    let wider = |at: &String| level(now, at) > level(was, at);
    let mut wider: Vec<_> = paths.into_iter().filter(wider).collect();
    if now.online && !was.online {
        wider.push("the network".to_owned());
    }
    let hosts = now.hosts.iter().filter(|one| !was.hosts.contains(one));
    wider.extend(hosts.map(|one| format!("the host {one}")));
    let ports = now.listen.iter().filter(|one| !was.listen.contains(one));
    wider.extend(ports.map(|one| format!("the port {one}")));
    wider
}

/// Every difference of a driver's that is none of these, and which of them there were.
pub fn compared(fixture: &Path, root: &Path, listed: &[Difference]) -> Value {
    let driver = fixture.file_stem().unwrap().to_str().unwrap().to_owned();
    let fixture = world::read(fixture);
    let recorded = Recorded::of(&fixture, root);
    let shared = fixture["shared"].as_array().unwrap();
    let mut met = BTreeSet::new();
    let mut wrong = Vec::new();
    let cases = fixture["cases"].as_object().unwrap();
    for (name, said) in cases {
        let said = whole(said, shared, 2);
        let case = Case::of(name);
        let was = &said["refused"];
        // What a driver itself refuses never comes here.
        if was["by"] == "driver" {
            continue;
        }
        let now = match recorded.composed(&case, &recorded.asked(&said)) {
            Ok(now) => recorded.named(&now),
            Err(why) => json!({"refused": why.to_string()}),
        };
        let is_refused = |one: &Value| one["refused"].is_string() || one["refused"].is_object();
        if is_refused(&said) || is_refused(&now) {
            if is_refused(&said) != is_refused(&now) {
                wrong.push(format!("{}: {was} became {}", case.name, now["refused"]));
            }
            continue;
        }
        match (&fence_of(&said), &fence_of(&now)) {
            (Value::Null, _) => {}
            (_, Value::Null) => wrong.push(format!("{}: is held by nothing", case.name)),
            (was, now) => {
                let (was, now): (Fence, Fence) = (read(was), read(now));
                let wider = widened(&was, &now).into_iter();
                wrong.extend(wider.map(|one| format!("{}: reaches {one}", case.name)));
            }
        }
        let (was, now) = (parts(&said), parts(&now));
        let mut differs = |of: &str, one: &str, is_with: bool| {
            let is_it = |known: &&Difference| {
                let globs = if is_with { &known.with } else { &known.without };
                let words: Vec<_> = case.name.split(" | ").collect();
                known.of == of
                    && globs.iter().any(|glob| globbed(one, glob))
                    && (known.drivers.is_empty() || known.drivers.contains(&driver))
                    && (known.places.is_empty() || known.places.iter().any(|at| at == words[1]))
            };
            match listed.iter().position(|known| is_it(&known)) {
                Some(at) => drop(met.insert(at)),
                None => {
                    let how = if is_with { "with" } else { "without" };
                    wrong.push(format!("{}: {of} {how} {one}", case.name));
                }
            }
        };
        let names: BTreeSet<_> = was.keys().chain(now.keys()).collect();
        let nothing = BTreeSet::new();
        for of in names {
            let (was, now) = (
                was.get(of).unwrap_or(&nothing),
                now.get(of).unwrap_or(&nothing),
            );
            was.difference(now).for_each(|one| differs(of, one, false));
            now.difference(was).for_each(|one| differs(of, one, true));
        }
    }
    json!({"cases": cases.len(), "met": met, "wrong": wrong})
}

/// A case with what it shares with others put back into it.
fn whole(said: &Value, shared: &[Value], deep: usize) -> Value {
    match said {
        Value::Object(all) if deep > 0 || !all.is_empty() => {
            let all = all.iter().map(|(name, one)| {
                let one = match one {
                    Value::Object(_) => whole(one, shared, deep.saturating_sub(1)),
                    one => shared[usize::try_from(one.as_u64().unwrap()).unwrap()].clone(),
                };
                (name.clone(), one)
            });
            Value::Object(all.collect())
        }
        said => said.clone(),
    }
}
