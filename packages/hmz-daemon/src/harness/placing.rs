//! Where the CLI of a session runs, by where its work is and where it was asked to run: decided
//! here, before any program of the session.

use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde_json::{Map, Value, json};
use tokio::time::Instant;

use super::composing::Place;
use super::composing::wrapping::{Far, installs};
use super::fence::runtime;
use super::programs::OURS;
use super::site::Site;
use crate::coganchor::anchor;
use crate::coganchor::running::Status;
use crate::coganchor::target::LOCAL;
use crate::coganchor::turns::{Taking, Turn};
use crate::seam::Failure;
use crate::seam::reach::{Controller, ControllerSession};
use crate::seam::spot::{Anchor, Spot};
use crate::session::lock;
use crate::wire::harness::{ErrorKind, HarnessAt, HookKind, Profile};

/// Says whether a CLI is there, by its name and then by the last part of its path, which are the
/// two it is looked for by; where the user's home is; and where theirs has the CLI's, by a variable
/// whose name is one: nothing but the shell itself is run for it.
const HAS: &str = r#"command -v -- "$1" >/dev/null 2>&1 || command -v -- "$2" >/dev/null 2>&1 || exit 69
printf '%s\0' "$HOME"; [ -z "$3" ] || eval "printf %s \"\${$3-}\"""#;
/// `EX_UNAVAILABLE`, and not the 127 of a shell, which is also what reaching no machine ends with.
const NONE: i32 = 69;
/// How long a machine is given to say it, which may have Humanize put there first.
const ASKING: Duration = Duration::from_secs(300);
/// How long a machine that cannot is taken at its word. What it can holds for good.
const LACKS: Duration = Duration::from_secs(60);
/// The most of what it says that is read.
const SAID: usize = 64 << 10;

/// What another machine said of the CLI there.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Found {
    /// The home of its user.
    pub home: String,
    /// What the variable that moves the CLI's own is there, or "".
    pub moved: String,
}

type Answer<T> = Arc<tokio::sync::Mutex<Option<(Result<T, Failure>, Instant)>>>;

/// What was asked before, each waited for by all who ask the same at once.
struct Answers<T>(Mutex<HashMap<Vec<String>, Answer<T>>>);

impl<T> Default for Answers<T> {
    fn default() -> Self {
        Self(Mutex::default())
    }
}

impl<T: Clone> Answers<T> {
    async fn once(
        &self,
        of: Vec<String>,
        asks: impl Future<Output = Result<T, Failure>>,
    ) -> Result<T, Failure> {
        let held = lock(&self.0).entry(of).or_default().clone();
        let mut held = held.lock().await;
        if let Some((said, at)) = &*held
            && (said.is_ok() || at.elapsed() < LACKS)
        {
            return said.clone();
        }
        let said = asks.await;
        *held = Some((said.clone(), Instant::now()));
        said
    }
}

/// What the machines said, for every session.
#[derive(Default)]
pub struct Machines {
    /// Of a CLI for work that is there, asked in the directory of that work.
    has: Answers<Found>,
    /// Of a CLI for work that is elsewhere, asked in none of it.
    thirds: Answers<Found>,
    fences: Answers<()>,
}

/// What decides where the CLI of one session runs.
pub(super) struct Asks<'a> {
    /// What the CLI is called, and the command it is.
    pub harness: &'a str,
    pub program: &'a str,
    pub profile: &'a Profile,
    pub placement: &'a Spot,
    /// Whether its permission holds it to anything where it works, or anywhere, and leaves it the
    /// network.
    pub is_held: bool,
    pub is_confined: bool,
    pub online: bool,
    pub hung: &'a [HookKind],
    /// Whether a hook of its can keep a tool from being used.
    pub blocks: bool,
    /// Whether it carries on a conversation that is kept here.
    pub carries: bool,
    /// Where the one it is a fork of runs, which it stays at.
    pub follows: Option<Place>,
    /// What only this machine can have it do.
    pub stays: Option<&'a str>,
    /// Whether its driver has refused to have it there.
    pub unserved: bool,
}

/// Where it runs.
#[derive(Debug, Clone)]
pub struct Put {
    pub place: Place,
    pub far: Far,
    /// What its machine said, where that is another.
    pub found: Option<Found>,
    /// Whether that was left to be decided here.
    pub is_left: bool,
}

impl Put {
    /// Where one is that starts no program of its own, whose work is at `placement`.
    pub fn nowhere(placement: &Spot) -> Self {
        Self {
            place: Place::Here,
            far: Far::default(),
            found: None,
            is_left: is_left(placement),
        }
    }
}

fn failed(kind: ErrorKind, why: impl Into<String>) -> Failure {
    Failure::new(kind.as_str(), why)
}

fn unsupported(why: impl Into<String>) -> Failure {
    failed(ErrorKind::UnsupportedOperation, why)
}

/// Whether two placements are of one machine.
fn same(one: &Spot, other: &Spot) -> bool {
    let id = |at: &Spot| at.machine_id.clone().zip(at.uid);
    let way = |at: &Spot| {
        let target = at.anchor.as_ref().map(|one| one.target.clone())?;
        Some((at.driver.clone(), at.provider.clone(), target))
    };
    match (id(one), id(other)) {
        (Some(one), Some(other)) => one == other,
        (None, None) => way(one) == way(other),
        _ => false,
    }
}

/// Refuses the hooks that gate a CLI's tools to one on another machine.
pub(super) fn ungated(hung: &[HookKind], blocks: bool) -> Result<(), Failure> {
    let named: Vec<_> = [
        (HookKind::PermissionRequest, "permission_request"),
        (HookKind::PreToolUse, "pre_tool_use"),
    ]
    .into_iter()
    .filter(|(one, _)| hung.contains(one))
    .collect();
    if named.is_empty() {
        return Ok(());
    }
    let instead = match blocks && hung.contains(&HookKind::PreToolUse) {
        true => "run the role in a LocalEnv or a local/PATH environment",
        false => "pass harness_env=<a LocalEnv>",
    };
    let named: Vec<_> = named.iter().map(|one| one.1).collect();
    Err(unsupported(format!(
        "a {} hook cannot gate the tools of a CLI on another machine; {instead}",
        named.join(" and a ")
    )))
}

fn asked(at: &Spot) -> HarnessAt {
    let asked = at.harness.as_ref();
    asked.map_or(HarnessAt::Auto, |one| one.kind)
}

/// Whether which of two machines a CLI runs on is its owner's to say.
fn is_left(at: &Spot) -> bool {
    at.anchor.is_some() && asked(at) == HarnessAt::Auto
}

fn on(at: &Spot) -> Option<&Spot> {
    at.harness.as_ref()?.on.as_deref()
}

/// Where a CLI was asked to run, in a refusal's words.
fn choice(at: &Spot) -> String {
    match (asked(at), on(at)) {
        (HarnessAt::Auto, _) => "auto".to_owned(),
        (_, Some(on)) if !same(on, at) => match on.anchor {
            None => "local".to_owned(),
            Some(_) => runtime(&on.driver, &on.provider),
        },
        _ => "env".to_owned(),
    }
}

/// A refusal, in the words a CLI that cannot run where it was asked to is refused in.
pub(super) fn refused(harness: &str, at: &Spot, why: Failure) -> Failure {
    let message = format!(
        "{}: {harness}'s harness cannot run where harness_env ({}) says: {}",
        runtime(&at.driver, &at.provider),
        choice(at),
        why.message
    );
    Failure { message, ..why }
}

impl Asks<'_> {
    /// The machine of the work, as `-e` spells it.
    fn there(&self) -> String {
        runtime(&self.placement.driver, &self.placement.provider)
    }

    fn refused(&self, why: Failure) -> Failure {
        refused(self.harness, self.placement, why)
    }

    /// How the machine of the work is reached, for a CLI that is here.
    fn far(&self) -> Far {
        let anchor = self.placement.anchor.clone().unwrap_or_default();
        // Said whatever it is: the controller would take its own directory for one that is not.
        let site = Site::of(self.placement, &anchor.target);
        Far {
            target: anchor.target,
            workspace: Some(site.named),
            remote_path: anchor.remote_path,
            shadow: anchor.shadow,
            target_paths: anchor.target_paths.unwrap_or_default(),
            harness: None,
        }
    }

    fn put(&self, place: Place, far: Far, found: Option<Found>) -> Put {
        Put {
            place,
            far,
            found,
            is_left: is_left(self.placement),
        }
    }

    /// The CLI there, where that machine has it and can hold it: with no mirror here.
    async fn native(
        &self,
        machines: &Machines,
        controller: Option<&Arc<dyn Controller>>,
    ) -> Result<Put, Failure> {
        let found = machines.refuses(controller, self).await?;
        let far = Far {
            shadow: None,
            ..self.far()
        };
        Ok(self.put(Place::There, far, Some(found)))
    }

    /// Decides it.
    pub async fn lands(
        &self,
        machines: &Machines,
        controller: Option<&Arc<dyn Controller>>,
    ) -> Result<Put, Failure> {
        let on_another = on(self.placement).filter(|on| !same(on, self.placement));
        let is_env = asked(self.placement) == HarnessAt::Env;
        if self.placement.anchor.is_none() {
            if is_env && on_another.is_some_and(|on| on.anchor.is_some()) {
                let why = "the work is on this machine, whose harness runs here";
                return Err(self.refused(unsupported(why)));
            }
            return Ok(self.put(Place::Here, Far::default(), None));
        }
        let put = self.puts(machines, controller, (is_env, on_another)).await;
        let put = put.map_err(|why| self.refused(why))?;
        // One here stays here, wherever its work goes.
        let is_same = |was: Place| was == put.place || was.is_here() && put.place.is_here();
        if self.follows.is_some_and(|was| !is_same(was)) {
            return Err(unsupported(format!(
                "{} carries a session on only where its harness first ran",
                self.harness
            )));
        }
        if self.carries && !put.place.is_here() {
            return Err(unsupported(format!(
                "{} cannot carry a kept conversation onto another machine its CLI runs on",
                self.harness
            )));
        }
        Ok(put)
    }

    async fn puts(
        &self,
        machines: &Machines,
        controller: Option<&Arc<dyn Controller>>,
        (is_env, on_another): (bool, Option<&Spot>),
    ) -> Result<Put, Failure> {
        let mirrored = || self.put(Place::Mirror, self.far(), None);
        let is_there = on_another.is_none_or(|on| on.anchor.is_some());
        if let Some(stays) = self.stays.filter(|_| is_env && is_there) {
            // Before anything is asked of that machine.
            return Err(unsupported(format!(
                "{} {stays} only where this machine starts it; pass no harness_env, or a LocalEnv",
                self.harness
            )));
        }
        if !is_env {
            if self.follows == Some(Place::There) {
                ungated(self.hung, self.blocks)?;
                return self.native(machines, controller).await;
            }
            let is_gated = ungated(self.hung, self.blocks).is_err();
            let stays = is_gated || self.carries || self.stays.is_some() || self.unserved;
            if stays || self.follows.is_some() {
                return Ok(mirrored());
            }
            return Ok(self
                .native(machines, controller)
                .await
                .unwrap_or_else(|_| mirrored()));
        }
        let Some(on) = on_another else {
            ungated(self.hung, self.blocks)?;
            return self.native(machines, controller).await;
        };
        let Some(anchor) = &on.anchor else {
            return Ok(mirrored());
        };
        // One elsewhere keeps a mirror of its own there, and never in a directory of this machine.
        let far = Far {
            shadow: None,
            harness: Some(anchor.target.clone()),
            ..self.far()
        };
        if self.is_confined {
            let why = "a fence cannot hold a harness that runs on another machine than its work";
            return Err(failed(ErrorKind::HarnessSandboxed, why));
        }
        let named = runtime(&on.driver, &on.provider);
        let there = third(anchor);
        let found = machines.thirds.has(controller, self, &named, &there);
        let found = found.await?;
        Ok(self.put(Place::Apart, far, Some(found)))
    }
}

/// How a machine that is neither this one nor that of the work is asked, in a directory that every
/// machine has: where anything of the work would be there is nobody's to say.
fn third(anchor: &Anchor) -> Far {
    Far {
        target: anchor.target.clone(),
        workspace: Some("/".to_owned()),
        target_paths: anchor.target_paths.clone().unwrap_or_default(),
        ..Far::default()
    }
}

/// A session with the controller for one question.
async fn opened(
    controller: Option<&Arc<dyn Controller>>,
) -> Result<Arc<dyn ControllerSession>, Failure> {
    let none = || Failure::refused(503, "There is no coganchor controller to reach it by.");
    controller.ok_or_else(none)?.open().await
}

impl Answers<Found> {
    /// What the machine that `named` names says of the CLI, which is asked of it once.
    async fn has(
        &self,
        controller: Option<&Arc<dyn Controller>>,
        asks: &Asks<'_>,
        named: &str,
        far: &Far,
    ) -> Result<Found, Failure> {
        let mut of = vec![far.target.clone(), asks.program.to_owned()];
        of.push(asks.profile.home_var.clone());
        of.extend(far.target_paths.iter().cloned());
        self.once(of, has(controller, asks, named, far)).await
    }
}

impl Machines {
    /// What the machine of the work says of a CLI that is to run there, or why it cannot.
    async fn refuses(
        &self,
        controller: Option<&Arc<dyn Controller>>,
        asks: &Asks<'_>,
    ) -> Result<Found, Failure> {
        let far = asks.far();
        let found = self.has.has(controller, asks, &asks.there(), &far).await?;
        if asks.is_held {
            self.holds(controller, &asks.there(), &far.target, asks.online)
                .await?;
        }
        Ok(found)
    }

    /// Refuses where a machine cannot put up a fence that leaves a program the network, or none.
    pub async fn holds(
        &self,
        controller: Option<&Arc<dyn Controller>>,
        named: &str,
        target: &str,
        online: bool,
    ) -> Result<(), Failure> {
        let asks = async {
            let failed = |why: Failure| {
                let why = format!("{named} could not be asked whether it can fence: {why}");
                failed(ErrorKind::HarnessDropped, why)
            };
            let session = opened(controller).await.map_err(failed)?;
            let said = anchor::check(&session, target, &[], None, None).await;
            session.close();
            let able = &said.map_err(failed)?["fence"];
            if able["fs"] == true && (online || able["net"] == true) {
                return Ok(());
            }
            let (abi, apart) = match online {
                true => ("3", ""),
                false => ("4", " with a network namespace of its own"),
            };
            Err(super::placing::failed(
                ErrorKind::HarnessSandboxed,
                format!(
                    "{named} cannot fence the agent to its permission: it needs Landlock ABI \
                     {abi} and seccomp, or a bubblewrap that starts there{apart}; grant the \
                     agent everything, or run it with harness_env=<a LocalEnv>"
                ),
            ))
        };
        let of = vec![target.to_owned(), online.to_string()];
        self.fences.once(of, asks).await
    }
}

/// Whether a shell takes this for the name of a variable, or for none.
fn is_plain(name: &str) -> bool {
    let letter = |one: char| one == '_' || one.is_ascii_alphabetic();
    !name.starts_with(|one: char| !letter(one))
        && name.chars().all(|one| letter(one) || one.is_ascii_digit())
}

/// Whether a machine has the CLI, asked over the road a CLI there is started by.
async fn has(
    controller: Option<&Arc<dyn Controller>>,
    asks: &Asks<'_>,
    there: &str,
    far: &Far,
) -> Result<Found, Failure> {
    let named = asks.harness;
    let unasked = |why: &str| {
        let why = format!("{there} could not be asked whether {named} is there: {why}");
        failed(ErrorKind::HarnessUnrecoverable, why)
    };
    let moves = &asks.profile.home_var;
    if !is_plain(moves) {
        return Err(unasked(&format!("{moves:?} is no name of a variable")));
    }
    let name = asks.program.rsplit('/').next().unwrap_or_default();
    let words = ["/bin/sh", "-c", HAS, "humanize", asks.program, name];
    let mut argv = words.map(str::to_owned).to_vec();
    argv.push(moves.clone());
    let mut cog = Map::new();
    let options = [
        ("target", json!(far.target)),
        ("net", json!(LOCAL)),
        ("native", json!(true)),
        ("workspace", json!(far.workspace)),
        ("remote-path", json!(far.remote_path)),
        ("target-path", json!(far.target_paths)),
    ];
    let said = |one: &Value| !one.is_null() && *one != json!([]);
    let options = options.into_iter().filter(|(_, one)| said(one));
    cog.extend(options.map(|(name, one)| (name.to_owned(), one)));
    let asking = async {
        let own = std::env::vars_os().filter_map(|(name, value)| {
            Some((name.into_string().ok()?, value.into_string().ok()?))
        });
        let kept = |name: &str| !OURS.contains(&name) && name != asks.profile.home_var;
        let taking = Taking {
            argv,
            env: Some(own.filter(|(name, _)| kept(name)).collect()),
            cog,
            ..Taking::default()
        };
        let session = opened(controller).await?;
        let ran = async {
            let turn = Turn::start(&session, taking).await?;
            turn.running.collect(&[], SAID).await
        };
        let ran = ran.await;
        session.close();
        ran
    };
    let ran = tokio::time::timeout(ASKING, asking).await.map_err(|_| {
        let within = ASKING.as_secs();
        let why = format!("{there} did not say within {within}s whether {named} is there");
        failed(ErrorKind::HarnessUnrecoverable, why)
    })?;
    let ran = ran.map_err(|why| unasked(&why.message))?;
    match ran.status {
        Status::Exited(0) => {}
        Status::Exited(NONE) => {
            return Err(failed(
                ErrorKind::HarnessNotInstalled,
                format!(
                    "{named} is not installed on {there}: {} there, or run it with \
                     harness_env=<a LocalEnv>",
                    installs(asks.profile)
                ),
            ));
        }
        ended => {
            let said = String::from_utf8_lossy(&ran.stderr);
            let last = said.trim().lines().last().map(str::to_owned);
            return Err(unasked(
                &last.unwrap_or_else(|| format!("exit status {}", ended.code())),
            ));
        }
    }
    let said = String::from_utf8_lossy(&ran.stdout).into_owned();
    let (home, moved) = said.split_once('\0').unwrap_or_default();
    Ok(Found {
        home: home.to_owned(),
        moved: moved.to_owned(),
    })
}

#[cfg(test)]
mod tests {
    use std::os::unix::fs::PermissionsExt;
    use std::sync::atomic::{AtomicBool, Ordering};

    use tokio_util::sync::CancellationToken;

    use super::*;
    use crate::coganchor::fake::{Does, FakeController};
    use crate::harness::tests::placed::{has, lacks};

    /// A machine says where the CLI's home is with what every shell has, and runs
    /// nothing that its user has in that variable.
    #[test]
    fn a_machine_says_where_the_home_of_a_cli_is_by_its_shell_alone() {
        let at = tempfile::tempdir().unwrap();
        let cli = at.path().join("acme");
        std::fs::write(&cli, "#!/bin/sh\n").unwrap();
        std::fs::set_permissions(&cli, PermissionsExt::from_mode(0o755)).unwrap();
        let odd = "/a b\"$(exit 3)`exit 4`'$HOME";
        let says = |command: &str, name: &str| {
            let ran = std::process::Command::new("/bin/sh")
                .args(["-c", HAS, "humanize", command, command, name])
                .env_clear()
                .envs([("HOME", "/home/there"), ("X_HOME", odd)])
                .env("PATH", at.path())
                .output()
                .unwrap();
            assert_eq!(String::from_utf8_lossy(&ran.stderr), "", "{name}");
            let said = String::from_utf8(ran.stdout).unwrap();
            (ran.status.code(), said)
        };
        assert_eq!(says("acme", "X_HOME").1, format!("/home/there\0{odd}"));
        for none in ["", "Y_HOME"] {
            assert_eq!(says("acme", none), (Some(0), "/home/there\0".to_owned()));
        }
        assert_eq!(says("other", "X_HOME").0, Some(NONE));

        for name in ["", "X_HOME", "_x9"] {
            assert!(is_plain(name), "{name}");
        }
        for name in ["9X", "X-Y", "X}$(id)", "X Y", "X\n", "É"] {
            assert!(!is_plain(name), "{name}");
        }
    }

    /// A placement on a machine that an environment of the run is open on.
    fn on(provider: &str) -> Spot {
        let target = format!("ssh://{provider}");
        Spot {
            driver: "ssh".into(),
            provider: provider.into(),
            anchor: Some(crate::seam::spot::Anchor {
                target,
                workspace: Some("/work".into()),
                ..Default::default()
            }),
            ..Spot::here("/work")
        }
    }

    /// The same, known by its machine and by who works on it.
    fn known(provider: &str, id: &str, uid: u32) -> Spot {
        Spot {
            machine_id: Some(id.into()),
            uid: Some(uid.into()),
            ..on(provider)
        }
    }

    /// Work at a placement whose harness was asked for on the machine of the work, or on another.
    fn on_it(work: Spot, other: Option<Spot>) -> Spot {
        let harness = Some(crate::seam::spot::Runtime {
            kind: HarnessAt::Env,
            on: other.map(Box::new),
            env_vars: None,
        });
        Spot { harness, ..work }
    }

    /// What one session asks for, beside where it is placed.
    #[derive(Default)]
    struct Wants {
        hung: Vec<HookKind>,
        confined: bool,
        offline: bool,
        carries: bool,
        stays: bool,
        follows: Option<Place>,
    }

    /// Where a CLI is put, or what kind of refusal says what, over a machine that answers so.
    async fn put(far: &Arc<FakeController>, at: &Spot, wants: &Wants) -> Result<Place, String> {
        put_by(&Machines::default(), "acme", far, at, wants).await
    }

    /// The same of a CLI of that command, by what the machines have said before.
    async fn put_by(
        machines: &Machines,
        program: &str,
        far: &Arc<FakeController>,
        at: &Spot,
        wants: &Wants,
    ) -> Result<Place, String> {
        let profile = serde_json::from_value(json!({
            "name": "acme", "aliases": [], "home_var": "ACME_HOME", "home_dir": ".acme",
            "logs": [], "efforts": [],
        }));
        let profile: Profile = profile.unwrap();
        let asks = Asks {
            harness: "acme",
            program,
            profile: &profile,
            placement: at,
            is_held: wants.confined,
            is_confined: wants.confined,
            online: !wants.offline,
            hung: &wants.hung,
            blocks: false,
            carries: wants.carries,
            follows: wants.follows,
            stays: wants.stays.then_some("keeps its own memory"),
            unserved: false,
        };
        let controller: Arc<dyn Controller> = far.clone();
        let put = asks.lands(machines, Some(&controller)).await;
        let put = put.map_err(|why| format!("{}: {}", why.kind, why.message))?;
        Ok(put.place)
    }

    fn asked_anything(far: &FakeController) -> bool {
        far.calls().iter().any(|one| one.0 == "turns.start")
    }

    /// Left to its owner, a CLI runs on the machine of its work where that has it, and here where
    /// that has none or only this machine can have it do what it is opened with.
    #[tokio::test]
    async fn a_cli_left_to_its_owner_runs_where_its_work_is_if_it_can() {
        let wants = Wants::default;
        for (script, place) in [(has as fn(&_) -> _, Place::There), (lacks, Place::Mirror)] {
            let far = FakeController::new(script);
            assert_eq!(put(&far, &on("box"), &wants()).await, Ok(place));
            assert!(asked_anything(&far));
        }
        let gates = [HookKind::PreToolUse, HookKind::PermissionRequest];
        let gates = gates.map(|one| Wants {
            hung: vec![one],
            ..wants()
        });
        let others = [
            Wants {
                carries: true,
                ..wants()
            },
            Wants {
                stays: true,
                ..wants()
            },
            Wants {
                follows: Some(Place::Mirror),
                ..wants()
            },
        ];
        for one in gates.iter().chain(&others) {
            let far = FakeController::new(has);
            assert_eq!(put(&far, &on("box"), one).await, Ok(Place::Mirror));
            assert!(!asked_anything(&far));
        }
        let asks = Wants {
            hung: vec![HookKind::AskUser],
            ..wants()
        };
        let far = FakeController::new(has);
        assert_eq!(put(&far, &on("box"), &asks).await, Ok(Place::There));
    }

    /// Asked for on the machine of its work, it runs there or is refused, in the words that say
    /// where it was asked for.
    #[tokio::test]
    async fn a_cli_asked_for_where_its_work_is_runs_there_or_not_at_all() {
        let wants = Wants::default;
        let named = on_it(on("box"), None);
        let far = FakeController::new(has);
        assert_eq!(put(&far, &named, &wants()).await, Ok(Place::There));
        let missing = put(&FakeController::new(lacks), &named, &wants())
            .await
            .unwrap_err();
        let says = "HarnessNotInstalled: ssh@box: acme's harness cannot run where harness_env (env) \
                    says: acme is not installed on ssh@box: ";
        assert!(missing.starts_with(says), "{missing}");
        let gates =
            "cannot gate the tools of a CLI on another machine; pass harness_env=<a LocalEnv>";
        for (one, kind, says) in [
            (
                Wants {
                    hung: vec![HookKind::PreToolUse],
                    ..wants()
                },
                "UnsupportedOperation",
                gates,
            ),
            (
                Wants {
                    stays: true,
                    ..wants()
                },
                "UnsupportedOperation",
                "keeps its own memory only where this machine starts it",
            ),
            (
                Wants {
                    carries: true,
                    ..wants()
                },
                "UnsupportedOperation",
                "cannot carry a kept conversation onto another machine",
            ),
            (
                Wants {
                    follows: Some(Place::Mirror),
                    ..wants()
                },
                "UnsupportedOperation",
                "only where its harness first ran",
            ),
        ] {
            let why = put(&FakeController::new(has), &named, &one)
                .await
                .unwrap_err();
            assert!(why.starts_with(kind) && why.contains(says), "{why}");
        }
        // One that cannot hold it, which a mere question of whether it is there does not say.
        for (offline, abi) in [(false, "Landlock ABI 3"), (true, "Landlock ABI 4")] {
            let far = FakeController::new(has);
            far.says("targets.check", json!({
                "hostname": "box", "platform": "linux", "pid": 1, "machine_id": "box", "uid": 1000,
                "exports": [], "fence": {"fs": false, "net": false},
            }));
            let held = Wants {
                confined: true,
                offline,
                ..wants()
            };
            let why = put(&far, &named, &held).await.unwrap_err();
            assert!(
                why.starts_with("HarnessSandboxed") && why.contains(abi),
                "{why}"
            );
            assert_eq!(put(&far, &on("box"), &held).await, Ok(Place::Mirror));
        }
    }

    /// A machine is one by its own identity and who works on it, whatever the way there. On a third
    /// one a CLI runs held to nothing, or not at all.
    #[tokio::test]
    async fn a_cli_asked_for_on_another_machine_runs_on_that_one() {
        let (wants, here) = (Wants::default, Spot::here("/"));
        let far = FakeController::new(has);
        let work = || known("box", "m-1", 1000);
        for (at, place) in [
            (on_it(on("box"), Some(here.clone())), Place::Mirror),
            (on_it(on("box"), Some(on("box"))), Place::There),
            (on_it(on("box"), Some(on("gpu"))), Place::Apart),
            (on_it(work(), Some(known("gpu", "m-1", 1000))), Place::There),
            (on_it(work(), Some(known("gpu", "m-1", 0))), Place::Apart),
            (on_it(work(), Some(known("gpu", "m-2", 1000))), Place::Apart),
            (on_it(here.clone(), None), Place::Here),
            (on_it(here.clone(), Some(here.clone())), Place::Here),
        ] {
            assert_eq!(put(&far, &at, &wants()).await, Ok(place), "{at:?}");
        }
        let third = on_it(on("box"), Some(on("gpu")));
        let held = Wants {
            confined: true,
            ..wants()
        };
        let kept = Wants {
            stays: true,
            ..wants()
        };
        let fence = "HarnessSandboxed: ssh@box: acme's harness cannot run where harness_env \
                     (ssh@gpu) says: a fence cannot hold a harness";
        for (at, one, says) in [
            (&third, &held, fence),
            (&third, &kept, "UnsupportedOperation: "),
            (
                &on_it(here.clone(), Some(on("gpu"))),
                &wants(),
                "UnsupportedOperation: ",
            ),
        ] {
            let why = put(&far, at, one).await.unwrap_err();
            assert!(why.starts_with(says), "{why}");
        }
        let kept = put(&far, &on_it(on("box"), Some(here)), &kept).await;
        assert_eq!(kept, Ok(Place::Mirror));
    }

    /// What a machine says of whether it can fence.
    fn fences(can: bool) -> Value {
        json!({
            "hostname": "box", "platform": "linux", "pid": 1, "machine_id": "box", "uid": 1000,
            "exports": [], "fence": {"fs": can, "net": can},
        })
    }

    /// What a machine has, and that it can fence, is asked of it once. What it lacks is asked again
    /// after a while, for it may have come since.
    #[tokio::test(start_paused = true)]
    async fn what_a_machine_has_holds_and_what_it_lacks_may_come() {
        let named = on_it(on("box"), None);
        let held = Wants {
            confined: true,
            ..Wants::default()
        };
        let installed = Arc::new(AtomicBool::new(false));
        let script = installed.clone();
        let far = FakeController::new(move |asks| match script.load(Ordering::Relaxed) {
            true => has(asks),
            false => lacks(asks),
        });
        let machines = Machines::default();
        let puts = async || put_by(&machines, "acme", &far, &named, &held).await;
        let asked = || (far.called("turns.start"), far.called("targets.check"));
        let lacked = |said: Result<Place, String>, kind: &str| {
            let why = said.unwrap_err();
            assert!(why.starts_with(kind), "{why}");
        };
        far.says("targets.check", fences(false));

        lacked(puts().await, "HarnessNotInstalled");
        installed.store(true, Ordering::Relaxed);
        tokio::time::advance(LACKS / 2).await;
        lacked(puts().await, "HarnessNotInstalled");
        assert_eq!(asked(), (1, 0));
        tokio::time::advance(LACKS / 2).await;
        lacked(puts().await, "HarnessSandboxed");
        assert_eq!(asked(), (2, 1));

        far.says("targets.check", fences(true));
        tokio::time::advance(LACKS / 2).await;
        lacked(puts().await, "HarnessSandboxed");
        assert_eq!(asked(), (2, 1));
        tokio::time::advance(LACKS / 2).await;
        assert_eq!(puts().await, Ok(Place::There));
        assert_eq!(asked(), (2, 2));

        installed.store(false, Ordering::Relaxed);
        far.says("targets.check", fences(false));
        tokio::time::advance(LACKS * 100).await;
        assert_eq!(puts().await, Ok(Place::There));
        assert_eq!(asked(), (2, 2));
    }

    /// Each machine is asked for itself, of each CLI by its command and where that is looked for,
    /// and of each kind of fence: what one said is not taken for the answer of another.
    #[tokio::test]
    async fn each_cli_of_each_machine_is_asked_about_apart() {
        let far = FakeController::new(|asks| match asks.argv.get(4).map(String::as_str) {
            Some("other") => lacks(asks),
            _ => has(asks),
        });
        let mut elsewhere = on("box");
        let paths = Some(vec!["/opt/tools".to_owned()]);
        elsewhere.anchor.as_mut().unwrap().target_paths = paths;
        let machines = Machines::default();
        let wants = |offline| Wants {
            confined: true,
            offline,
            ..Wants::default()
        };
        // Each by what it asks that none before it did: of the CLI, and of the fence.
        for (at, program, offline, place, cli, fence) in [
            (on("box"), "acme", false, Place::There, 1, 1),
            (on("gpu"), "acme", false, Place::There, 1, 1),
            (on("box"), "other", false, Place::Mirror, 1, 0),
            (elsewhere, "acme", false, Place::There, 1, 0),
            (on("box"), "acme", true, Place::There, 0, 1),
        ] {
            for again in [false, true] {
                let asked = || (far.called("turns.start"), far.called("targets.check"));
                let before = asked();
                let put = put_by(&machines, program, &far, &at, &wants(offline)).await;
                assert_eq!(put, Ok(place), "{program} {at:?}");
                let (clis, fences) = asked();
                let more = (clis - before.0, fences - before.1);
                let new = if again { (0, 0) } else { (cli, fence) };
                assert_eq!(more, new, "{program} {at:?}");
            }
        }
    }

    /// A machine that cannot be asked, or that answers otherwise than it is asked to, is answered
    /// for in its own words.
    #[tokio::test]
    async fn a_machine_that_cannot_say_is_answered_for_in_its_own_words() {
        let named = on_it(on("box"), None);
        let gone = || Failure::new("EnvConnectionError", "No route to box.");
        let whether = "ssh@box could not be asked whether acme is there: ";
        let shell = |said: &'static str| {
            FakeController::new(move |_| Does::Ends(126, Vec::new(), said.into()))
        };
        let unreached = FakeController::new(has);
        unreached.fails("turns.start", gone());
        for (far, says) in [
            (unreached, "No route to box."),
            (shell("a banner\n/bin/sh: not here\n"), "/bin/sh: not here"),
            (shell(""), "exit status 126"),
        ] {
            let why = put(&far, &named, &Wants::default()).await.unwrap_err();
            assert!(why.starts_with("HarnessUnrecoverable: "), "{why}");
            assert!(why.ends_with(&format!("{whether}{says}")), "{why}");
        }

        let far = FakeController::new(has);
        far.fails("targets.check", gone());
        let held = Wants {
            confined: true,
            ..Wants::default()
        };
        let why = put(&far, &named, &held).await.unwrap_err();
        assert!(why.starts_with("HarnessDropped: "), "{why}");
        let says = "ssh@box could not be asked whether it can fence: No route to box.";
        assert!(why.ends_with(says), "{why}");
    }

    /// One that never answers is waited for no longer than it is given, and what asked it is ended.
    #[tokio::test(start_paused = true)]
    async fn a_machine_that_does_not_say_is_given_up() {
        let named = on_it(on("box"), None);
        let silent = FakeController::new(has);
        let _kept = silent.keeps("turns.start");
        let hangs = |_: &_| Does::Late(CancellationToken::new(), 0, Vec::new());
        // What hangs there is ended, and of what was not said to be started nothing is known.
        for (far, ended) in [(silent, 0), (FakeController::new(hangs), 1)] {
            let since = Instant::now();
            let why = put(&far, &named, &Wants::default()).await.unwrap_err();
            assert_eq!(since.elapsed().as_secs(), ASKING.as_secs());
            assert!(why.starts_with("HarnessUnrecoverable: "), "{why}");
            let says = "ssh@box did not say within 300s whether acme is there";
            assert!(why.ends_with(says), "{why}");
            tokio::time::sleep(Duration::from_secs(1)).await;
            assert_eq!(far.called("turns.signal"), ended);
        }
    }
}
