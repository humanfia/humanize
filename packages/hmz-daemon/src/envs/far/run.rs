//! Commands of another machine.

use std::collections::{BTreeMap, HashMap};
use std::sync::Arc;

use async_trait::async_trait;
use tokio::sync::{oneshot, watch};
use tokio::time::{Instant, sleep_until};
use tokio_util::sync::CancellationToken;

use super::Link;
use super::anchor::{Anchor, Exec, Heard, Said, next};
use crate::envs::here::KILLED_WITHIN;
use crate::envs::machine::{Ended, Env, Running, text};
use crate::envs::trouble::{Trouble, error};
use crate::envs::words;
use crate::envs::work::Work;
use crate::seam::Failure;

/// What `env` exits with where it cannot run the program it was given.
const UNRUN: [i32; 2] = [126, 127];

type Outcome = Result<Arc<Ended>, Failure>;

/// One command running there.
pub struct FarRun {
    asked: CancellationToken,
    killed: CancellationToken,
    ended: watch::Receiver<Option<Outcome>>,
}

impl FarRun {
    /// Starts one, killed where whoever asked is gone once it has started.
    pub async fn start(
        link: Arc<Link>,
        anchor: Arc<Anchor>,
        work: &Arc<Work>,
        argv: &[String],
        cwd: &str,
        env: &Env,
    ) -> Result<Self, Failure> {
        let laid: BTreeMap<&String, &Option<String>> =
            env.iter().map(|one| (&one.0, &one.1)).collect();
        // An anchor sets variables and unsets none, so `env` does where one is to be.
        let unset = laid.iter().filter(|one| one.1.is_none());
        let unset: Vec<String> = unset
            .flat_map(|one| ["-u".into(), (*one.0).clone()])
            .collect();
        let set = laid
            .iter()
            .filter_map(|(name, value)| Some(((*name).clone(), (*value).clone()?)));
        let set: HashMap<String, String> = set.collect();
        let unsets = !unset.is_empty();
        let words = if unsets {
            let before = ["env".to_owned()].into_iter().chain(unset);
            before
                .chain(["--".to_owned()])
                .chain(argv.to_vec())
                .collect()
        } else {
            argv.to_vec()
        };
        let (asked, killed) = (CancellationToken::new(), CancellationToken::new());
        let (tells, ended) = watch::channel(None);
        let (ready, started) = oneshot::channel();
        let run = Self {
            asked: asked.clone(),
            killed: killed.clone(),
            ended,
        };
        let waited = Waited {
            link: link.clone(),
            program: argv[0].clone(),
            cwd: cwd.to_owned(),
            unsets,
        };
        let (over, work) = (anchor.clone(), work.clone());
        tokio::spawn(async move {
            // Right before it is asked for, with nothing waited for in between.
            if work.is_called_off() {
                return;
            }
            let exec = match over.start(&words, &waited.cwd, &set, None).await {
                // A command nothing could be asked about is no command: it failed to start.
                Err(why) if !why.reported => {
                    let _ = ready.send(Err(why));
                    return;
                }
                Err(why) => {
                    let _ = ready.send(Ok(()));
                    let _ = tells.send(Some(Err(waited.failed(&why))));
                    return;
                }
                Ok(exec) => exec,
            };
            if ready.send(Ok(())).is_err() {
                killed.cancel();
            }
            let ended = waited.waits(exec, &over, (&asked, &killed)).await;
            let _ = tells.send(Some(ended));
        });
        let doing = format!("could not run {}", words::repr(&argv[0]));
        match started.await {
            Ok(Ok(())) => Ok(run),
            Ok(Err(why)) => Err(link.failed(&why, &doing, false, None, Some(&anchor))),
            Err(_) => Err(error(doing)),
        }
    }
}

struct Waited {
    link: Arc<Link>,
    program: String,
    cwd: String,
    /// Whether it is run by `env`, for the variables it is to be without.
    unsets: bool,
}

impl Waited {
    fn failed(&self, why: &Trouble) -> Failure {
        why.unstarted(&self.program, &self.cwd)
    }

    async fn waits(
        &self,
        (exec, mut heard): (Exec, Heard),
        over: &Arc<Anchor>,
        (asked, killed): (&CancellationToken, &CancellationToken),
    ) -> Outcome {
        let mut wrote = Ended::default();
        let (mut deadline, mut is_asked) = (None::<Instant>, false);
        let exec = Arc::new(exec);
        let ending = exec.clone();
        // Not waited for: a machine that stalls keeps its answers for as long as it does.
        tokio::spawn(async move { ending.ends_input().await });
        loop {
            let said = tokio::select! {
                biased;
                () = killed.cancelled(), if deadline.is_none() => {
                    let exec = exec.clone();
                    tokio::spawn(async move { exec.signals(libc::SIGKILL).await });
                    deadline = Some(Instant::now() + KILLED_WITHIN);
                    continue;
                }
                () = asked.cancelled(), if !is_asked => {
                    let exec = exec.clone();
                    tokio::spawn(async move { exec.signals(libc::SIGTERM).await });
                    is_asked = true;
                    continue;
                }
                said = next(&mut heard) => said,
                () = sleep_until(deadline.unwrap_or_else(Instant::now)), if deadline.is_some() => {
                    let (program, on) = (words::repr(&self.program), &self.link.provider);
                    let within = KILLED_WITHIN.as_secs();
                    return Err(error(format!(
                        "{program} was killed on {on}, and was not heard to end within {within}s"
                    )));
                }
            };
            match said {
                Said::Wrote(data, false) => wrote.out.extend(data),
                Said::Wrote(data, true) => wrote.err.extend(data),
                Said::Exited(status) => {
                    wrote.status = status;
                    return self.ended(wrote);
                }
                Said::Gone => {
                    self.link.breaks(over);
                    return Err(self.failed(&Trouble::gone("the session to the controller ended")));
                }
            }
        }
    }

    fn ended(&self, wrote: Ended) -> Outcome {
        if self.unsets && UNRUN.contains(&wrote.status) && wrote.err.starts_with(b"env: ") {
            let (program, on) = (words::repr(&self.program), &self.link.provider);
            let why = text(&wrote.err);
            return Err(error(format!(
                "could not run {program} on {on}: {}",
                why.trim()
            )));
        }
        Ok(Arc::new(wrote))
    }
}

#[async_trait]
impl Running for FarRun {
    async fn finished(&self) -> Outcome {
        let mut ended = self.ended.clone();
        let said = ended.wait_for(Option::is_some).await;
        let said = said.ok().and_then(|one| one.clone());
        said.unwrap_or_else(|| Err(error("a command was let go of before it ended")))
    }

    fn asks(&self) {
        self.asked.cancel();
    }

    fn kills(&self) {
        self.killed.cancel();
    }

    async fn kill(&self) {
        self.kills();
        let _ = self.ended.clone().wait_for(Option::is_some).await;
    }
}
