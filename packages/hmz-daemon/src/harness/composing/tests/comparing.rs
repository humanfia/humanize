//! One recorded case composed here, and how the two differ.

use std::collections::{BTreeMap, BTreeSet};
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use serde::Deserialize;
use serde_json::{Map, Value, json};
use tokio::runtime::Runtime;

use super::world;
use crate::coganchor::fake::Does;
use crate::harness::composing::fence::{Fence, Machine};
use crate::harness::composing::session::{Composer, Opened};
use crate::harness::composing::wrapping::Far;
use crate::harness::composing::{Environment, Place};
use crate::harness::placing::{Found, Put};
use crate::harness::process::{Afar, Route};
use crate::harness::programs::MARK;
use crate::harness::tests::callbacks::Side;
use crate::harness::tests::programs::{Pair, Takes};
use crate::places::Places;
use crate::seam::agent::Skill;
use crate::session::lock;
use crate::wire::Fault;
use crate::wire::harness::{Access, Account, Profile};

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
    /// What else the session was opened with. None for whatever that is, or nothing.
    #[serde(default)]
    variants: Vec<String>,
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

/// The machine of the work of a session elsewhere, and a third one.
const BOX: &str = "ssh://box";
const THIRD: &str = "ssh://third";
/// Where that work is there.
const WORKSPACE: &str = "/srv/project";

/// A driver, as it was recorded and as its sessions are opened here.
struct Recorded {
    id: String,
    /// What it says of its harness, with the state and the programs of that.
    about: Value,
    profile: Arc<Profile>,
    accounts: BTreeMap<String, Option<Account>>,
    root: PathBuf,
    /// The driver and its owner, with what they run on: a session of theirs for each case.
    pair: Pair,
    runtime: Runtime,
}

fn read<T: for<'de> Deserialize<'de>>(said: &Value) -> T {
    serde_json::from_value(said.clone()).unwrap()
}

fn said(at: &Path) -> String {
    at.to_str().unwrap().to_owned()
}

/// What has names for the paths of one session.
struct Names(Vec<(String, &'static str)>);

impl Names {
    fn of(all: Vec<(String, &'static str)>) -> Self {
        let mut all = all;
        all.sort_by_key(|one| std::cmp::Reverse(one.0.len()));
        Self(all)
    }

    /// The names of a record as the paths they are here.
    fn placed(&self, said: &Value) -> Value {
        each(said, &|said| {
            let named = self.0.iter();
            named.fold(said.to_owned(), |said, (path, name)| {
                said.replace(name, path)
            })
        })
    }

    /// The paths of here as the names a record has for them.
    fn named(&self, said: &Value) -> Value {
        each(said, &|said| {
            let named = self.0.iter();
            named.fold(said.to_owned(), |said, (path, name)| {
                said.replace(path, name)
            })
        })
    }
}

impl Recorded {
    fn of(id: &str, fixture: &Value, root: &Path) -> Self {
        let names = Names::of(vec![(said(root), "{root}")]);
        let info = names.placed(&fixture["info"]);
        let mut about = info["profile"].clone();
        about["mirror"] = info["mirror"].clone();
        about["beside"] = names.placed(&fixture["programs"]);
        // As the daemon makes it, whatever this user's umask.
        let machine = root.join("run/hmz");
        std::fs::create_dir_all(&machine).unwrap();
        let own = std::fs::Permissions::from_mode(0o700);
        std::fs::set_permissions(&machine, own).unwrap();
        // Written by whoever recorded it too.
        let settings = root.join("home/.config/hmz/settings.toml");
        std::fs::create_dir_all(settings.parent().unwrap()).unwrap();
        // With what a person who added this harness's CLI would declare of it.
        let state = said(&root.join("data/my-agent"));
        let declared = format!("[clis.{id}]\ncommand = [\"my-agent\"]\nstate = [{state:?}]\n");
        std::fs::write(settings, format!("[sandbox]\nnative = []\n{declared}")).unwrap();
        let runtime = tokio::runtime::Builder::new_current_thread();
        let runtime = { runtime }.enable_all().build().unwrap();
        let echoes = |_: &_| Does::Echoes;
        let greets = || Pair::of(about.clone(), Some(true), Takes::AtOnce, echoes);
        let pair = runtime.block_on(async { greets() });
        Self {
            id: id.to_owned(),
            profile: Arc::new(read(&info["profile"])),
            about,
            pair,
            runtime,
            accounts: read(&names.placed(&fixture["accounts"])),
            root: root.to_owned(),
        }
    }

    fn at(&self, name: &str) -> String {
        said(&self.root.join(name))
    }

    fn placement(&self, case: &Case) -> Value {
        let on = |target: &str, workspace: &str| {
            json!({
                "driver": "ssh", "provider": "box", "workdir": workspace,
                "anchor": {"target": target, "workspace": workspace},
            })
        };
        let here = |workdir: &str| json!({"driver": "local", "provider": "", "workdir": workdir, "anchor": null});
        let cli = match case.place {
            Place::Here => return here(&self.at(case.work())),
            Place::Mirror => Some(here("/")),
            Place::There => None,
            Place::Apart => Some(on(THIRD, "/srv")),
        };
        let mut placed = on(BOX, WORKSPACE);
        placed["anchor"]["shadow"] = self.at("mirror").into();
        placed["harness"] = json!({"kind": "env"});
        if let Some(cli) = cli {
            placed["harness"]["on"] = cli;
        }
        placed
    }

    /// Where such a session is put, as its placement says.
    fn put(&self, place: Place) -> Put {
        if place == Place::Here {
            return Put {
                place,
                far: Far::default(),
                found: None,
                is_left: false,
            };
        }
        Put {
            place,
            far: Far {
                target: BOX.to_owned(),
                workspace: Some(WORKSPACE.to_owned()),
                shadow: (place == Place::Mirror).then(|| self.at("mirror")),
                harness: (place == Place::Apart).then(|| THIRD.to_owned()),
                ..Far::default()
            },
            found: match place {
                Place::There => Some("/home/there"),
                Place::Apart => Some("/home/third"),
                _ => None,
            }
            .map(|home| Found {
                home: home.to_owned(),
                moved: String::new(),
            }),
            is_left: false,
        }
    }

    fn opens(&self, case: &Case) -> Result<Arc<Composer>, Fault> {
        let native: &[&str] = if case.native { &[&self.id] } else { &[] };
        let mut account = self.accounts[&case.account].clone();
        if let (Some(account), "arguments") = (&mut account, &*case.variant) {
            account.args = Some(ADDED.map(str::to_owned).to_vec());
        }
        if let (Some(account), "cloud") = (&mut account, &*case.variant) {
            account.env = read(&if self.id == "omp" {
                json!({
                    "CLAUDE_CODE_USE_FOUNDRY": "1",
                    "ANTHROPIC_FOUNDRY_RESOURCE": "a-resource",
                })
            } else {
                json!({ "CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "eu-west-1" })
            });
        }
        let skill = match &*case.variant {
            "linked skill" => "flow/skills/linked",
            "skill led out" => "flow/skills/out",
            _ => "skills/note",
        };
        let kept = self.root.join("epic/sessions").join(&self.profile.name);
        let is_added = case.is_added();
        Composer::new(Opened {
            places: &Places::resolve().unwrap(),
            settings: &json!({ "sandbox": { "native": native } }),
            profile: self.profile.clone(),
            harness: self.id.clone(),
            program: match is_added {
                true => self.at("data/my-agent/bin/my-agent"),
                false => self.profile.name.clone(),
            },
            is_added,
            account,
            placement: read(&self.placement(case)),
            permission: read(&self.permission(case)),
            skills: vec![Skill {
                name: "note".to_owned(),
                at: self.at(skill).into(),
                root: Path::new(&self.at(skill))
                    .ancestors()
                    .nth(2)
                    .unwrap()
                    .into(),
            }],
            kept: (case.variant != "not kept").then_some(kept),
            memory: (case.variant == "memory").then(|| self.root.join("memory")),
            sandbox: "auto".to_owned(),
            put: self.put(case.place),
            answers: true,
            machine: Machine::of(case.variant == "root"),
            machines: Arc::default(),
        })
        .map(Arc::new)
    }

    /// The permission of a case: one of every driver's, or of what the CLI of this one keeps.
    fn permission(&self, case: &Case) -> Value {
        if case.variant == "declared state, home written" {
            let granular = json!([{"path": "~", "access": "write"}]);
            let preset = "workspace-write";
            return json!({"preset": preset, "network": false, "granular": granular});
        }
        if case.variant != "state denied" {
            return case.permission.clone();
        }
        let own = Path::new(&self.profile.home_dir);
        let held = self.root.join("home").join(own).join("held");
        std::fs::create_dir_all(&held).unwrap();
        std::fs::write(held.join("one"), "one").unwrap();
        let first = self.profile.rewrites.iter().flatten().next();
        let kept = std::iter::once("held").chain(first.map(String::as_str));
        let kept = kept
            .map(|one| json!({"path": format!("~/{}", said(&own.join(one))), "access": "none"}));
        json!({"preset": "workspace-write", "network": true, "granular": kept.collect::<Vec<_>>()})
    }

    /// What its driver has to ask for that its owner does not serve by itself: what its engine
    /// answered of the run's, but for what its harness says that it keeps of its conversations.
    fn asks(&self, said: &Value) -> Vec<(String, String)> {
        let mut answered: Vec<(String, String)> = match &said["cred"]["keep"] {
            Value::Null => Vec::new(),
            kept => read(kept),
        };
        let redirected = said["cog"]["redirect"].as_array().into_iter().flatten();
        let redirected = redirected.map(|one| one.as_str().unwrap().split_once('=').unwrap());
        answered.extend(redirected.map(|(from, to)| (from.to_owned(), to.to_owned())));
        let own = format!("{{root}}/epic/sessions/{}/", self.profile.name);
        let is_served = |name: &str| {
            self.profile
                .sessions
                .iter()
                .flatten()
                .any(|one| one == name)
        };
        // One of its home is said by whoever builds that.
        answered.retain(|(from, to)| {
            let name = to.strip_prefix(&own);
            name.is_some_and(|name| !is_served(name)) && !from.starts_with("{home}")
        });
        answered
    }

    /// Has the CLI be started for a session of a case, as its driver would ask for it, and says
    /// what the controller was asked to start and who holds it; or by what kind it was refused.
    fn started(&self, case: &Case, recorded: &Value) -> Result<Value, String> {
        self.runtime.block_on(self.starts(case, recorded))
    }

    async fn starts(&self, case: &Case, recorded: &Value) -> Result<Value, String> {
        let kind = |why: Fault| why.kind().to_owned();
        let composer = self.opens(case).map_err(kind)?;
        let rooms = composer.rooms();
        let mut names = vec![
            (said(rooms.given.parent().unwrap()), "{homes}"),
            (said(&rooms.scratch), "{scratch}"),
            (said(&self.root), "{root}"),
        ];
        let side = Side::in_turn();
        *lock(&side.afar) = composer
            .runs
            .kept
            .as_ref()
            .filter(|_| case.place == Place::There)
            .map(|kept| Afar {
                target: BOX.to_owned(),
                home: "/home/there".to_owned(),
                kept: PathBuf::from(kept),
                conversation: None,
            });
        assert!(side.composed.set(composer.clone()).is_ok());
        let side: Arc<dyn Route> = Arc::new(side);
        let (pair, session) = (&self.pair, &case.name);
        pair.owning.routes.holds(session, Arc::downgrade(&side));

        let placing = Names::of(names.clone());
        let native = recorded["needs"]["native"] == true;
        // What its driver says of the home alone, which the record of its engine has nothing of.
        let mut own: Vec<Value> = Vec::new();
        let mut asked = json!({
            "session_id": session, "argv": placing.placed(&self.said(case, recorded)),
            "native": native,
            "answered": placing.placed(&match &recorded["answered"] {
                Value::Null => json!(self.asks(recorded)),
                answered => answered.clone(),
            }),
        });
        if !native && !recorded["needs"].is_null() {
            asked["needs"] = placing.placed(&recorded["needs"]);
        }
        if !home_of(recorded).is_null() {
            let home = pair
                .asks("home.open", json!({ "session_id": session }))
                .await?;
            asked["home"] = home["home"].clone();
            if let Some(at) = home["at"].as_str() {
                let named = asked["answered"].as_array().into_iter().flatten();
                let named = named.filter(|one| one[0].as_str().unwrap().starts_with("{home}"));
                let names = Names::of(vec![(at.to_owned(), "{home}")]);
                own = named.map(|one| names.placed(one)).collect();
                asked["answered"] = names.placed(&asked["answered"]);
            }
        }
        let answer = pair.asks("process.start", asked).await?;
        let calls = pair.far.calls().into_iter().rev();
        let turn = { calls }.find(|one| one.0 == "turns.start").unwrap().1;
        assert!(turn["callbacks"].is_string() && turn["clis"] == json!(["ask"]));
        // Where it is started, which no record has: in the directory of the work, where that is of
        // the machine that the controller is on.
        let at = (case.place == Place::Here).then(|| self.at(case.work()));
        assert_eq!(turn["cwd"].as_str(), at.as_deref(), "{session}");
        assert_eq!(turn["tty"], false, "{session}");
        let all = turn.as_object().unwrap().iter();
        let unknown = all.filter(|(name, one)| !TOLD.contains(&name.as_str()) && !one.is_null());
        assert_eq!(
            unknown.count(),
            0,
            "{session}: more is told than is compared"
        );
        let preload = self.profile.preloads.clone().filter(|one| !one.is_empty());
        assert_eq!(turn["preload"].as_str(), preload.as_deref());

        let mut started = turn.clone();
        for pair in &own {
            assert!(
                takes(&mut started, pair),
                "{session}: {pair} is not answered"
            );
        }
        if let Some(told) = started["cog"]["tell"].as_str().map(PathBuf::from) {
            let within = self.root.join("run/hmz/told");
            assert!(told.starts_with(within), "{}", told.display());
            names.push((said(&told), "{told}"));
        }
        if let Value::String(home) = &started["cog"]["home"] {
            started["cog"]["home"] = serde_json::from_str(home).unwrap();
        }
        if let Some(home) = home_of(&started)["at"].as_str() {
            names.push((home.to_owned(), "{home}"));
        }
        let own: Environment = std::env::vars().collect();
        let mut env: Environment = read(&started["env"]);
        env.remove(MARK);
        let set = env
            .iter()
            .filter(|(name, value)| own.get(*name) != Some(value));
        let unset = own.keys().filter(|name| !env.contains_key(*name));
        let started = json!({
            "argv": self.words(case, &started["argv"]),
            "set": set.collect::<BTreeMap<_, _>>(),
            "unset": unset.collect::<Vec<_>>(),
            "fence": started["fence"],
            "cred": started["cred"],
            "cog": Some(&started["cog"]).filter(|one| **one != json!({})),
            "home": started["home"],
            "holder": answer["holder"]["kind"],
        });
        Ok(Names::of(names).named(&started))
    }

    /// The words its driver says, which are all but those that its account adds.
    fn said(&self, case: &Case, recorded: &Value) -> Value {
        let mut argv: Vec<String> = match &recorded["argv"] {
            Value::Null => vec![self.profile.name.clone(), "--said".to_owned()],
            argv => read(argv),
        };
        if case.variant == "arguments" {
            argv.retain(|one| !ADDED.contains(&one.as_str()));
        }
        json!(argv)
    }

    /// The words of a program, its own as a command: which on this machine is where the CLI is.
    fn words(&self, case: &Case, argv: &Value) -> Value {
        let mut argv: Vec<String> = read(argv);
        // One that a person added is asked for by where it is.
        if case.place.is_here() && !case.is_added() {
            let is = Path::new(&argv[0]).canonicalize().unwrap();
            let found = &self.about["beside"][0]["program"];
            assert_eq!(Some(said(&is).as_str()), found.as_str());
            argv[0] = self.profile.name.clone();
        }
        json!(argv)
    }

    /// Checks what is answered on the machine of the CLI, of a session whose work is on another:
    /// the state that its driver names and the CLI's own home, and where that is this machine its
    /// programs, all of them and nothing else. Says what is not so.
    fn local(&self, place: Place, now: &Value) -> Vec<String> {
        let home = match place {
            Place::Apart => "/home/third".to_owned(),
            _ => said(&self.root.join("home")),
        };
        let placed = |all: &Value| -> Vec<String> {
            let all = all.as_array().into_iter().flatten();
            let all = all.map(|one| one.as_str().unwrap().to_owned());
            all.map(|one| match one.strip_prefix('~') {
                Some(rest) => format!("{home}{rest}"),
                None => one,
            })
            .collect()
        };
        let names = Names::of(vec![(said(&self.root), "{root}")]);
        let mut state = placed(&self.about["mirror"]["state_paths"]);
        let mut runs = state.clone();
        if place == Place::Apart && !self.profile.home_dir.is_empty() {
            // What an account moves it to is not given to a CLI there.
            let own = format!("{home}/{}", self.profile.home_dir);
            if !state.contains(&own) {
                state.push(own);
            }
            runs.clone_from(&state);
        } else {
            runs.extend(placed(&self.about["beside"][0]["programs"]));
        }
        let wants = [("local-path", state), ("local-exec", runs)];
        let mut wrong = Vec::new();
        for (name, want) in wants {
            let has: Vec<String> = read(&match &now["cog"][name] {
                Value::Null => json!([]),
                all => names.placed(all),
            });
            // Without a driver that says so, it has none.
            if has != want && !(self.about["mirror"].is_null() && has.is_empty()) {
                wrong.push(format!("cog.{name} is not what the driver names: {has:?}"));
            }
        }
        wrong
    }
}

/// All that a turn is told by: each is compared with the record, or looked at as it is started.
const TOLD: [&str; 11] = [
    "argv",
    "cwd",
    "env",
    "fence",
    "cred",
    "cog",
    "home",
    "callbacks",
    "clis",
    "preload",
    "tty",
];

/// The words that the account of a case adds.
const ADDED: [&str; 2] = ["--extra", "of the account"];

/// The home a program is started in, wherever it is said.
fn home_of(said: &Value) -> &Value {
    match &said["cog"]["home"] {
        Value::Null => &said["home"],
        home => home,
    }
}

/// Takes what is answered of a path out of what a program is started with, where it is there.
fn takes(started: &mut Value, pair: &Value) -> bool {
    let joined = || {
        Some(json!(format!(
            "{}={}",
            pair[0].as_str()?,
            pair[1].as_str()?
        )))
    };
    for (under, name, one) in [
        ("cred", "keep", Some(pair.clone())),
        ("cog", "redirect", joined()),
    ] {
        let Some(all) = started[under][name].as_array_mut() else {
            continue;
        };
        if let Some(at) = all.iter().position(|had| Some(had) == one.as_ref()) {
            all.remove(at);
            return true;
        }
    }
    false
}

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
    /// Whether the CLI's own sandbox was chosen to hold it.
    native: bool,
    /// What else of it is not as in any, "" for nothing.
    variant: String,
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
    /// Whether its CLI is one that a person added and declared the state of.
    fn is_added(&self) -> bool {
        self.variant.starts_with("declared state")
    }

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
            native: words[3] == "native",
            variant: words.get(4).copied().unwrap_or_default().to_owned(),
        }
    }

    /// The word of its name at a place.
    fn word(&self, at: usize) -> &str {
        self.name.split(" | ").nth(at).unwrap_or_default()
    }

    /// The directory it works in, of this machine.
    fn work(&self) -> &str {
        match self.variant == "in the home" {
            true => "home/project",
            false => "work",
        }
    }
}

/// What a program was started with part by part, each thing of a part by itself.
fn parts(said: &Value, place: Place) -> Parts {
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
        match name.as_str() {
            // The last rule that holds a path decides it where the fence is drawn anew.
            "drawn" => adds("fence.drawn".to_owned(), &one.to_string().into()),
            name => adds(format!("fence.{name}"), one),
        }
    }
    adds("fence.sandbox".to_owned(), &said["fence"]["sandbox"]);
    for (name, one) in home_of(said).as_object().into_iter().flatten() {
        match (name.as_str(), one) {
            // Named anew for each.
            ("at", _) => {}
            (name, Value::Object(all)) => {
                let all = all.iter().map(|(name, one)| json!(format!("{name}={one}")));
                adds(format!("home.{name}"), &all.collect());
            }
            (name, one) => adds(format!("home.{name}"), one),
        }
    }
    // In their order, each as often as it is there.
    adds("argv".to_owned(), &said["argv"].to_string().into());
    adds("holder".to_owned(), &said["holder"]);
    for (name, one) in named("cred") {
        adds(format!("cred.{name}"), one);
    }
    let mut elsewhere = vec!["fence", "home"];
    // Those of a CLI whose work is on another machine are what its driver names, whatever the
    // engine said.
    elsewhere.extend(
        ["local-path", "local-exec"]
            .iter()
            .filter(|_| matches!(place, Place::Mirror | Place::Apart)),
    );
    for (name, one) in named("cog").filter(|one| !elsewhere.contains(&one.0.as_str())) {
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

/// What one case differs in: each as the part it is of, what it is, and whether it is of here.
#[derive(Default)]
struct Compared {
    differs: Vec<(String, String, bool)>,
    /// What no list may name.
    wrong: Vec<String>,
}

fn case_compared(recorded: &Recorded, case: &Case, said: &Value) -> Compared {
    let mut found = Compared::default();
    let mut differs =
        |of: &str, one: &str, is_with| found.differs.push((of.to_owned(), one.to_owned(), is_with));
    let was = said["refused"]["kind"].as_str();
    let now = match (was, recorded.started(case, said)) {
        (None, Ok(now)) => now,
        (was, now) => {
            let now = now.err();
            if was != now.as_deref() {
                was.iter().for_each(|one| differs("refused", one, false));
                now.iter().for_each(|one| differs("refused", one, true));
            }
            if now.is_none() {
                found.wrong.push("is refused no more".to_owned());
            }
            return found;
        }
    };
    let (was, is) = (parts(said, case.place), parts(&now, case.place));
    let names: BTreeSet<_> = was.keys().chain(is.keys()).collect();
    let nothing = BTreeSet::new();
    for of in names {
        let (was, is) = (
            was.get(of).unwrap_or(&nothing),
            is.get(of).unwrap_or(&nothing),
        );
        was.difference(is).for_each(|one| differs(of, one, false));
        is.difference(was).for_each(|one| differs(of, one, true));
    }
    match (&fence_of(said), &fence_of(&now)) {
        (Value::Null, _) => {}
        (_, Value::Null) => found.wrong.push("is held by nothing".to_owned()),
        (was, is) => {
            let wider = widened(&read(was), &read(is)).into_iter();
            found
                .wrong
                .extend(wider.map(|one| format!("reaches {one}")));
        }
    }
    if matches!(case.place, Place::Mirror | Place::Apart) {
        found.wrong.extend(recorded.local(case.place, &now));
    }
    found
}

/// Every difference of a driver's that is none of these, and which of them there were.
pub fn compared(fixture: &Path, root: &Path, listed: &[Difference]) -> Value {
    let driver = fixture.file_stem().unwrap().to_str().unwrap().to_owned();
    let fixture = world::read(fixture);
    let recorded = Recorded::of(&driver, &fixture, root);
    let shared = fixture["shared"].as_array().unwrap();
    let mut met = BTreeSet::new();
    let mut wrong = Vec::new();
    let cases = fixture["cases"].as_object().unwrap();
    let mut all: Vec<_> = cases.iter().map(|one| (Case::of(one.0), one.1)).collect();
    // What the last are of is made in the CLI's own home, as whoever recorded them did.
    all.sort_by_key(|one| one.0.variant == "state denied");
    for (case, said) in all {
        let said = whole(said, shared, 2);
        // What a driver itself refuses never comes here.
        if said["refused"]["by"] == "driver" {
            continue;
        }
        let mut sides = BTreeMap::<usize, BTreeSet<bool>>::new();
        let found = case_compared(&recorded, &case, &said);
        let found_wrong = found.wrong.into_iter();
        wrong.extend(found_wrong.map(|one| format!("{}: {one}", case.name)));
        for (of, one, is_with) in found.differs {
            let is_it = |known: &Difference| {
                let globs = if is_with { &known.with } else { &known.without };
                let is_of = |all: &[String], one: &str| {
                    all.is_empty() || all.iter().any(|known| known == one)
                };
                known.of == of
                    && globs.iter().any(|glob| globbed(&one, glob))
                    && is_of(&known.drivers, &driver)
                    && is_of(&known.places, case.word(1))
                    && is_of(&known.variants, &case.variant)
            };
            match listed.iter().position(is_it) {
                Some(at) => {
                    met.insert(at);
                    sides.entry(at).or_default().insert(is_with);
                }
                None => {
                    let how = if is_with { "with" } else { "without" };
                    wrong.push(format!("{}: {of} {how} {one}", case.name));
                }
            }
        }
        // Of one thing in the place of another, neither is there alone.
        for (at, sides) in sides {
            let known = &listed[at];
            if sides.len() < 2 && !known.with.is_empty() && !known.without.is_empty() {
                wrong.push(format!("{}: {} is listed of both", case.name, known.of));
            }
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
