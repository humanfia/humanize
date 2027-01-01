//! What a program of a session is started with, by what composes that session's: its fence, its
//! account and where it runs, and what is found to hold it there.

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use serde_json::{Map, Value, json};

use super::holder::{OPEN, Withheld};
use super::homes::{Home, Use};
use super::starting::{Asked, arguments, found, homed, text};
use super::{DESCRIBING, MARK, Of, Programs, blocks};
use crate::coganchor::fence::able;
use crate::coganchor::turns::{Taking, Turn};
use crate::harness::composing::Place;
use crate::harness::composing::fence::Fence;
use crate::harness::composing::install::{Installed, Own, placed};
use crate::harness::composing::paths::real;
use crate::harness::composing::session::{Composer, Wants};
use crate::session::lock;
use crate::wire::harness::{
    ErrorKind, Holder, HolderKind, Limit, Limitation, MirrorProgramsParams, MirrorProgramsResult,
    Needs, Side, method,
};
use crate::wire::{Fault, Peer};

/// How long another machine has to say what it put up around a CLI that it started.
const FENCING: Duration = Duration::from_secs(30);

/// A program of a session, composed.
pub(super) struct Held {
    pub taking: Taking,
    pub holding: Holding,
}

/// Who is to hold it.
pub(super) struct Holding {
    /// What it is held to, where that is put up here.
    policy: Option<Value>,
    is_online: bool,
    /// Whether it has a fence, here or where its commands run.
    is_fenced: bool,
    /// Whether that holds it to anything here.
    is_walled: bool,
    kind: HolderKind,
}

impl Asked {
    /// Refuses what a session of this one's does not take.
    fn fits(&self, composer: &Composer) -> Result<(), Fault> {
        composer.starts()?;
        if self.account.is_some() {
            let why = "A program of a session has the account of that, and `account` says another.";
            return Err(ErrorKind::InvalidParams.fault(why));
        }
        if !self.answered.is_empty() && !composer.runs.answers {
            let why = "What a program opens cannot be answered from elsewhere where this one runs.";
            return Err(ErrorKind::UnsupportedOperation.fault(why));
        }
        if self.native && !composer.runs.native {
            let why = format!(
                "The sandbox of {} itself was not chosen to hold it.",
                composer.profile.name
            );
            return Err(ErrorKind::HarnessSandboxed.fault(why));
        }
        Ok(())
    }

    /// Composes it, `also` being the homes its session has open. Waits for the machine's files.
    fn held(
        self,
        composer: &Composer,
        own: &Own,
        also: &[PathBuf],
        home: Option<&Home>,
        mark: &str,
    ) -> Result<Held, Fault> {
        let is_here = composer.place.is_here();
        let mut env = composer.env().clone();
        // By the PATH that is the session's, a program's own being its driver's to say.
        let path = env.get("PATH").cloned();
        env.extend(self.env);
        let at = composer.named_there(self.cwd.as_deref().unwrap_or_default());
        let named = composer.starts_in(&at)?;
        if composer.place == Place::Here && !Path::new(&at).is_dir() {
            let why = format!("{at} is no directory to start a program in");
            return Err(ErrorKind::HarnessUnrecoverable.fault(why));
        }
        let mut words = self.argv.into_iter();
        let command = words.next().unwrap_or_default();
        let (program, installed) = match is_here {
            true => {
                let program = found(&command, Path::new(&at), env.get("PATH"))?;
                let installed = Installed::of(&program, path.as_deref());
                (text(&program)?, Some(installed))
            }
            // Looked for there.
            false => (command, None),
        };
        let mut argv = vec![program];
        argv.extend(words);
        argv.extend(arguments(composer.account.as_ref()));
        let command = argv[0].clone();
        let home = homed(&mut argv, &mut env, &self.unset, home, || match is_here {
            true => text(&found("env", Path::new(&at), None)?),
            false => Ok("env".to_owned()),
        })?;
        if is_here {
            env.insert(MARK.to_owned(), mark.to_owned());
        }

        let mut wants = Wants {
            needs: &self.needs,
            answered: &self.answered,
            installed: installed.as_ref(),
            native: self.native,
        };
        composer.judges(&wants, also)?;
        let served = composer.serves()?;
        let answered = [&*served.pairs, &*self.answered].concat();
        wants.answered = &answered;
        if self.native && home.is_some() {
            composer.holds_home()?;
        }
        let fence = composer.draws(own, &wants, path.as_deref())?;
        if let Some(fence) = &fence {
            let named = answered.iter().map(|one| Path::new(&one.1));
            reached(
                fence,
                named.chain(served.there.iter().map(PathBuf::as_path)),
            )?;
        }
        let is_walled = is_here && fence.as_ref().is_some_and(|one| !one.is_open());
        let kind = match (&fence, composer.place) {
            _ if self.native => HolderKind::Native,
            (None, _) => HolderKind::None,
            // One that nothing walls in here is held by nothing, whatever holds its commands there.
            (Some(_), Place::Mirror) if !is_walled => HolderKind::None,
            (Some(_), Place::Mirror) => HolderKind::Supervised,
            (Some(_), _) => HolderKind::Fence,
        };
        let is_online = fence.as_ref().is_none_or(|one| one.online);
        let is_fenced = fence.is_some();
        let policy = fence.as_ref().filter(|_| is_here).map(Fence::told);
        // What is started ahead of the CLI would have that be started where the work is.
        let mut own = own.clone();
        if argv[0] != command && composer.place == Place::Mirror {
            own.programs.push(PathBuf::from(&command));
            own.programs.push(real(Path::new(&command)));
        }
        let mut wrapped = composer.wraps(&own, &wants, fence, (home, &named))?;
        if composer.place == Place::There && !self.unset.is_empty() {
            let hushed = wrapped.cog.entry("hush").or_insert_with(|| json!([]));
            if let Value::Array(hushed) = hushed {
                hushed.extend(self.unset.iter().map(|one| json!(one)));
            }
        }
        Ok(Held {
            taking: Taking {
                argv,
                cwd: (composer.place == Place::Here).then_some(at),
                env: Some(env),
                cog: wrapped.cog,
                fence: wrapped.fence,
                cred: wrapped.cred,
                home: wrapped.home,
                whole: true,
                ..Taking::default()
            },
            holding: Holding {
                policy,
                is_online,
                is_fenced,
                is_walled,
                kind,
            },
        })
    }
}

/// Refuses what is answered from where the program itself could not read: whoever answers it may
/// be held to less than it is.
fn reached<'a>(fence: &Fence, answered: impl Iterator<Item = &'a Path>) -> Result<(), Fault> {
    for from in answered {
        if !crate::harness::composing::session::reads(Some(fence), &real(from)) {
            let why = format!(
                "answered names {}, which the permission of the session keeps",
                from.display()
            );
            return Err(ErrorKind::HarnessSandboxed.fault(why));
        }
    }
    Ok(())
}

impl Programs {
    /// Composes one of a session that its driver asked for, and refuses one that nothing here, or
    /// where it is to run, can hold.
    pub(super) async fn holds(
        &self,
        asked: Asked,
        of: &Of,
        home: Option<Use>,
        mark: String,
    ) -> Result<(Held, Option<Use>), Fault> {
        let composer = &of.composer;
        asked.fits(composer)?;
        let (session, is_cli) = (&of.session, asked.is_cli);
        let also = self.homes_of(session);
        let of = of.clone();
        let (held, home) = blocks(move || {
            let home_of = home.as_ref().map(Use::home);
            let held = asked.held(&of.composer, &of.own, &also, home_of, &mark);
            Ok((held?, home))
        })
        .await?;
        if !held.holding.is_fenced {
            return Ok((held, home));
        }
        let mut here = Withheld::default();
        if let Some(policy) = &held.holding.policy {
            let is_supervised = composer.place == Place::Mirror;
            let session = self.session().await?;
            let said = able(
                session,
                Some(policy.clone()),
                &composer.sandbox,
                is_supervised,
            );
            let said = said.await.map_err(super::broken)?;
            if let Some(why) = said["unheld"].as_str() {
                let name = &composer.profile.name;
                let why = format!("{name} cannot be held to its permission on this machine: {why}");
                return Err(ErrorKind::HarnessSandboxed.fault(why));
            }
            here = Withheld::of(&said);
        }
        composer.is_held_there(self.controller.as_ref()).await?;
        if is_cli {
            self.warns(session, composer, here).await?;
        }
        Ok((held, home))
    }

    /// What holds a command that a person runs beside a session, as the controller takes it: the
    /// fence of the session's own programs, without what a driver says that one of them needs.
    /// None where nothing holds them.
    pub async fn fence(
        &self,
        session: &str,
        peer: &Peer,
    ) -> Result<Option<Map<String, Value>>, Fault> {
        let of = self.of(session, peer).await?;
        blocks(move || {
            let composer = &of.composer;
            let wants = Wants {
                needs: &Needs::default(),
                answered: &[],
                installed: None,
                native: false,
            };
            composer.loads()?;
            let path = composer.env().get("PATH").map(String::as_str);
            let fence = composer.draws(&of.own, &wants, path)?;
            let fence = fence.filter(|one| !one.is_open());
            Ok(fence.map(|one| {
                let policy = ("policy".to_owned(), one.told());
                Map::from_iter([policy, ("sandbox".to_owned(), json!(composer.sandbox))])
            }))
        })
        .await
    }

    /// What the driver says that its CLI is made of and keeps, for the one a session runs.
    pub(super) async fn own(
        &self,
        peer: &Peer,
        composer: &Arc<Composer>,
    ) -> Result<Arc<Own>, Fault> {
        let info = self.about(peer).await?;
        let machine = composer.machine();
        // One that no directory was named for is in none that a fence could let be written.
        let is_named = |one: &&String| one.starts_with('~') || Path::new(one).is_absolute();
        let declared: Vec<_> = composer.state.iter().filter(is_named).cloned().collect();
        let declared = placed(&declared, machine)?;
        let Some(mirror) = &info.mirror else {
            return Ok(Arc::new(Own {
                declared,
                ..Own::default()
            }));
        };
        let of = composer.clone();
        let cli = blocks(move || Ok(of.cli(of.env().get("PATH").map(String::as_str)))).await?;
        let programs = match &cli {
            Some(cli) => self.beside(peer, cli.asked()).await?,
            None => Vec::new(),
        };
        let none = MirrorProgramsParams {
            program: String::new(),
            shebang: Vec::new(),
        };
        let anywhere = self.beside(peer, none).await?;
        Ok(Arc::new(Own {
            state: placed(&mirror.state_paths, machine)?,
            declared,
            programs: placed(&programs, machine)?,
            anywhere: placed(&anywhere, machine)?,
        }))
    }

    /// The programs that a driver says its CLI runs beside one, asked of it once.
    async fn beside(&self, peer: &Peer, of: MirrorProgramsParams) -> Result<Vec<String>, Fault> {
        let known = (of.program.clone(), of.shebang.clone());
        if let Some(said) = lock(&self.beside).get(&known) {
            return Ok(said.clone());
        }
        let failed = |why: String| {
            let why = format!("The driver did not say what programs its CLI has: {why}");
            ErrorKind::HarnessUnrecoverable.fault(why)
        };
        let asked = peer.call(method::MIRROR_PROGRAMS, json!(of));
        let said = tokio::time::timeout(DESCRIBING, asked).await;
        let said = said.map_err(|_| failed("it takes too long".to_owned()))?;
        let said = said.map_err(|why| failed(why.to_string()))?;
        let said: MirrorProgramsResult =
            serde_json::from_value(said).map_err(|why| failed(why.to_string()))?;
        lock(&self.beside).insert(known, said.programs.clone());
        Ok(said.programs)
    }
}

impl Holding {
    /// What holds it, once it was started. Fails where that is nothing though it was to be held;
    /// None while whoever started it there has not said.
    pub(super) async fn holder(&self, turn: &Turn, place: Place) -> Result<Option<Holder>, Fault> {
        let none = Holder {
            kind: HolderKind::None,
            backend: None,
            there: None,
            limitations: Vec::new(),
        };
        let limit = |code, side| Limitation { code, side };
        let is_online = self.is_online;
        let left = |side| {
            let shares = is_online.then(|| limit(Limit::HostNetwork, side));
            std::iter::once(limit(Limit::LocalEndpoints, side)).chain(shares)
        };
        let here = Some(turn.backend.clone()).filter(|one| !one.is_empty());
        if self.is_walled && here.is_none() {
            let why = "The program was started with no fence around it.";
            return Err(ErrorKind::HarnessSandboxed.fault(why));
        }
        Ok(Some(match self.kind {
            HolderKind::None => none,
            HolderKind::Native => Holder {
                kind: HolderKind::Native,
                limitations: vec![limit(Limit::CliSandbox, Side::Here)],
                ..none
            },
            HolderKind::Supervised => Holder {
                kind: HolderKind::Supervised,
                backend: here,
                limitations: left(Side::Here).chain(left(Side::There)).collect(),
                ..none
            },
            HolderKind::Fence if place == Place::Here => Holder {
                kind: HolderKind::Fence,
                backend: here,
                limitations: left(Side::Here).collect(),
                ..none
            },
            HolderKind::Fence => match turn.running.is_fenced(FENCING).await {
                None => return Ok(None),
                Some(said) if said == OPEN => none,
                Some(said) => Holder {
                    kind: HolderKind::Fence,
                    backend: Some(said),
                    limitations: left(Side::There).collect(),
                    ..none
                },
            },
        }))
    }
}
