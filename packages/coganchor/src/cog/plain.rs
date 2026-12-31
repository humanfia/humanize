//! A plain turn: a program run on this machine as it is -- no target, no mirror -- held by
//! the cog to its fence and answered its credentials. What every turn the controller runs here
//! with no target is: a turn of the shared cog ([`run_seated`]), in a seat of its own; or, as
//! `coganchor cog --plain`, a process of its own that stands for the program ([`main`]), which
//! is what `procs.run` and the supervision inside a bubblewrap wall run.
//!
//! What holds it depends on what it is given:
//!
//! * Nothing: `cog --plain` becomes the program (`exec`), and is no process of its own; a turn's
//!   program is forked and waited for.
//! * A fence (`--fence`, `--sandbox`): the program is forked and walled in as
//!   [`crate::fence::wrap::run_seated`] walls it -- Landlock with the socket filter and the
//!   `bind`/`listen` filter answered here, bubblewrap where Landlock cannot hold it or
//!   `--sandbox` names it, Seatbelt on a Mac -- with the proxy served here and signals passed on.
//! * Redirects (`--map`, `--redirect`): Linux only. The program is supervised as a mirrored
//!   agent is ([`crate::cog::supervisor::Supervisor::here`]), with nothing to mirror: only the
//!   paths it names that a redirect answers are rewritten, a mapped one's reads from a staged
//!   copy. Walled in by the same supervisor where a fence Landlock holds is given too; where
//!   bubblewrap puts the fence up, the supervision is a plain cog of its own inside it.
//!
//! A turn's program is given a virtual home (`--home`) the cog builds outside the fence and lets
//! through it ([`housed`]).
//!
//! Everything the program started goes with it: what is still running when it ends is killed,
//! whatever session it put itself in -- a supervised process cannot outlive its supervisor.
//! Its status is the program's own, or 128 plus the signal that ended it; 126 where the fence
//! cannot be put up, 127 where the program cannot be run.
//!
//! `cog --plain` stands for its program with this process's own environment and directory, or
//! with those a pipe hands it (`--seat`), which is how `procs.run` starts it: from `/` and with
//! no environment but what names the stores of whoever starts it ([`seat::naming`]), the cog
//! taking what it reads of its own from the handed one ([`owned`]).

use std::ffi::OsString;
use std::path::PathBuf;

use crate::cli::{CogArgs, CogMode};
use crate::cog::homes::{Answers, Homeless, Lodgings, Virtual};
use crate::exit;
use crate::fence::seat::{self, Ended, Seat};
use crate::fence::{Fence, Sandbox};

/// What a plain cog reads of its own environment rather than of its program's: where it makes
/// its scratch and keeps its copies (`TMPDIR`, `TEMP`, `TMP`), where its machine directory is
/// (`XDG_RUNTIME_DIR`), the `PATH` it looks the program and `bwrap` up on, and its `HOME`. A cog
/// handed its program's seat (`--seat`) takes these from it ([`owned`]).
const OWN: [&str; 6] = ["PATH", "HOME", "TMPDIR", "TEMP", "TMP", "XDG_RUNTIME_DIR"];

/// The directory `cwd` a seat names, as the cog standing in it would find itself: the kernel's
/// own name for it, which a relative path is taken against ([`main`]); as named where it cannot
/// be resolved, the program then failing to start there.
fn physical(cwd: PathBuf) -> PathBuf {
    std::fs::canonicalize(&cwd).unwrap_or(cwd)
}

/// What of [`OWN`] a cog handed `env`, its program's, takes as its own: each as the program has
/// it, but a temporary directory that is empty or relative left out, as one unset: the cog
/// stands at `/`, where a relative one would name another place. `None` for one the cog is to be
/// without.
fn owned(env: &[(OsString, OsString)]) -> Vec<(&'static str, Option<OsString>)> {
    OWN.iter()
        .map(|name| {
            let value = env
                .iter()
                .find(|(one, _)| one == name)
                .map(|(_, value)| value);
            let temporary = crate::transport::road::TEMPORARY_VARIABLES.contains(name);
            let taken = value
                .filter(|value| !(temporary && !std::path::Path::new(value).is_absolute()))
                .cloned();
            (*name, taken)
        })
        .collect()
}

/// What runs one plain cog: its program and what holds it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Plain {
    pub fence: Option<Fence>,
    pub sandbox: Sandbox,
    /// `--map FROM=TO`: credentials, a read of which may be answered with a copy.
    pub maps: Vec<(String, String)>,
    /// `--redirect FROM=TO`: what is answered with the file itself, always.
    pub redirects: Vec<(String, String)>,
    /// `--stage DIR`: where copies of what `--map` answers are kept, walled in by nothing.
    pub stage: Option<PathBuf>,
    /// `--home`: the virtual home a turn's program runs with ([`housed`]).
    pub home: Option<Virtual>,
    pub command: Vec<OsString>,
}

impl Plain {
    /// What a `--plain` command line says, or why it is refused, with the status that says
    /// so: a usage error, or a fence that cannot be read ([`exit::UNFENCED`]), which is never
    /// a program run unfenced.
    pub fn of(args: &CogArgs) -> Result<Plain, (i32, String)> {
        let usage = |why: String| (exit::USAGE, why);
        let defaults = CogArgs::default();
        let held_elsewhere = args.target != "local"
            || args.harness != "local"
            || args.workspace.is_some()
            || args.remote_path.is_some()
            || args.shadow.is_some()
            || !args.local_paths.is_empty()
            || !args.local_execs.is_empty()
            || args.chdir.is_some()
            || !args.private.is_empty()
            || (args.net != "local" && args.net != defaults.net)
            || !args.net_allow.is_empty()
            || args.force
            || args.native
            || !args.hushes.is_empty()
            || !args.projects.is_empty()
            || !args.brings.is_empty()
            || !args.tell.is_empty()
            || !args.installs.is_empty()
            || !args.paths.is_empty()
            || !args.target_paths.is_empty();
        if held_elsewhere {
            return Err(usage(
                "a plain cog runs its program here as it is: it takes --fence, --sandbox, --map, \
                 --redirect, --stage and --home alone"
                    .into(),
            ));
        }
        let mut command = args.command.clone();
        if command.first().is_some_and(|first| first == "--") {
            command.remove(0);
        }
        if command.is_empty() {
            return Err(usage(
                "no program given; try `coganchor cog --plain --fence=... -- claude`".into(),
            ));
        }
        let maps = pairs("map", &args.maps).map_err(usage)?;
        let redirects = pairs("redirect", &args.redirects).map_err(usage)?;
        let stage = match args.stage.as_deref() {
            None => None,
            Some(stage) if stage.starts_with('/') => Some(PathBuf::from(stage)),
            Some(stage) => {
                return Err(usage(format!(
                    "unsupported stage '{stage}'; expected an absolute path"
                )));
            }
        };
        let home = args
            .home
            .as_deref()
            .filter(|home| !home.is_empty())
            .map(Virtual::loads)
            .transpose()
            .map_err(usage)?;
        // An open fence holds nothing, so it needs nothing to put it up: it is as none.
        let fence = args
            .fence
            .as_deref()
            .map(Fence::loads)
            .transpose()
            .map_err(|why| (exit::UNFENCED, why))?
            .filter(|fence| !fence.open())
            // Its scratch, where named relative, taken against the directory the program is in,
            // as every other path of it is.
            .map(|fence| Fence {
                tmp: if fence.tmp.is_empty() || fence.tmp.starts_with('/') {
                    fence.tmp.clone()
                } else {
                    crate::fence::policy::absolute(&fence.tmp)
                },
                ..fence
            });
        Ok(Plain {
            fence,
            sandbox: Sandbox::of(args.sandbox.as_deref()),
            maps,
            redirects,
            stage,
            home,
            command,
        })
    }

    /// Whether a path of the program's is answered with another.
    pub fn answers(&self) -> bool {
        !self.maps.is_empty() || !self.redirects.is_empty()
    }

    /// The command line of a plain cog answering this one's paths alone, around the same
    /// program, keeping the copies it answers reads with in `stage`: what is run inside a wall
    /// bubblewrap puts up, told where they go rather than left to choose as a cog walled in by
    /// nothing chooses.
    pub fn answering(&self, me: OsString, stage: &str) -> Vec<OsString> {
        let mut line: Vec<OsString> = vec![me, "cog".into(), "--plain".into()];
        for (key, held) in [("map", &self.maps), ("redirect", &self.redirects)] {
            for (named, instead) in held {
                line.push(format!("--{key}={named}={instead}").into());
            }
        }
        line.push(format!("--stage={stage}").into());
        line.push("--".into());
        line.extend(self.command.iter().cloned());
        line
    }
}

/// Each `FROM=TO` of `--key`, split at the first `=` with an absolute path after it.
fn pairs(key: &str, said: &[String]) -> Result<Vec<(String, String)>, String> {
    said.iter()
        .map(|one| match one.find("=/").map(|at| one.split_at(at)) {
            Some((named, instead)) if named.starts_with('/') => {
                Ok((named.to_owned(), instead[1..].to_owned()))
            }
            _ => Err(format!(
                "unsupported {key} '{one}'; expected FROM=TO, two absolute paths"
            )),
        })
        .collect()
}

/// The turn options `coganchor cog --plain` says.
pub fn args_of(mode: &CogMode) -> Result<CogArgs, String> {
    let mut words = vec!["--plain".to_owned()];
    if let Some(fence) = &mode.fence {
        words.push(format!("--fence={fence}"));
    }
    if let Some(sandbox) = &mode.sandbox {
        words.push(format!("--sandbox={sandbox}"));
    }
    words.extend(mode.maps.iter().map(|map| format!("--map={map}")));
    words.extend(mode.redirects.iter().map(|one| format!("--redirect={one}")));
    if let Some(stage) = &mode.stage {
        words.push(format!("--stage={stage}"));
    }
    crate::cog::options::parsed(&words, &mode.command)
}

/// Runs `coganchor cog --plain`, returning the program's status.
pub fn main(mode: &CogMode) -> i32 {
    // The program's environment and directory, where a pipe hands them over: what the cog
    // reads of an environment and a directory while it sets the program up is then the
    // program's, as a turn's is.
    let told = seat::naming();
    let is_handed = mode.seat.is_some();
    let seat = match mode.seat.map(seat::handed).transpose() {
        Ok(handed) => handed.map_or_else(Seat::own, |(env, cwd)| {
            let cwd = physical(cwd);
            for (name, _) in &told {
                // Said for what the fence keeps out alone.
                // SAFETY: as below.
                unsafe { std::env::remove_var(name) };
            }
            // What the cog reads of its own environment -- the `PATH` it looks the program and
            // `bwrap` up on, where it makes its scratch -- is then the program's too.
            for (name, value) in owned(&env) {
                // SAFETY: before this mode starts any thread, as this process's first acts do.
                unsafe {
                    match value {
                        Some(value) => std::env::set_var(name, value),
                        None => std::env::remove_var(name),
                    }
                }
            }
            Seat {
                env: Some(env),
                cwd: Some(cwd),
                ..Seat::own()
            }
        }),
        Err(why) => {
            eprintln!("hmz: cannot take the program's environment: {why}");
            return exit::FAILED;
        }
    };
    let beside = if is_handed {
        seat::Beside::Told(told)
    } else {
        seat::Beside::Own
    };
    let _held = seat::hold_beside(seat.env.clone(), seat.cwd.clone(), beside);
    let args = match args_of(mode) {
        Ok(args) => args,
        Err(why) => {
            eprintln!("{why}");
            return exit::USAGE;
        }
    };
    let plain = match Plain::of(&args) {
        Ok(plain) => plain,
        Err((exit::UNFENCED, why)) => {
            eprintln!("coganchor cog: {why}");
            return exit::UNFENCED;
        }
        Err((_, why)) => return super::run::usage(&why),
    };
    run(&plain, &seat)
}

/// Runs the program as `plain` holds it, in `seat`, this process standing for it.
pub fn run(plain: &Plain, seat: &Seat) -> i32 {
    match (&plain.fence, plain.answers()) {
        (None, false) => become_it(&plain.command, seat),
        _ => run_seated(plain, seat).status(),
    }
}

/// Runs the program as `plain` holds it, in `seat`: how it ended. A program that cannot be
/// run at all, unheld, is 127 with why on its standard error.
pub fn run_seated(plain: &Plain, seat: &Seat) -> Ended {
    match (&plain.fence, plain.answers()) {
        (None, false) => match spawned(&plain.command, seat) {
            Ok(ended) => ended,
            Err(why) => {
                said(
                    seat,
                    &format!(
                        "hmz: cannot run {}: {}",
                        plain.command[0].to_string_lossy(),
                        crate::cog::config::os_said(&why, None)
                    ),
                );
                Ended::Code(exit::NOT_INSTALLED)
            }
        },
        (Some(fence), false) => fenced(fence, plain.sandbox, &plain.command, seat),
        (_, true) => answered(plain, seat),
    }
}

/// Runs the program by `run`, as `plain` holds it and in `seat`, with the virtual home it is given
/// where it is given one: built by what its fence lets it reach, let through that fence, and
/// written back or left for the next turn once the program has ended. It does not run without.
pub fn housed(
    mut plain: Plain,
    seat: &Seat,
    homes: &Lodgings,
    run: impl FnOnce(&Plain, &Seat) -> Ended,
) -> Ended {
    let Some(spec) = plain.home.take() else {
        return run(&plain, seat);
    };
    let sandbox = plain.sandbox;
    let lodged = homes.lodge(
        &spec,
        plain.fence.as_ref(),
        |fence| fence.prepared(sandbox).map(|(_, held, _)| held),
        Answers::of(plain.maps.clone(), plain.redirects.clone()),
    );
    let (lodged, fence) = match lodged {
        Ok(lodged) => lodged,
        Err(why) => {
            said(seat, &format!("coganchor cog: {why}"));
            return Ended::Code(match why {
                Homeless::Unfenced(_) => exit::UNFENCED,
                Homeless::Unbuilt(_) => exit::FAILED,
            });
        }
    };
    plain.fence = fence;
    (plain.maps, plain.redirects) = lodged.answers();
    plain.command.splice(1..1, lodged.argv().iter().cloned());
    let mut env = seat.environ();
    lodged.over(&mut env);
    let seat = Seat {
        env: Some(env),
        ..seat.clone()
    };
    let ended = if seat
        .started
        .as_ref()
        .is_some_and(|started| started.is_ended())
    {
        // Ended while its home was built: never started.
        Ended::Signal(libc::SIGKILL)
    } else {
        run(&plain, &seat)
    };
    if let Err(why) = lodged.leave() {
        tracing::warn!("cannot take the virtual home away: {why}");
    }
    ended
}

/// The program unheld, in `seat`, waited for; why it could not be started.
pub fn spawned(command: &[OsString], seat: &Seat) -> std::io::Result<Ended> {
    let mut line = std::process::Command::new(&command[0]);
    line.args(&command[1..]).env_clear().envs(seat.environ());
    seat.seat(&mut line)?;
    let forking = crate::fence::seat::forking();
    let spawned = line.spawn();
    drop(forking);
    // The seat's streams as this process holds them for the program: it has its own.
    drop(line);
    let mut child = spawned?;
    seat.tell(child.id() as libc::pid_t);
    // By its pid alone, as `std` waits.
    let waited = child.wait();
    seat.reaped();
    Ok(match waited {
        Ok(status) => {
            use std::os::unix::process::ExitStatusExt;
            Ended::of_raw(status.into_raw())
        }
        Err(_) => Ended::Code(exit::FAILED),
    })
}

/// Writes `line` where the program's standard error is: the seat's, or this process's.
fn said(seat: &Seat, line: &str) {
    match seat.stdio {
        Some(fds) => {
            let line = format!("{line}\n");
            // SAFETY: writing a buffer to a descriptor the seat holds open.
            unsafe { libc::write(fds[2], line.as_ptr().cast(), line.len()) };
        }
        None => eprintln!("{line}"),
    }
}

/// This process, replaced by the program: with the environment and in the directory `seat` was
/// handed, where it was, else this process's own as they are.
fn become_it(command: &[OsString], seat: &Seat) -> i32 {
    use std::os::unix::process::CommandExt;
    let mut line = std::process::Command::new(&command[0]);
    line.args(&command[1..]);
    if let Some(env) = &seat.env {
        line.env_clear().envs(env.iter().cloned());
    }
    if let Some(cwd) = &seat.cwd {
        line.current_dir(cwd);
    }
    let why = line.exec();
    eprintln!(
        "hmz: cannot run {}: {}",
        command[0].to_string_lossy(),
        crate::cog::config::os_said(&why, None)
    );
    exit::NOT_INSTALLED
}

/// The program inside `fence`, waited for.
fn fenced(fence: &Fence, sandbox: Sandbox, command: &[OsString], seat: &Seat) -> Ended {
    // Refused rather than run without it: a program the fence was meant to hold, run
    // unfenced, would be one reaching whatever it liked while the flow believed it held.
    match crate::fence::wrap::run_seated(fence, command, sandbox, seat) {
        Ok(ended) => ended,
        Err(why) => {
            said(seat, &format!("coganchor cog: {why}"));
            Ended::Code(exit::UNFENCED)
        }
    }
}

#[cfg(not(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
)))]
fn answered(_: &Plain, seat: &Seat) -> Ended {
    // Refused rather than run with the credentials of whoever is at this machine.
    said(
        seat,
        "coganchor cog: nothing could supervise it: answering a program's paths needs Linux on \
         x86-64 or aarch64",
    );
    Ended::Code(exit::FAILED)
}

/// The program supervised for its redirects, inside its fence where it has one.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
fn answered(plain: &Plain, seat: &Seat) -> Ended {
    use std::sync::Arc;

    use crate::cog::lending;
    use crate::cog::router::{Router, RouterConfig};
    use crate::cog::supervisor::{Launch, Options, Supervisor};
    use crate::cog::walls::Walls;
    use crate::fence::Prepared;

    let prepared = match plain
        .fence
        .as_ref()
        .map(|fence| fence.prepared(plain.sandbox))
    {
        None => None,
        // Said once the walls are up, which the supervisor tells.
        Some(Ok((Prepared::Landlock(grants, terminals), held, _))) => {
            Some((held, grants, terminals))
        }
        // A wall this process cannot put up around a child it traces: the supervision is
        // a plain cog of its own, inside it.
        Some(Ok((_, fence, _))) => {
            let me = match crate::transport::ship::my_path() {
                Ok(me) => me.into_os_string(),
                Err(why) => {
                    said(seat, &format!("hmz: cannot find this program: {why}"));
                    return Ended::Code(exit::FAILED);
                }
            };
            // Its copies kept where the fence keeps them, or else in the scratch the wall
            // gives the program, as Landlock's walls keep them: made here, to be named.
            let scratch = match crate::fence::wrap::Scratch::of(&fence) {
                Ok(scratch) => scratch,
                Err(why) => {
                    said(seat, &format!("coganchor cog: {why}"));
                    return Ended::Code(exit::UNFENCED);
                }
            };
            let fence = Fence {
                tmp: scratch.path.clone(),
                ..fence
            };
            let stage = if fence.stage.is_empty() {
                &fence.tmp
            } else {
                &fence.stage
            };
            return fenced(&fence, Sandbox::Bwrap, &plain.answering(me, stage), seat);
        }
        Some(Err(why)) => {
            said(seat, &format!("coganchor cog: {why}"));
            return Ended::Code(exit::UNFENCED);
        }
    };
    let mut env: Vec<(OsString, OsString)> = seat.environ();
    let Some(program) = found(&plain.command[0], &env) else {
        said(
            seat,
            &format!(
                "hmz: cannot run {}: [Errno 2] No such file or directory",
                plain.command[0].to_string_lossy()
            ),
        );
        return Ended::Code(exit::NOT_INSTALLED);
    };
    let walls = match prepared
        .map(|(fence, grants, terminals)| Walls::from_grants(&fence, grants, terminals))
        .transpose()
    {
        Ok(walls) => walls,
        Err(why) => {
            said(
                seat,
                &format!("coganchor cog: {}", crate::fence::policy::spelled(&why)),
            );
            return Ended::Code(exit::UNFENCED);
        }
    };
    let cwd = match seat.cwd.clone().map_or_else(std::env::current_dir, Ok) {
        Ok(cwd) => cwd,
        Err(why) => {
            said(seat, &format!("hmz: cannot tell where this is: {why}"));
            return Ended::Code(exit::FAILED);
        }
    };
    if let Some(walls) = &walls {
        env = walls.environ_over(env);
    }
    let router = Router::new(RouterConfig {
        maps: plain.maps.clone(),
        redirects: plain.redirects.clone(),
        ..RouterConfig::default()
    });
    // A sign-in that refreshes itself is held, shared, for as long as the program runs.
    let credentials: Vec<PathBuf> = router
        .maps()
        .iter()
        .map(|(_, instead)| PathBuf::from(instead))
        .collect();
    let refreshing: Vec<PathBuf> = lending::refreshing(&credentials, false)
        .into_iter()
        .collect();
    let _lent = match lending::lent(&refreshing, false) {
        Ok(lent) => lent,
        Err(why) => {
            said(seat, &format!("hmz: {why}"));
            return Ended::Code(exit::FAILED);
        }
    };
    let launch = Launch {
        program,
        argv: plain.command.clone(),
        env,
        cwd,
        entered: None,
        stdio: seat.stdio,
        terminal: seat.terminal,
    };
    let options = Options {
        started: seat.started.clone(),
        alone: seat.alone(),
        private: Vec::new(),
        writes: true,
        fence: None,
        walls,
        stage: plain.stage.clone(),
    };
    match Supervisor::here(launch, Arc::new(router), options).run() {
        Ok(status) => Ended::Code(status),
        Err(why) => {
            said(
                seat,
                &format!("coganchor cog: nothing could supervise it: {why}"),
            );
            Ended::Code(exit::FAILED)
        }
    }
}

/// Where `program` is, as `execvp` would find it on the `PATH` of `env`: itself where it
/// names a directory.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
fn found(program: &std::ffi::OsStr, env: &[(OsString, OsString)]) -> Option<std::path::PathBuf> {
    use std::os::unix::ffi::OsStrExt;
    use std::os::unix::fs::PermissionsExt;
    if program.as_bytes().contains(&b'/') {
        return Some(program.into());
    }
    let path = env
        .iter()
        .find(|(name, _)| name == "PATH")
        .map_or_else(|| "/usr/bin:/bin".into(), |(_, path)| path.clone());
    std::env::split_paths(&path)
        .map(|dir| dir.join(program))
        .find(|at| {
            std::fs::metadata(at)
                .is_ok_and(|status| status.is_file() && status.permissions().mode() & 0o111 != 0)
        })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(argv: &[&str]) -> Result<CogArgs, String> {
        let split = argv
            .iter()
            .position(|one| *one == "--")
            .unwrap_or(argv.len());
        let words: Vec<String> = argv[..split].iter().map(|one| (*one).to_owned()).collect();
        let program: Vec<OsString> = argv
            .get(split + 1..)
            .unwrap_or_default()
            .iter()
            .map(OsString::from)
            .collect();
        crate::cog::options::parsed(&words, &program)
    }

    fn mode(argv: &[&str]) -> Result<CogMode, clap::Error> {
        use clap::Parser;
        #[derive(Parser)]
        struct Line {
            #[command(flatten)]
            cog: CogMode,
        }
        let mut line = vec!["cog"];
        line.extend_from_slice(argv);
        Line::try_parse_from(line).map(|line| line.cog)
    }

    #[test]
    fn a_plain_cog_needs_no_control_channel_and_takes_none() {
        assert!(mode(&["--plain", "--", "true"]).is_ok());
        assert!(mode(&["--", "true"]).is_err());
        assert!(mode(&["--plain", "--listen", "unix:/x", "--", "true"]).is_err());
        assert!(mode(&["--listen=unix:/x", "--record=/r"]).is_ok());
        assert!(mode(&["--listen=unix:/x", "--record=/r", "--", "true"]).is_err());
        let said = args_of(&mode(&["--plain", "--map=/a=/b", "--", "x", "--y"]).unwrap()).unwrap();
        assert!(said.plain);
        assert_eq!(said.maps, ["/a=/b"]);
        assert_eq!(said.command, ["x", "--y"]);
    }

    #[test]
    fn a_turns_program_held_to_nothing_is_forked_and_waited_for() {
        use std::os::fd::AsRawFd;
        use std::sync::Arc;
        let dir = tempfile::tempdir().unwrap();
        let out = std::fs::File::create(dir.path().join("out")).unwrap();
        let fd = out.as_raw_fd();
        let plain =
            Plain::of(&args(&["--plain", "--", "sh", "-c", "echo $X; exit 5"]).unwrap()).unwrap();
        let started = crate::fence::seat::Started::new();
        let seat = Seat::turn(
            [fd, fd, fd],
            false,
            Some(vec![
                ("X".into(), "y".into()),
                ("PATH".into(), "/usr/bin:/bin".into()),
            ]),
            None,
            Arc::clone(&started),
        );
        assert_eq!(run_seated(&plain, &seat), Ended::Code(5));
        assert!(started.told() > 0);
        let missing = Plain::of(&args(&["--plain", "--", "/no/such/program"]).unwrap()).unwrap();
        assert_eq!(
            run_seated(&missing, &seat),
            Ended::Code(exit::NOT_INSTALLED)
        );
        let said = std::fs::read_to_string(dir.path().join("out")).unwrap();
        assert!(
            said.starts_with("y\nhmz: cannot run /no/such/program: [Errno 2]"),
            "{said}"
        );
    }

    /// Both sides of a pair are absolute, and so a name in the first may have an `=`.
    #[test]
    fn a_pair_is_parted_where_both_its_sides_are_absolute() {
        for (said, wanted) in [
            ("/h/a=/p/a", Some(("/h/a", "/p/a"))),
            ("/h/a=b=/p/a=b", Some(("/h/a=b", "/p/a=b"))),
            ("/h/a=/p/a=/b", Some(("/h/a", "/p/a=/b"))),
            ("/h/a=b", None),
            ("h=/p", None),
            ("/h", None),
        ] {
            let found = pairs("map", &[said.to_owned()]).ok();
            let wanted = wanted.map(|(one, two)| vec![(one.to_owned(), two.to_owned())]);
            assert_eq!(found, wanted, "{said}");
        }
    }

    #[test]
    fn a_plain_cog_is_read_off_its_command_line() {
        let plain = Plain::of(
            &args(&[
                "--plain",
                "--map=/h/creds=/p/creds",
                "--redirect=/h/s=/r/s=x",
                "--sandbox=bwrap",
                "--",
                "claude",
                "--print",
            ])
            .unwrap(),
        )
        .unwrap();
        assert_eq!(plain.maps, [("/h/creds".to_owned(), "/p/creds".to_owned())]);
        assert_eq!(plain.redirects, [("/h/s".to_owned(), "/r/s=x".to_owned())]);
        assert_eq!(plain.sandbox, Sandbox::Bwrap);
        assert_eq!(plain.command, ["claude", "--print"]);
        assert!(plain.fence.is_none() && plain.answers());
        assert_eq!(
            plain.answering("/bin/coganchor".into(), "/s"),
            [
                "/bin/coganchor",
                "cog",
                "--plain",
                "--map=/h/creds=/p/creds",
                "--redirect=/h/s=/r/s=x",
                "--stage=/s",
                "--",
                "claude",
                "--print",
            ]
        );
    }

    #[test]
    fn a_plain_cog_refuses_what_it_cannot_run() {
        for bad in [
            &["--plain", "--map=relative=/b", "--", "true"][..],
            &["--plain", "--map=/a/only", "--", "true"],
            &["--plain", "--redirect=/a=b", "--", "true"],
            &["--plain", "--target=ssh://box", "--", "true"],
            &["--plain", "--native", "--", "true"],
            &["--plain", "--map=/a=/b", "--"],
        ] {
            let refused = Plain::of(&args(bad).unwrap()).unwrap_err();
            assert_eq!(refused.0, exit::USAGE, "{bad:?}");
        }
        // A fence that cannot be read, or an empty one, is never a program run unfenced.
        for bad in ["--fence=nope", "--fence="] {
            let refused = Plain::of(&args(&["--plain", bad, "--", "true"]).unwrap()).unwrap_err();
            assert_eq!(refused.0, exit::UNFENCED, "{bad}");
        }
    }

    #[test]
    fn an_open_fence_asks_nothing_of_the_machine() {
        let held = |fence: &str| {
            let fence = format!("--fence={fence}");
            Plain::of(&args(&["--plain", &fence, "--", "true"]).unwrap())
                .unwrap()
                .fence
        };
        assert!(held(r#"{"write":["/"]}"#).is_none());
        assert!(held(r#"{"write":["/"],"online":false}"#).is_some());
        assert!(held(r#"{"write":["/"],"deny":["/etc"]}"#).is_some());
    }
}
