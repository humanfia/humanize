//! A plain cog: `coganchor cog --plain`, a program run on this machine as it is -- no target,
//! no mirror, no control channel -- held by this process to its fence and answered its
//! credentials. What a turn the controller runs here is started under.
//!
//! What holds it depends on what it is given:
//!
//! * Nothing: this process becomes the program (`exec`), and is no process of its own.
//! * A fence (`--fence`, `--sandbox`): the program is forked and walled in as
//!   [`crate::fence::wrap::run`] walls it -- Landlock with the socket filter and the
//!   `bind`/`listen` filter answered here, bubblewrap where Landlock cannot hold it or
//!   `--sandbox` names it, Seatbelt on a Mac -- with the proxy served here and signals passed on.
//! * Redirects (`--map`, `--redirect`): Linux only. The program is supervised as a mirrored
//!   agent is ([`crate::cog::supervisor::Supervisor::here`]), with nothing to mirror: only the
//!   paths it names that a redirect answers are rewritten, a mapped one's reads from a staged
//!   copy. Walled in by the same supervisor where a fence Landlock holds is given too; where
//!   bubblewrap puts the fence up, the supervision is a plain cog of its own inside it.
//!
//! Everything the program started goes with it: what is still running when it ends is killed,
//! whatever session it put itself in -- a supervised process cannot outlive its supervisor.
//! Its status is the program's own, or 128 plus the signal that ended it; 126 where the fence
//! cannot be put up, 127 where the program cannot be run.

use std::ffi::OsString;

use crate::cli::CogArgs;
use crate::exit;
use crate::fence::{Fence, Sandbox};

/// What runs one plain cog: its program and what holds it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Plain {
    pub fence: Option<Fence>,
    pub sandbox: Sandbox,
    /// `--map FROM=TO`: credentials, a read of which may be answered with a copy.
    pub maps: Vec<(String, String)>,
    /// `--redirect FROM=TO`: what is answered with the file itself, always.
    pub redirects: Vec<(String, String)>,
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
            || args.home.is_some()
            || !args.installs.is_empty()
            || !args.paths.is_empty()
            || args.control.is_some();
        if held_elsewhere {
            return Err(usage(
                "a plain cog runs its program here as it is: it takes --fence, --sandbox, --map \
                 and --redirect alone"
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
        let fence = args
            .fence
            .as_deref()
            .map(Fence::loads)
            .transpose()
            .map_err(|why| (exit::UNFENCED, why))?;
        Ok(Plain {
            fence,
            sandbox: Sandbox::of(args.sandbox.as_deref()),
            maps,
            redirects,
            command,
        })
    }

    /// Whether a path of the program's is answered with another.
    pub fn answers(&self) -> bool {
        !self.maps.is_empty() || !self.redirects.is_empty()
    }

    /// The command line of a plain cog answering this one's paths alone, around the same
    /// program: what is run inside a wall bubblewrap puts up.
    pub fn answering(&self, me: OsString) -> Vec<OsString> {
        let mut line: Vec<OsString> = vec![me, "cog".into(), "--plain".into()];
        for (key, held) in [("map", &self.maps), ("redirect", &self.redirects)] {
            for (named, instead) in held {
                line.push(format!("--{key}={named}={instead}").into());
            }
        }
        line.push("--".into());
        line.extend(self.command.iter().cloned());
        line
    }
}

/// Each `FROM=TO` of `--key`, split at the first `=`, both absolute.
fn pairs(key: &str, said: &[String]) -> Result<Vec<(String, String)>, String> {
    said.iter()
        .map(|one| match one.split_once('=') {
            Some((named, instead)) if named.starts_with('/') && instead.starts_with('/') => {
                Ok((named.to_owned(), instead.to_owned()))
            }
            _ => Err(format!(
                "unsupported {key} '{one}'; expected FROM=TO, two absolute paths"
            )),
        })
        .collect()
}

/// Runs `coganchor cog --plain`, returning the program's status.
pub fn main(args: &CogArgs) -> i32 {
    let plain = match Plain::of(args) {
        Ok(plain) => plain,
        Err((exit::UNFENCED, why)) => {
            eprintln!("coganchor cog: {why}");
            return exit::UNFENCED;
        }
        Err((_, why)) => return super::run::usage(&why),
    };
    run(&plain)
}

/// Runs the program as `plain` holds it.
pub fn run(plain: &Plain) -> i32 {
    match (&plain.fence, plain.answers()) {
        (None, false) => become_it(&plain.command),
        (Some(fence), false) => fenced(fence, plain.sandbox, &plain.command),
        (_, true) => answered(plain),
    }
}

/// This process, replaced by the program.
fn become_it(command: &[OsString]) -> i32 {
    use std::os::unix::process::CommandExt;
    let why = std::process::Command::new(&command[0])
        .args(&command[1..])
        .exec();
    eprintln!(
        "hmz: cannot run {}: {}",
        command[0].to_string_lossy(),
        crate::cog::config::os_said(&why, None)
    );
    exit::NOT_INSTALLED
}

/// The program inside `fence`, waited for.
fn fenced(fence: &Fence, sandbox: Sandbox, command: &[OsString]) -> i32 {
    // Refused rather than run without it: a program the fence was meant to hold, run
    // unfenced, would be one reaching whatever it liked while the flow believed it held.
    match crate::fence::wrap::run(fence, command, sandbox) {
        Ok(status) => status,
        Err(why) => {
            eprintln!("coganchor cog: {why}");
            exit::UNFENCED
        }
    }
}

#[cfg(not(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
)))]
fn answered(_: &Plain) -> i32 {
    // Refused rather than run with the credentials of whoever is at this machine.
    eprintln!(
        "coganchor cog: nothing could supervise it: answering a program's paths needs Linux on \
         x86-64 or aarch64"
    );
    exit::FAILED
}

/// The program supervised for its redirects, inside its fence where it has one.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
fn answered(plain: &Plain) -> i32 {
    use std::path::PathBuf;
    use std::sync::Arc;

    use crate::cog::lending;
    use crate::cog::router::{Router, RouterConfig};
    use crate::cog::supervisor::{Launch, Options, Supervisor};
    use crate::cog::walls::Walls;
    use crate::fence::{Backend, backend, wrap};

    if let Some(fence) = &plain.fence {
        let net = !fence.online;
        match backend(net, plain.sandbox) {
            Some(Backend::Landlock) => {}
            // A wall this process cannot put up around a child it traces: the supervision is
            // a plain cog of its own, inside it.
            Some(_) => {
                let me = match std::env::current_exe() {
                    Ok(me) => me.into_os_string(),
                    Err(why) => return exit::failed(format!("cannot find this program: {why}")),
                };
                return fenced(fence, plain.sandbox, &plain.answering(me));
            }
            None => {
                let why = wrap::unable_with(net, "program", plain.sandbox)
                    .unwrap_or_else(|| "this machine cannot fence a program".into());
                eprintln!("coganchor cog: {why}");
                return exit::UNFENCED;
            }
        }
    }
    let Some(program) = found(&plain.command[0]) else {
        eprintln!(
            "hmz: cannot run {}: [Errno 2] No such file or directory",
            plain.command[0].to_string_lossy()
        );
        return exit::NOT_INSTALLED;
    };
    let walls = match plain.fence.as_ref().map(Walls::ready).transpose() {
        Ok(walls) => walls,
        Err(why) => {
            eprintln!(
                "coganchor cog: {}",
                crate::fence::policy::spelled(&why)
            );
            return exit::UNFENCED;
        }
    };
    let cwd = match std::env::current_dir() {
        Ok(cwd) => cwd,
        Err(why) => return exit::failed(format!("cannot tell where this is: {why}")),
    };
    let mut env: Vec<(OsString, OsString)> = std::env::vars_os().collect();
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
        Err(why) => return exit::failed(why),
    };
    let launch = Launch {
        program,
        argv: plain.command.clone(),
        env,
        cwd,
        stdio: None,
        terminal: false,
    };
    let options = Options {
        started: None,
        private: Vec::new(),
        writes: true,
        fence: None,
        walls,
    };
    match Supervisor::here(launch, Arc::new(router), options).run() {
        Ok(status) => status,
        Err(why) => {
            eprintln!("coganchor cog: nothing could supervise it: {why}");
            exit::FAILED
        }
    }
}

/// Where `program` is, as `execvp` would find it on this process's `PATH`: itself where it
/// names a directory.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
fn found(program: &std::ffi::OsStr) -> Option<std::path::PathBuf> {
    use std::os::unix::ffi::OsStrExt;
    use std::os::unix::fs::PermissionsExt;
    if program.as_bytes().contains(&b'/') {
        return Some(program.into());
    }
    let path = std::env::var_os("PATH").unwrap_or_else(|| "/usr/bin:/bin".into());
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

    fn args(argv: &[&str]) -> Result<CogArgs, clap::Error> {
        use clap::Parser;
        #[derive(Parser)]
        struct Line {
            #[command(flatten)]
            cog: CogArgs,
        }
        let mut line = vec!["cog"];
        line.extend_from_slice(argv);
        Line::try_parse_from(line).map(|line| line.cog)
    }

    #[test]
    fn a_plain_cog_needs_no_control_channel_and_takes_none() {
        assert!(args(&["--plain", "--", "true"]).is_ok());
        assert!(args(&["--", "true"]).is_err());
        assert!(args(&["--plain", "--control", "stdio", "--", "true"]).is_err());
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
            plain.answering("/bin/coganchor".into()),
            [
                "/bin/coganchor",
                "cog",
                "--plain",
                "--map=/h/creds=/p/creds",
                "--redirect=/h/s=/r/s=x",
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
            &["--plain", "--map=/a=/b"],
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
}
