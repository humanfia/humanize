//! Running a cog: this user's shared cog of this machine (`--listen`), a node many controllers
//! drive at once, each turn of each control channel run by [`crate::cog::turn`] on a thread of
//! its own; or, `--plain`, a program run here as it is ([`crate::cog::plain`]).
//!
//! A turn with a target: `--native` hands over to [`drive`]; otherwise build the virtual home,
//! resolve the agent and its state paths, prepare the mirror, and run the agent under the
//! supervisor inside the lent credentials, walled where a fence is asked for, its work
//! answered over the target edge. A turn's status is the agent's own; 127 where the native CLI
//! is missing; 130 where it was given up on.
//!
//! [`drive`]: crate::cog::drive

use std::io;
use std::sync::Arc;

use crate::cli::CogMode;
use crate::client::RemoteClient;
use crate::cog::config::{AnchorConfig, os_said};
use crate::cog::drive::Signals;
use crate::cog::homes::Lodgings;
use crate::exit;
use crate::fence::seat::Seat;

/// What a copy of the workspace that could not be made is said as (`UNMIRRORED`), which is
/// also what a turn that failed for one is known by (`hmz.coganchor.backends.SIGNS`).
pub const UNMIRRORED: &str = "cannot keep the local copy of the work at";

/// What a harness on a machine other than Linux on x86-64 or aarch64 is refused with.
pub const UNSUPERVISABLE: &str = "a mirrored session needs Linux on x86-64 or aarch64";

/// Runs `coganchor cog`.
pub fn main(mode: CogMode) -> i32 {
    crate::log::init(mode.log_level.as_deref(), "warning");
    match &mode.listen {
        Some(listen) => shared(&mode, listen),
        None => crate::cog::plain::main(&mode),
    }
}

/// `coganchor cog --listen unix:PATH`: the user's shared cog of this machine.
fn shared(mode: &CogMode, listen: &str) -> i32 {
    use crate::node::control::{Many, Start};
    use crate::node::daemon::{Daemon, Hosted, idle_of, socket_of};
    use crate::node::edges::{Role, Wiring};
    use crate::node::wiring;

    let socket = match socket_of(listen) {
        Ok(socket) => socket,
        Err(status) => return status,
    };
    let idle = match idle_of(mode.idle) {
        Ok(idle) => idle,
        Err(status) => return status,
    };
    let Some(record) = mode.record.clone() else {
        // clap holds --listen to a --record.
        return exit::USAGE;
    };
    let daemon = Daemon {
        socket,
        record,
        idle,
    };
    daemon.run(|| {
        // The subreaper of everything its turns start, which it collects as it goes: a daemon
        // a turn's program forked off is still one the cog may take a descriptor of, as Yama
        // asks, and never a zombie of nobody's.
        #[cfg(target_os = "linux")]
        // SAFETY: prctl with integer arguments.
        if unsafe { libc::prctl(libc::PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) } != 0 {
            return Err(format!(
                "cannot collect what its turns leave behind: {}",
                io::Error::last_os_error()
            ));
        }
        let start = Start {
            kind: Role::Cog,
            exports: None,
            about: crate::anchor::listen::anchor_about(),
            ops: None,
        };
        let wiring = Wiring {
            psk: wiring::psk(),
            p2p: Some(wiring::p2p()),
            // Never called: each channel's edges are delivered to its own operations.
            deliver: Arc::new(|_| Box::pin(async {})),
        };
        let wired = Arc::new(|wiring: &Wiring| {
            let channel = crate::cog::turn::CogOps::new();
            let deliver = {
                let channel = Arc::clone(&channel);
                Arc::new(move |edge| channel.deliver(edge))
            };
            let ops: Arc<dyn crate::node::control::Ops> = Arc::new(channel);
            let wiring = Wiring {
                deliver,
                ..wiring.clone()
            };
            (ops, wiring)
        });
        Ok(Hosted {
            many: Many::wired(start, wiring, wired),
            stop: Box::new(Many::end_all),
            reaps: true,
            greeted: true,
        })
    })
}

/// Writes `error: <said>` and usage to standard error, as argparse's `parser.error` does, and
/// returns 2.
pub(crate) fn usage(said: &str) -> i32 {
    use clap::CommandFactory;
    let mut line = crate::cli::Cli::command();
    line.build();
    let error = match line.find_subcommand_mut("cog") {
        Some(cog) => cog.error(clap::error::ErrorKind::ValueValidation, said),
        None => line.error(clap::error::ErrorKind::ValueValidation, said),
    };
    let _ = error.print();
    exit::USAGE
}

/// The session was interrupted from the keyboard (Python's `KeyboardInterrupt`): what the
/// supervisor returns, bare or inside an `io::Error`, for the turn to end 130. Its own kind
/// rather than `EINTR`, which any call may return without anybody pressing ^C.
#[derive(Debug, thiserror::Error)]
#[error("interrupted")]
pub struct Interrupted;

/// Runs a turn with a target: the agent, against the target `client` reaches, in `seat`, sent
/// `signals`, its virtual home one of `homes`; returns its own status.
pub fn turn(
    config: &AnchorConfig,
    client: Arc<RemoteClient>,
    seat: &Seat,
    signals: &Signals,
    homes: &Lodgings,
) -> anyhow::Result<i32> {
    let stdio = seat
        .stdio
        .ok_or_else(|| anyhow::anyhow!("a turn runs on streams of its own"))?;
    // Answered before a mirror is so much as looked at: driving the CLI on the target needs
    // no ptrace and no shadow.
    let ran = if config.native {
        crate::cog::drive::drive(
            config,
            &config.command,
            &client,
            stdio,
            &seat.environ(),
            signals,
            seat.started.as_deref(),
        )
    } else if config.elsewhere().map_err(anyhow::Error::msg)? {
        // The controller starts a harness on another machine there, as a cog of its own.
        anyhow::bail!("the harness must be local here: the controller places a harness elsewhere")
    } else {
        supervise(config, client, seat, homes)
    };
    match ran {
        Err(why) if is_interrupted(&why) => Ok(exit::INTERRUPTED),
        Err(why) => match why.downcast_ref::<io::Error>() {
            Some(error) => Err(anyhow::anyhow!(os_said(error, None))),
            None => Err(why),
        },
        ok => ok,
    }
}

fn is_interrupted(why: &anyhow::Error) -> bool {
    let inner = why.downcast_ref::<io::Error>().and_then(io::Error::get_ref);
    why.is::<Interrupted>() || inner.is_some_and(|inner| inner.is::<Interrupted>())
}

#[cfg(not(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
)))]
fn supervise(
    _: &AnchorConfig,
    _: Arc<RemoteClient>,
    _: &Seat,
    _: &Lodgings,
) -> anyhow::Result<i32> {
    anyhow::bail!(UNSUPERVISABLE)
}

/// Builds the virtual home, runs the supervised turn in it, and takes it away again whatever
/// became of the turn.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
fn supervise(
    config: &AnchorConfig,
    client: Arc<RemoteClient>,
    seat: &Seat,
    homes: &Lodgings,
) -> anyhow::Result<i32> {
    let Some(spec) = &config.home else {
        return supervised::supervised(config, None, client, seat);
    };
    // Judged as it is walled in here, the mirror drawn as the workspace is.
    let (_, mirror) = supervised::mirror(config)?;
    let (home, fence) = homes
        .lodge(
            spec,
            config.fence.as_ref().filter(|fence| !fence.open()),
            |fence| {
                fence
                    .beside(&mirror, &crate::fence::wrap::home())
                    .landlocked()
                    .map_err(|why| crate::fence::policy::spelled(&why))
            },
            crate::cog::homes::Answers::of(config.maps.clone(), config.redirects.clone()),
        )
        .map_err(|why| anyhow::anyhow!("{why}"))?;
    let mut config = config.clone();
    config.fence = fence.or(config.fence);
    (config.maps, config.redirects) = home.answers();
    let ran = if seat
        .started
        .as_ref()
        .is_some_and(|started| started.is_ended())
    {
        Err(Interrupted.into())
    } else {
        supervised::supervised(&config, Some(&home), client, seat)
    };
    if let Err(why) = home.leave() {
        if ran.is_ok() {
            return Err(why.into());
        }
        tracing::warn!("cannot take the virtual home away: {why}");
    }
    ran
}

/// What the supervised arrangement needs, which is Linux's alone.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
mod supervised {
    use std::ffi::OsString;
    use std::io;
    use std::path::{Path, PathBuf};
    use std::sync::Arc;

    use super::{UNMIRRORED, os_said};
    use crate::client::RemoteClient;
    use crate::cog::config::{AnchorConfig, abspath};
    use crate::cog::homes::Lodged;
    use crate::cog::lending;
    use crate::cog::netproxy::NetProxy;
    use crate::cog::policy::head;
    use crate::cog::router::{Layout, Router, RouterConfig};
    use crate::cog::shadow::{Root, ShadowTree, prepare_shadow_root};
    use crate::cog::statepaths;
    use crate::cog::supervisor::{Launch, Options, Supervisor};
    use crate::cog::walls::{Walls, told};
    use crate::fence::seat::{Seat, overlay};
    use crate::proto::path_within;

    /// The mirror of the workspace: the name it was given, and the one the kernel has for it.
    ///
    /// The latter is what it goes by: where a process is, is read back as that name, and a
    /// command started in a mirror named otherwise would land outside it. The name it was given
    /// is the other name it answers to.
    pub fn mirror(config: &AnchorConfig) -> io::Result<(String, String)> {
        let named = abspath(config.shadow.as_deref().unwrap_or(&config.workspace))?;
        let real = realpath(&named);
        Ok((named, real))
    }

    /// `_supervised` (anchor.py:599-750): the agent here, supervised.
    pub fn supervised(
        config: &AnchorConfig,
        home: Option<&Lodged>,
        client: Arc<RemoteClient>,
        seat: &Seat,
    ) -> anyhow::Result<i32> {
        let workspace = config.workspace.as_str();
        // Named on the command line right after the CLI's own name, for one no variable moves.
        let Some((program, arguments)) = config.command.split_first() else {
            anyhow::bail!("no agent given");
        };
        let mut line: Vec<OsString> = vec![program.clone()];
        line.extend_from_slice(home.map(Lodged::argv).unwrap_or_default());
        line.extend_from_slice(arguments);
        let agent = statepaths::resolve(&line)?;
        let kept: Vec<String> = home
            .map(|home| vec![home.dir().to_string_lossy().into_owned()])
            .unwrap_or_default();
        let (named, shadow_root) = mirror(config)?;
        let started_in = started_in(config, &shadow_root)?;
        let absolute = |pairs: &[(String, String)]| {
            pairs
                .iter()
                .map(|(named, instead)| Ok((abspath(named)?, abspath(instead)?)))
                .collect::<io::Result<Vec<(String, String)>>>()
        };
        let redirects = absolute(&config.redirects)?;
        let maps = absolute(&config.maps)?;
        let router = Arc::new(Router::new(RouterConfig {
            layouts: vec![Layout {
                shadow: PathBuf::from(&shadow_root),
                workspace: workspace.to_owned(),
            }],
            aliases: aliases(&shadow_root, &named),
            local_paths: agent
                .state
                .iter()
                .chain(&kept)
                .cloned()
                .chain(
                    config
                        .local_paths
                        .iter()
                        .map(|path| abspath(path))
                        .collect::<io::Result<Vec<_>>>()?,
                )
                // What a path is answered with is this machine's business; a pattern's is the
                // directory it is in, which every path it answers is under.
                .chain(redirects.iter().chain(&maps).map(|(_, instead)| {
                    let at = head(instead);
                    if at == *instead { at } else { dirname(&at) }
                }))
                .collect(),
            local_programs: agent
                .programs
                .iter()
                .chain(&kept)
                .cloned()
                .chain(
                    config
                        .local_execs
                        .iter()
                        .map(|path| abspath(path))
                        .collect::<io::Result<Vec<_>>>()?,
                )
                .collect(),
            redirects: redirects.clone(),
            maps: maps.clone(),
        }));
        // The machine it mirrors, by its destination: what ssh is told on the way there is
        // not another machine, and a mirror is not refused for being told it.
        let mut destination = config.target.clone();
        destination.options.clear();
        let root = prepare_shadow_root(
            Path::new(&shadow_root),
            config.force,
            &destination.describe(),
        )
        .map_err(|why| {
            // A directory that is somebody's, or another target's mirror, says what to do
            // about it in its own words; anything else is this machine's filesystem.
            if why.kind() == io::ErrorKind::AlreadyExists {
                anyhow::Error::from(why)
            } else {
                anyhow::anyhow!(unmirrored(&shadow_root, &why))
            }
        })?;

        turn(
            config,
            &agent,
            home,
            &client,
            router,
            root,
            &shadow_root,
            &started_in,
            &[redirects, maps].concat(),
            seat,
        )
    }

    /// The turn itself, once the target is reached.
    #[allow(clippy::too_many_arguments)]
    fn turn(
        config: &AnchorConfig,
        agent: &statepaths::Resolved,
        home: Option<&Lodged>,
        client: &Arc<RemoteClient>,
        router: Arc<Router>,
        root: Root,
        shadow_root: &str,
        started_in: &str,
        redirects: &[(String, String)],
        seat: &Seat,
    ) -> anyhow::Result<i32> {
        let net = if config.net_remote {
            Some(NetProxy::new(client.clone(), &config.net_allow)?)
        } else {
            None
        };
        // Shared with every other turn working in the same mirror.
        let shadow = Arc::new(ShadowTree::new(
            client.clone(),
            router.clone(),
            root,
            config.force,
        ));
        // The one directory the mirror cannot be asked about first is the one the agent is
        // started in: the `chdir` happens in the forked child, before anything may talk to the
        // target. So it is made here and left empty, for the agent's first look to fill in,
        // and the child enters what was made.
        let entered = shadow.make_directory(Path::new(started_in))?;
        let mut env: Vec<(OsString, OsString)> = seat.environ();
        if let Some(home) = home {
            home.over(&mut env);
        }
        for (name, value) in [
            ("HUMANIZE", env!("CARGO_PKG_VERSION").to_owned()),
            ("HUMANIZE_TARGET", config.target.describe()),
            ("PWD", started_in.to_owned()),
            // Agents surface this to the model; being explicit beats it guessing.
            ("HUMANIZE_WORKSPACE", config.workspace.clone()),
        ] {
            overlay(&mut env, name.into(), value.into());
        }
        if !config.paths.is_empty() {
            // `--path`: put first, ahead of whatever this machine's `PATH` already says, but
            // behind the turn's own directory, which `--callbacks` puts ahead of every one.
            let rest = env
                .iter()
                .find(|(name, _)| name == "PATH")
                .map(|(_, value)| value.to_string_lossy().into_owned())
                .unwrap_or_else(|| "/usr/bin:/bin".to_owned());
            let own = seat
                .callback
                .as_ref()
                .and_then(|socket| socket.path().parent())
                .map(|dir| dir.to_string_lossy().into_owned());
            let mut first: Vec<String> = own.iter().cloned().collect();
            first.extend(config.paths.iter().cloned());
            let rest = rest.split(':').filter(|one| own.as_deref() != Some(*one));
            let path: Vec<String> = first.into_iter().chain(rest.map(str::to_owned)).collect();
            overlay(&mut env, "PATH".into(), path.join(":").into());
        }
        let (walls, said) = walled(config.fence.as_ref(), Path::new(shadow_root))?;
        if let Some(walls) = &walls {
            // A supervised agent is walled in here by Landlock, whatever fences its commands on
            // the target: said by the supervisor once the walls are up.
            env = walls.environ_over(env);
        }
        let launch = Launch {
            program: agent.program.clone(),
            argv: agent.argv.clone(),
            env,
            cwd: PathBuf::from(started_in),
            entered: Some(Arc::new(entered)),
            stdio: seat.stdio,
            terminal: seat.terminal,
        };
        let options = Options {
            started: seat.started.clone(),
            alone: false,
            private: config.private.clone(),
            writes: walls.as_ref().is_none_or(|walls| walls.writes),
            fence: said,
            walls,
            stage: None,
        };
        tracing::info!(
            "running {} against {}",
            agent.program.display(),
            config.target.describe()
        );
        // A sign-in that refreshes itself, answered here in place, is held for the turn's
        // length beside every other turn here using it -- and so never while a copy of it is
        // out on another machine. Files only: a directory answered may be the CLI's sessions.
        let answered: Vec<PathBuf> = lending::refreshing(
            &redirects
                .iter()
                .map(|(_, instead)| PathBuf::from(instead))
                .collect::<Vec<_>>(),
            false,
        )
        .into_iter()
        .collect();
        let _held = lending::lent(&answered, false)?;
        let supervisor = Supervisor::new(launch, client.clone(), router, shadow, net, options);
        Ok(supervisor.run()?)
    }

    /// The walls a supervised agent is put in on this machine, and what the target is told of
    /// its fence with every command: walls only for a fence that holds something here, and its
    /// rules all the same for one open here alone, which the target draws again as its own
    /// user, for whom they may hold something.
    fn walled(
        fence: Option<&crate::fence::Fence>,
        mirror: &Path,
    ) -> io::Result<(Option<Walls>, Option<serde_json::Value>)> {
        let walls = fence
            .filter(|fence| !fence.open())
            .map(|fence| Walls::around(fence, mirror))
            .transpose()?;
        let said = match &walls {
            Some(walls) => Some(walls.told.clone()),
            None => fence.map(told).transpose()?,
        };
        Ok((walls, said))
    }

    /// Where the agent starts: the mirror of `--chdir`, which must be inside the workspace.
    fn started_in(config: &AnchorConfig, shadow_root: &str) -> anyhow::Result<String> {
        let workspace = config.workspace.as_str();
        let Some(chdir) = config.chdir.as_deref() else {
            return Ok(shadow_root.to_owned());
        };
        let under = abspath(chdir)?;
        if under == workspace {
            return Ok(shadow_root.to_owned());
        }
        match under.strip_prefix(&format!("{}/", workspace.trim_end_matches('/'))) {
            Some(below) => Ok(format!("{}/{below}", shadow_root.trim_end_matches('/'))),
            None => anyhow::bail!("{under} is not inside {workspace}"),
        }
    }

    /// `_aliases` (anchor.py:753-789): the mirror's given name where a link makes it another
    /// name than the kernel's; nothing for one nested in the other.
    fn aliases(shadow_root: &str, named: &str) -> Vec<(String, String)> {
        if path_within(shadow_root, named, false).is_none()
            && path_within(named, shadow_root, false).is_none()
        {
            vec![(named.to_owned(), shadow_root.to_owned())]
        } else {
            Vec::new()
        }
    }

    /// `_unmirrored`: the copy of the workspace that could not be made, in words of its own,
    /// since `Permission denied` alone reads like a refused credential.
    fn unmirrored(path: &str, why: &io::Error) -> String {
        let said = os_said(why, None);
        let said = said
            .strip_prefix("[Errno ")
            .and_then(|rest| rest.split_once("] "))
            .map_or(said.as_str(), |(_, message)| message);
        format!("{UNMIRRORED} {path}: {said}")
    }

    /// `os.path.dirname`.
    fn dirname(path: &str) -> String {
        match path.rfind('/') {
            Some(0) => "/".into(),
            Some(cut) => path[..cut].into(),
            None => String::new(),
        }
    }

    /// `os.path.realpath` of an absolute path that need not exist: each link on the way
    /// followed, a dangling one too, and what is not there yet kept as written.
    fn realpath(path: &str) -> String {
        let mut hops = 0;
        resolved(PathBuf::from("/"), Path::new(path), &mut hops)
            .to_string_lossy()
            .into_owned()
    }

    /// `rest` resolved against `at`, link by link; past 40 links one is taken as written.
    fn resolved(mut at: PathBuf, rest: &Path, hops: &mut u32) -> PathBuf {
        use std::path::Component;
        for part in rest.components() {
            match part {
                Component::RootDir => at = PathBuf::from("/"),
                Component::ParentDir => {
                    at.pop();
                }
                Component::Normal(name) => {
                    let next = at.join(name);
                    match std::fs::read_link(&next) {
                        Ok(leads) if *hops < 40 => {
                            *hops += 1;
                            at = resolved(at, &leads, hops);
                        }
                        _ => at = next,
                    }
                }
                Component::CurDir | Component::Prefix(_) => {}
            }
        }
        at
    }

    #[cfg(test)]
    mod tests {
        use super::*;

        #[test]
        fn a_mirror_not_yet_made_is_named_by_what_of_it_is_there() {
            let dir = tempfile::tempdir().unwrap();
            let real = std::fs::canonicalize(dir.path()).unwrap();
            let link = real.join("link");
            std::os::unix::fs::symlink(&real, &link).unwrap();
            let asked = format!("{}/not/yet", link.display());
            assert_eq!(realpath(&asked), format!("{}/not/yet", real.display()));
            // A link to what is not there yet is followed all the same.
            let dangling = real.join("dangling");
            std::os::unix::fs::symlink(real.join("later"), &dangling).unwrap();
            assert_eq!(
                realpath(&format!("{}/m", dangling.display())),
                format!("{}/later/m", real.display())
            );
        }

        #[test]
        fn a_fence_open_here_alone_puts_no_wall_up_here_and_is_told_to_the_target() {
            let fence = crate::fence::Fence::loads(
                r#"{"write":["/"],"drawn":[["/","read"],["~","write"]]}"#,
            )
            .unwrap();
            assert!(fence.open());
            let (walls, said) = walled(Some(&fence), Path::new("/m")).unwrap();
            assert!(walls.is_none());
            let said = said.unwrap();
            assert_eq!(
                said["rules"],
                serde_json::json!([["/", "read"], ["~", "write"]])
            );
            assert_eq!(said["online"], serde_json::json!(true));
            assert!(walled(None, Path::new("/m")).unwrap().1.is_none());
        }

        #[test]
        fn a_copy_that_cannot_be_made_says_where_and_why() {
            let why = io::Error::from_raw_os_error(libc::EACCES);
            assert_eq!(
                unmirrored("/m", &why),
                "cannot keep the local copy of the work at /m: Permission denied"
            );
            assert_eq!(dirname("/a/b"), "/a");
            assert_eq!(dirname("/a"), "/");
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_interruption_is_told_from_a_failure() {
        assert!(is_interrupted(&anyhow::Error::from(Interrupted)));
        let inside = io::Error::other(Interrupted);
        assert!(is_interrupted(&anyhow::Error::from(inside)));
        let eintr = io::Error::from_raw_os_error(libc::EINTR);
        assert!(!is_interrupted(&anyhow::Error::from(eintr)));
        assert!(!is_interrupted(&anyhow::anyhow!("nope")));
    }
}
