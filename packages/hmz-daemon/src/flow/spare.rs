//! A worker of Humanize's own started before anybody asks anything of one, for whoever next asks for
//! just such a one (REQ-DAEMON-072, REQ-DAEMON-073): most of what a question costs is the start of
//! its interpreter.
//!
//! It never changes an answer. Which flow it is asked of is told it with its first call, and where
//! anything it was started with may be another by then, it is ended and one is started afresh.

use std::fs::{self, Metadata};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::pin::pin;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use walkdir::WalkDir;

use super::ready::{Hands, Kept, Printed, Ready};
use super::talk::Talk;
use super::worker::{Launch, Worker};
use super::workers::Workers;
use crate::going::Going;
use crate::lifecycle::logs;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::reach::Clock;
use crate::session::lock;

/// How long one that nobody asks anything is kept: somebody who fills an epic in asks again within
/// that, and no longer does it keep the directory it stands in busy.
const KEEPING: Duration = Duration::from_secs(60);

/// After what a process starts the next worker ahead.
#[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
pub enum After {
    #[default]
    Nothing,
    /// A question that was answered.
    Questions,
    /// An epic whose flow answered. Not as one starts: most take longer than one is kept.
    Epics,
}

/// The one of a process that waits, and those that are still to go.
#[derive(Default)]
pub struct Ahead {
    pub after: After,
    /// Those nobody asked anything yet: they are waited for as the process goes, and it stays for
    /// none.
    pub there: Going,
    waits: Mutex<Option<Spare>>,
    /// What the next is to be started for. Several may be asked for while one starts, and only the
    /// last is.
    wanted: Mutex<Option<Launch>>,
    starting: tokio::sync::Mutex<()>,
}

struct Spare {
    launch: Launch,
    stamp: Stamp,
    ready: Arc<Ready>,
}

/// How something on the disk stood: which file it is and, but of a directory that is only stood in,
/// when and how large it was written last.
#[derive(Debug, PartialEq, Eq)]
struct Mark((u64, u64), Option<(i64, i64, u64)>);

impl Mark {
    fn which(one: &Metadata) -> Self {
        Self((one.dev(), one.ino()), None)
    }

    fn of(one: &Metadata) -> Self {
        let written = (one.mtime(), one.mtime_nsec(), one.size());
        Self((one.dev(), one.ino()), Some(written))
    }
}

/// How all that a worker is started with stood.
#[derive(Debug, PartialEq, Eq)]
struct Stamp {
    cwd: Mark,
    program: Mark,
    /// Each directory its packages are looked for in, whose time moves as one is installed or
    /// removed; None where it is not there.
    path: Vec<Option<Mark>>,
    /// Every file of the package it runs, which are edited in place where Humanize is developed.
    package: Vec<(PathBuf, Mark)>,
}

impl Stamp {
    /// None where any of it cannot be told, of a worker that is not Humanize's own included.
    fn of(launch: &Launch) -> Option<Self> {
        let python = launch.ours.as_ref()?;
        let at = |at: &Path| fs::metadata(at).ok();
        let is_told = !python.path.is_empty() && python.path.iter().all(|one| one.is_absolute());
        let files = WalkDir::new(&python.flows)
            .sort_by_file_name()
            .into_iter()
            .filter_entry(|one| one.file_name() != "__pycache__");
        let mut package = Vec::new();
        for one in files {
            let one = one.ok()?;
            if !one.file_type().is_dir() {
                let mark = Mark::of(&at(one.path())?);
                package.push((one.into_path(), mark));
            }
        }
        (is_told && !package.is_empty()).then_some(())?;
        Some(Self {
            cwd: Mark::which(&at(launch.cwd.as_ref()?)?),
            program: Mark::of(&at(&launch.program)?),
            path: python
                .path
                .iter()
                .map(|one| at(one).as_ref().map(Mark::of))
                .collect(),
            package,
        })
    }

    /// The same, where waiting for a disk holds nobody else up.
    async fn now(launch: &Launch) -> Option<Self> {
        let launch = launch.clone();
        let looked = tokio::task::spawn_blocking(move || Self::of(&launch)).await;
        looked.ok().flatten()
    }
}

impl Workers {
    /// The worker that was started ahead for just this, where all it was started with is as it was:
    /// it is ended where that is not. It is counted among those nobody asked anything until
    /// [`Worker::counts_as`].
    pub(super) async fn takes_ahead(&self, launch: &Launch) -> Option<Kept> {
        let spare = lock(&self.ahead.waits).take_if(|one| one.launch == *launch)?;
        if Stamp::now(launch).await.as_ref() == Some(&spare.stamp) {
            return spare.ready.taken().await;
        }
        spare.ready.lets_go();
        None
    }

    /// Has a worker be started ahead for a launch, in place of any that waits for another, and
    /// waits for none of it. That none could be is no error to anybody.
    pub(super) fn starts_ahead(
        self: &Arc<Self>,
        launch: Launch,
        places: &Places,
        clock: Arc<dyn Clock>,
    ) {
        *lock(&self.ahead.wanted) = Some(launch);
        let (me, places) = (self.clone(), places.clone());
        tokio::spawn(async move {
            let _starting = me.ahead.starting.lock().await;
            let Some(launch) = lock(&me.ahead.wanted).take() else {
                return;
            };
            // One given up as all of them end is nothing that anybody could mend.
            if let Err(why) = me.readies(launch, &places, clock).await
                && !me.is_over()
            {
                logs(format_args!("no flow worker was started ahead: {why}"));
            }
        });
    }

    async fn readies(
        self: &Arc<Self>,
        launch: Launch,
        places: &Places,
        clock: Arc<dyn Clock>,
    ) -> Result<(), Failure> {
        // Before it is started: what changes as it starts is another thing already.
        let Some(stamp) = Stamp::now(&launch).await else {
            return Ok(());
        };
        let before = {
            let mut waits = lock(&self.ahead.waits);
            let is_there =
                |one: &Spare| one.launch == launch && one.stamp == stamp && one.ready.stands();
            if waits.as_ref().is_some_and(is_there) {
                return Ok(());
            }
            waits.take()
        };
        if let Some(before) = before {
            before.ready.lets_go();
        }
        self.ahead.there.ended().await;
        // Counted first, as whoever is asked something is.
        let held = self.ahead.there.hold();
        if self.is_over() {
            return Ok(());
        }
        let (talk, hands, printed) = (Talk::new(), Hands::idle(), Arc::<Printed>::default());
        let prints = printed.clone();
        let worker = Worker::starts(
            ("the next flow", &launch),
            (places, clock.clone()),
            (talk.clone(), hands.clone()),
            Arc::new(move |line: &str| prints.prints(line)),
            (self, held),
        )
        .await?;
        let (ready, asked) = Ready::new();
        *lock(&self.ahead.waits) = Some(Spare {
            launch,
            stamp,
            ready: ready.clone(),
        });
        let kept = Kept {
            worker,
            talk,
            hands,
            printed,
        };
        let me = self.clone();
        tokio::spawn(async move {
            let mut stays = pin!(kept.stays(asked, me));
            tokio::select! {
                biased;
                () = &mut stays => return,
                () = clock.sleep(KEEPING) => {}
            }
            // Nothing where somebody has just taken it.
            ready.lets_go();
            stays.await;
        });
        Ok(())
    }
}
