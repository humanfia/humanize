//! This machine, reached directly: every environment whose sandbox is here works on it.

mod beneath;
mod command;
mod files;
mod hardware;
mod program;
mod pty;

use std::collections::HashMap;
use std::io;
use std::path::Path;
use std::sync::{Arc, Mutex};

use async_trait::async_trait;
use hmz_wire::harness;

use super::holds::Claim;
use super::machine::{Env, Machine, Running, Shared, Terminal};
use super::trouble::{Trouble, error, unavailable};
use super::work::Work;
use super::{driver, paths};
use crate::seam::Failure;
use crate::seam::env::{Entry, Hardware, Placement};
use crate::session::lock;

use command::LocalRun;
use pty::LocalPty;

pub use command::KILLED_WITHIN;
pub use hardware::gpus_of;
pub use pty::TERM;

/// The driver of this machine's own directories, which is what a sandbox here has as its target.
pub const LOCAL: &str = "local";

pub struct Here {
    shared: Arc<Shared>,
    /// Humanize's state directory.
    state: String,
    /// Which programs are on this process's PATH, as each was first looked for.
    tools: Mutex<HashMap<String, bool>>,
}

impl Here {
    pub fn new(state: &Path, shared: Arc<Shared>) -> Self {
        let state = std::path::absolute(state);
        let state = state.map(|one| one.to_string_lossy().into_owned());
        Self {
            shared,
            state: state.unwrap_or_default(),
            tools: Mutex::default(),
        }
    }
}

/// The home of whoever this process runs as.
pub fn home() -> String {
    let home = std::env::var("HOME").ok().filter(|one| !one.is_empty());
    home.unwrap_or_else(|| {
        let user = nix::unistd::User::from_uid(nix::unistd::getuid());
        let home = user.ok().flatten().map(|one| one.dir);
        home.map_or_else(|| "/".into(), |one| one.to_string_lossy().into_owned())
    })
}

/// A path with a leading `~` resolved to this user's home.
pub fn homed(path: &str) -> String {
    match paths::under_home(path) {
        Some(within) => paths::join(&home(), &within),
        None => path.to_owned(),
    }
}

/// Does something that blocks for as long as the disk takes, off the runtime's threads.
async fn aside<T: Send + 'static>(
    does: impl FnOnce() -> io::Result<T> + Send + 'static,
) -> Result<T, Trouble> {
    let done = tokio::task::spawn_blocking(does).await;
    let done = done.map_err(|why| Trouble::says(0, why.to_string()))?;
    done.map_err(Trouble::from)
}

fn is_program(path: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    let there = path.metadata();
    there.is_ok_and(|one| one.is_file() && one.permissions().mode() & 0o111 != 0)
}

#[async_trait]
impl Machine for Here {
    fn shared(&self) -> &Arc<Shared> {
        &self.shared
    }

    fn driver(&self) -> &str {
        LOCAL
    }

    fn provider(&self) -> &str {
        ""
    }

    fn identity(&self) -> String {
        LOCAL.to_owned()
    }

    /// The first ask for GPUs runs `nvidia-smi`, where nothing probed this machine before.
    fn hardware(&self, gpus: bool) -> Hardware {
        hardware::read(gpus)
    }

    fn available(&self, workdir: &str, _seen: Option<bool>) -> bool {
        Path::new(&homed(workdir)).is_dir()
    }

    fn placement(&self, workdir: &str) -> Placement {
        placed(LOCAL, "", workdir)
    }

    fn has(&self, tool: &str) -> Option<bool> {
        let mut tools = lock(&self.tools);
        if let Some(found) = tools.get(tool) {
            return Some(*found);
        }
        let path = std::env::var_os("PATH").unwrap_or_default();
        let found = std::env::split_paths(&path).any(|one| is_program(&one.join(tool)));
        tools.insert(tool.to_owned(), found);
        Some(found)
    }

    async fn probe(&self) -> Result<(), Failure> {
        if !hardware::is_probed() {
            let _ = tokio::task::spawn_blocking(hardware::gpus).await;
        }
        Ok(())
    }

    async fn absolute(&self, path: &str) -> Result<String, Failure> {
        Ok(homed(path))
    }

    async fn state(&self) -> Result<String, Failure> {
        Ok(self.state.clone())
    }

    async fn start(
        &self,
        _work: &Arc<Work>,
        argv: &[String],
        cwd: &str,
        env: &Env,
    ) -> Result<Arc<dyn Running>, Failure> {
        Ok(Arc::new(LocalRun::start(argv, cwd, env)?))
    }

    async fn read(&self, path: &str, beneath: Option<&str>) -> Result<Vec<u8>, Failure> {
        let (at, root) = (path.to_owned(), beneath.map(str::to_owned));
        let read = aside(move || match root {
            None => std::fs::read(at),
            Some(root) => files::read_beneath(&root, &at),
        });
        let read = read.await;
        read.map_err(|why| why.failure(&format!("could not read {path}"), true, beneath))
    }

    async fn write(&self, path: &str, data: Vec<u8>, beneath: Option<&str>) -> Result<(), Failure> {
        let (at, root) = (path.to_owned(), beneath.map(str::to_owned));
        let wrote = aside(move || match root {
            None => files::write(Path::new(&at), &data),
            Some(root) => files::write_beneath(&root, &at, &data),
        });
        let wrote = wrote.await;
        wrote.map_err(|why| why.failure(&format!("could not write {path}"), false, beneath))
    }

    async fn mkdir(&self, path: &str, beneath: Option<&str>) -> Result<(), Failure> {
        let (at, root) = (path.to_owned(), beneath.map(str::to_owned));
        let made = aside(move || match root {
            None => std::fs::create_dir_all(at),
            Some(root) => files::mkdir_beneath(&root, &at),
        });
        let doing = format!("could not make the directory {path}");
        made.await
            .map_err(|why| why.failure(&doing, false, beneath))
    }

    async fn is_dir(&self, path: &str) -> Result<bool, Failure> {
        let at = path.to_owned();
        let there = aside(move || Ok(Path::new(&at).is_dir()));
        Ok(there.await.unwrap_or(false))
    }

    async fn list(&self, path: &str) -> Result<Vec<Entry>, Failure> {
        let at = path.to_owned();
        let held = aside(move || files::list(Path::new(&at))).await;
        held.map_err(|why| why.failure(&format!("could not list {path}"), false, None))
    }

    async fn stat(&self, path: &str) -> Result<Entry, Failure> {
        let at = path.to_owned();
        let there = aside(move || files::entry(Path::new(&at), paths::name(&at).as_ref())).await;
        there.map_err(|why| why.failure(&format!("could not look at {path}"), true, None))
    }

    async fn rename(&self, path: &str, to: &str) -> Result<(), Failure> {
        let (from, into) = (path.to_owned(), to.to_owned());
        let moved = aside(move || std::fs::rename(from, into)).await;
        let doing = format!("could not move {path} to {to}");
        moved.map_err(|why| why.failure(&doing, false, None))
    }

    async fn pty(
        &self,
        work: &Arc<Work>,
        argv: &[String],
        cwd: &str,
        cols: u16,
        rows: u16,
    ) -> Result<Terminal, Failure> {
        if !self.is_dir(cwd).await? {
            return Err(unavailable(format!("the workdir {cwd} is not there")));
        }
        work.goes_on()?;
        let opened = Arc::new(LocalPty::start(argv, cwd, cols, rows)?);
        Ok((opened.clone(), opened))
    }

    async fn claim(&self, path: &str) -> Result<Option<Claim>, Failure> {
        let at = path.to_owned();
        let claimed = tokio::task::spawn_blocking(move || Claim::takes(&at)).await;
        let claimed = claimed.map_err(|why| error(format!("could not hold {path}: {why}")))?;
        claimed.map(Some)
    }

    /// To its end, though the work is called off.
    async fn remove(&self, _work: &Arc<Work>, path: &str) -> Result<(), Failure> {
        let at = path.to_owned();
        let done = aside(move || files::remove(Path::new(&at))).await;
        done.map_err(|why| why.failure(&format!("could not remove {path}"), false, None))
    }

    async fn let_go_of(&self, _under: &str) {}

    async fn close(&self) {}
}

/// Where an agent working in a directory of this machine is put.
pub fn placed(name: &str, provider: &str, workdir: &str) -> Placement {
    Placement {
        wire: harness::Placement {
            driver: name.to_owned(),
            provider: provider.to_owned(),
            workdir: workdir.to_owned(),
            anchor: None,
            env: None,
            harness: None,
            unfenced: None,
            machine_id: None,
            uid: None,
        },
        env: match name {
            LOCAL => String::new(),
            _ => driver::spelled(name, provider, workdir),
        },
        machine: None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A program is looked for on the PATH once, and what was found stands.
    #[test]
    fn a_program_is_looked_for_once() {
        let here = Here::new(Path::new("/s"), Arc::default());
        assert_eq!(here.has("sh"), Some(true));
        assert_eq!(here.has("no-such-program"), Some(false));
        for found in lock(&here.tools).values_mut() {
            *found = !*found;
        }
        assert_eq!(here.has("sh"), Some(false));
        assert_eq!(here.has("no-such-program"), Some(true));
    }
}
