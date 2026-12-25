//! The environments flows, chats and the desk work in.
//!
//! What is here so far is a directory of this machine to put an agent in: nothing is run in it
//! or read off it yet, which it says.

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use async_trait::async_trait;
use hmz_wire::harness;

use crate::seam::Failure;
use crate::seam::env::{Command, Entry, EnvDriver, Hardware, Placement, Pty, Ran};
use crate::seam::reach::Envs;

/// The driver of this machine's own directories.
const LOCAL: &str = "local";

/// Opens directories of this machine.
pub struct LocalEnvs;

#[async_trait]
impl Envs for LocalEnvs {
    async fn local(&self, workdir: &Path) -> Result<Arc<dyn EnvDriver>, Failure> {
        let resolved = std::fs::canonicalize(workdir)
            .map_err(|why| Failure::new("EnvNotFound", format!("{}: {why}", workdir.display())))?;
        if !resolved.is_dir() {
            let why = format!("{} is no directory.", workdir.display());
            return Err(Failure::new("EnvNotFound", why));
        }
        Ok(Arc::new(Local {
            workdir: workdir.to_string_lossy().into_owned(),
            resolved,
        }))
    }

    async fn open(&self, spec: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        Err(unfinished(spec))
    }
}

fn unfinished(what: &str) -> Failure {
    crate::rpc::RpcError::unfinished(what).into()
}

struct Local {
    workdir: String,
    resolved: PathBuf,
}

#[async_trait]
impl EnvDriver for Local {
    fn driver(&self) -> &str {
        LOCAL
    }

    fn provider(&self) -> &str {
        ""
    }

    fn workdir(&self) -> &str {
        &self.workdir
    }

    fn spelled(&self) -> String {
        format!("{LOCAL}/{}", self.workdir)
    }

    fn capabilities(&self) -> BTreeSet<String> {
        BTreeSet::new()
    }

    fn hardware(&self) -> Hardware {
        Hardware::default()
    }

    fn available(&self) -> bool {
        self.resolved.is_dir()
    }

    fn placement(&self) -> Placement {
        Placement {
            wire: harness::Placement {
                driver: LOCAL.to_owned(),
                provider: String::new(),
                workdir: self.workdir.clone(),
                anchor: None,
                env: None,
                harness: None,
                unfenced: None,
                machine_id: None,
                uid: None,
            },
            env: String::new(),
            machine: None,
        }
    }

    async fn exec(
        &self,
        _command: Command,
        _limit: Option<Duration>,
        _env: &[(String, Option<String>)],
    ) -> Result<Ran, Failure> {
        Err(unfinished("Running something in a local environment"))
    }

    async fn read(&self, _path: &str) -> Result<Vec<u8>, Failure> {
        Err(unfinished("Reading a local environment"))
    }

    async fn write(&self, _path: &str, _data: &[u8]) -> Result<(), Failure> {
        Err(unfinished("Writing a local environment"))
    }

    async fn list(&self, _path: &str) -> Result<Vec<Entry>, Failure> {
        Err(unfinished("Reading a local environment"))
    }

    async fn stat(&self, _path: &str) -> Result<Entry, Failure> {
        Err(unfinished("Reading a local environment"))
    }

    async fn mkdir(&self, _path: &str) -> Result<(), Failure> {
        Err(unfinished("Writing a local environment"))
    }

    async fn rename(&self, _path: &str, _to: &str) -> Result<(), Failure> {
        Err(unfinished("Writing a local environment"))
    }

    async fn remove(&self, _path: &str) -> Result<(), Failure> {
        Err(unfinished("Writing a local environment"))
    }

    async fn pty(
        &self,
        _argv: Option<Vec<String>>,
        _cols: u16,
        _rows: u16,
    ) -> Result<Arc<dyn Pty>, Failure> {
        Err(unfinished("A terminal in a local environment"))
    }

    async fn subdir(&self, _path: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        Err(unfinished("An environment under another"))
    }

    async fn worktree(
        &self,
        _git_ref: Option<&str>,
        _dir: Option<&str>,
    ) -> Result<Arc<dyn EnvDriver>, Failure> {
        Err(unfinished("A git worktree"))
    }

    async fn temp_clone(&self, _id: &str, _holder: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        Err(unfinished("A temporary clone"))
    }

    async fn destroy_temp_clone(&self, _id: &str) -> Result<(), Failure> {
        Err(unfinished("A temporary clone"))
    }

    async fn scratch(&self, _id: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        Err(unfinished("A scratch directory"))
    }

    async fn destroy_scratch(&self, _id: &str) -> Result<(), Failure> {
        Err(unfinished("A scratch directory"))
    }

    async fn snapshot(&self, _name: Option<&str>) -> Result<String, Failure> {
        Err(unfinished("A snapshot"))
    }

    async fn rewind(&self, _git_ref: &str) -> Result<(), Failure> {
        Err(unfinished("A snapshot"))
    }

    async fn snapshots(&self) -> Result<Vec<String>, Failure> {
        Err(unfinished("A snapshot"))
    }

    async fn released(&self) {}

    async fn close(&self) {}
}
