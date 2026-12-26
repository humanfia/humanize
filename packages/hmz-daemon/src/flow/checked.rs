//! What flows declared as epics of them were checked, told again for as long as none of their files
//! changes. An epic itself is held to what its flow declares as it starts.

use std::os::unix::fs::MetadataExt as _;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use hmz_wire::flow::FlowSpec;
use serde_json::{Map, Value};
use walkdir::WalkDir;

use super::declares::Declaring;
use crate::seam::flow::Found;
use crate::session::lock;

/// How many of them are kept, those told the latest.
const KEPT: usize = 8;
/// The most files and directories of a flow that are looked at.
const LOOKED_AT: usize = 4096;

/// The directory of a flow, and what says that anything in it has changed.
#[derive(Debug, PartialEq, Eq)]
pub struct Tree {
    at: PathBuf,
    held: Vec<Entry>,
}

/// One file or directory of it, and what says that it changed.
#[derive(Debug, PartialEq, Eq)]
struct Entry {
    at: PathBuf,
    is_directory: bool,
    is: [u64; 2],
    times: [i64; 4],
}

impl Tree {
    /// How a directory is now: None where that cannot be told, or it holds too much.
    pub async fn of(at: &Path) -> Option<Self> {
        let at = at.to_owned();
        let looks = tokio::task::spawn_blocking(move || Self::looked_at(&at));
        looks.await.ok().flatten()
    }

    fn looked_at(at: &Path) -> Option<Self> {
        let all = WalkDir::new(at).follow_links(true).sort_by_file_name();
        let mut held = Vec::new();
        for one in all {
            let one = one.ok()?;
            let said = one.metadata().ok()?;
            let times = [
                said.mtime(),
                said.mtime_nsec(),
                said.ctime(),
                said.ctime_nsec(),
            ];
            held.push(Entry {
                at: one.into_path(),
                is_directory: said.is_dir(),
                is: [said.ino(), said.size()],
                times,
            });
            if held.len() > LOOKED_AT {
                return None;
            }
        }
        let at = at.to_owned();
        Some(Self { at, held })
    }

    /// Whether every file of it is there as it was. What was added is not looked at: loading a
    /// flow may write beside it.
    pub async fn stands(&self) -> bool {
        let Some(now) = Self::of(&self.at).await else {
            return false;
        };
        let mut files = self.held.iter().filter(|one| !one.is_directory);
        files.all(|one| now.held.contains(one))
    }

    async fn is_as_it_was(&self) -> bool {
        Self::of(&self.at).await.as_ref() == Some(self)
    }
}

/// The directories one worker loads from, each as it was before that, or None once one of them
/// could not be looked at.
pub struct Loads(Mutex<Option<Vec<Tree>>>);

impl Loads {
    pub async fn of(flow: &Found) -> Self {
        let own = Tree::of(&flow.at).await;
        Self(Mutex::new(own.map(|one| vec![one])))
    }

    pub async fn adds(&self, at: &Path) {
        let tree = Tree::of(at).await;
        let mut all = lock(&self.0);
        *all = all.take().zip(tree).map(|(mut all, tree)| {
            all.push(tree);
            all
        });
    }
}

struct One {
    workspace: PathBuf,
    flow: Found,
    given: Map<String, Value>,
    trees: Vec<Tree>,
    said: (FlowSpec, Map<String, Value>),
}

impl One {
    fn is_of(&self, workspace: &Path, flow: &Found, given: &Map<String, Value>) -> bool {
        self.workspace == workspace && self.flow == *flow && self.given == *given
    }
}

/// What the flows checked last declared, the latest told last.
#[derive(Default)]
pub struct Checked(Mutex<Vec<Arc<One>>>);

impl Checked {
    pub fn keeps(
        &self,
        by: &Declaring,
        flow: &Found,
        given: Map<String, Value>,
        loads: &Loads,
        said: (FlowSpec, Map<String, Value>),
    ) {
        let Some(trees) = lock(&loads.0).take() else {
            return;
        };
        let one = One {
            workspace: by.workspace.clone(),
            flow: flow.clone(),
            given,
            trees,
            said,
        };
        self.puts(Arc::new(one));
    }

    /// Keeps one as the latest, in place of what was said of the same before.
    fn puts(&self, one: Arc<One>) {
        let mut all = lock(&self.0);
        all.retain(|other| !other.is_of(&one.workspace, &one.flow, &one.given));
        if all.len() == KEPT {
            all.remove(0);
        }
        all.push(one);
    }

    /// What was declared as this was checked last, where every file is as it was.
    pub async fn told(
        &self,
        by: &Declaring,
        flow: &Found,
        given: &Map<String, Value>,
    ) -> Option<(FlowSpec, Map<String, Value>)> {
        let is_it = |one: &&Arc<One>| one.is_of(&by.workspace, flow, given);
        let one = lock(&self.0).iter().find(is_it).cloned()?;
        for tree in &one.trees {
            if !tree.is_as_it_was().await {
                lock(&self.0).retain(|other| !Arc::ptr_eq(other, &one));
                return None;
            }
        }
        // Unless it was checked again meanwhile.
        let mut all = lock(&self.0);
        if let Some(at) = all.iter().position(|other| Arc::ptr_eq(other, &one)) {
            let latest = all.remove(at);
            all.push(latest);
        }
        Some(one.said.clone())
    }
}
