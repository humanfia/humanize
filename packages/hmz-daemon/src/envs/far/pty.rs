//! Programs of another machine on terminals of their own.

use std::collections::{HashMap, VecDeque};
use std::sync::{Arc, Mutex};

use async_trait::async_trait;
use nix::errno::Errno;
use tokio::sync::{Notify, oneshot, watch};
use tokio::time::{Instant, sleep_until};
use tokio_util::sync::CancellationToken;

use super::Link;
use super::anchor::{Anchor, Exec, Heard, Said, next};
use crate::envs::here::{KILLED_WITHIN, TERM};
use crate::envs::machine::{Ended, Running};
use crate::envs::trouble::{Trouble, error};
use crate::envs::words;
use crate::envs::work::Work;
use crate::seam::Failure;
use crate::seam::env::Pty;
use crate::session::lock;

/// How much of what a terminal wrote is kept unread before the machine is asked to read no more
/// of it, which leaves the rest in the terminal there. It is read again at half of this.
const HELD: usize = 1 << 20;
/// How much is kept before the oldest is let go of, where the machine could not be asked that,
/// or the terminal is being killed.
const UNREAD: usize = 8 << 20;
/// The most one read of a terminal answers, but for what came as one piece.
const READ: usize = 1 << 16;

#[derive(Default)]
struct Unread {
    pieces: VecDeque<Vec<u8>>,
    size: usize,
    /// Whether the machine is to read no more of it, and was last told so.
    hold: bool,
    told: bool,
    telling: bool,
    /// Whether it could not be told, or is not to be any more.
    bounded: bool,
}

struct Screen {
    exec: Mutex<Option<Arc<Exec>>>,
    unread: Mutex<Unread>,
    arrived: Notify,
    status: watch::Sender<Option<i32>>,
}

/// A program on a terminal there.
pub struct FarPty {
    screen: Arc<Screen>,
    killed: CancellationToken,
    typing: tokio::sync::Mutex<()>,
    /// The window last asked for, and the one last sent.
    window: Mutex<(u16, u16)>,
    sent: tokio::sync::Mutex<(u16, u16)>,
}

impl FarPty {
    /// Starts one, killed where whoever asked is gone once it has started.
    pub async fn start(
        link: Arc<Link>,
        anchor: Arc<Anchor>,
        work: &Arc<Work>,
        argv: &[String],
        cwd: &str,
        (cols, rows): (u16, u16),
    ) -> Result<Self, Failure> {
        let screen = Arc::new(Screen {
            exec: Mutex::default(),
            unread: Mutex::default(),
            arrived: Notify::new(),
            status: watch::channel(None).0,
        });
        let killed = CancellationToken::new();
        let (ready, started) = oneshot::channel();
        let (argv, cwd) = (argv.to_vec(), cwd.to_owned());
        let doing = format!("could not run {}", words::repr(&argv[0]));
        let attending = (link.clone(), anchor.clone(), screen.clone(), killed.clone());
        let work = work.clone();
        tokio::spawn(async move {
            // Right before it is asked for, with nothing waited for in between.
            if work.is_called_off() {
                return;
            }
            let (link, anchor, screen, killed) = attending;
            let env = HashMap::from([("TERM".to_owned(), TERM.to_owned())]);
            let heard = match anchor.start(&argv, &cwd, &env, Some((cols, rows))).await {
                Err(why) if !why.reported => {
                    let _ = ready.send(Err(why));
                    return;
                }
                Err(why) => {
                    // Said on the terminal, as a shell would say it.
                    screen.got(format!("{}: {}\r\n", argv[0], why.said).into_bytes());
                    screen.ends(if why.errno == Errno::ENOENT as i32 {
                        127
                    } else {
                        126
                    });
                    let _ = ready.send(Ok(()));
                    return;
                }
                Ok((exec, heard)) => {
                    *lock(&screen.exec) = Some(Arc::new(exec));
                    heard
                }
            };
            if ready.send(Ok(())).is_err() {
                killed.cancel();
            }
            attends((&link, &anchor), &screen, heard, &killed).await;
        });
        match started.await {
            Ok(Ok(())) => {}
            Ok(Err(why)) => return Err(link.failed(&why, &doing, false, None, Some(&anchor))),
            Err(_) => return Err(error(doing)),
        }
        Ok(Self {
            screen,
            killed,
            typing: tokio::sync::Mutex::default(),
            window: Mutex::new((cols, rows)),
            sent: tokio::sync::Mutex::new((cols, rows)),
        })
    }
}

async fn attends(
    (link, over): (&Link, &Arc<Anchor>),
    screen: &Arc<Screen>,
    mut heard: Heard,
    killed: &CancellationToken,
) {
    let mut deadline: Option<Instant> = None;
    let status = loop {
        tokio::select! {
            biased;
            () = killed.cancelled(), if deadline.is_none() => {
                // What is left of its output is read to its end, or it never ends.
                lock(&screen.unread).bounded = true;
                screen.tells(false);
                if let Some(exec) = screen.exec() {
                    // The program's group. Whatever is in the terminal's foreground is hung up
                    // on as the program, which leads its session, goes.
                    tokio::spawn(async move { exec.signals(libc::SIGKILL).await });
                }
                deadline = Some(Instant::now() + KILLED_WITHIN);
            }
            said = next(&mut heard) => match said {
                Said::Wrote(data, _) => screen.got(data),
                Said::Exited(status) => break status,
                // To the terminal, a hangup.
                Said::Gone => {
                    link.breaks(over);
                    break 128 + libc::SIGHUP;
                }
            },
            () = sleep_until(deadline.unwrap_or_else(Instant::now)), if deadline.is_some() => {
                break 128 + libc::SIGKILL;
            }
        }
    };
    screen.ends(status);
}

impl Screen {
    /// What is asked of the program, while it runs.
    fn exec(&self) -> Option<Arc<Exec>> {
        if self.status.borrow().is_some() {
            return None;
        }
        lock(&self.exec).clone()
    }

    fn ends(&self, status: i32) {
        self.status.send_replace(Some(status));
        self.arrived.notify_waiters();
    }

    fn got(self: &Arc<Self>, data: Vec<u8>) {
        let mut unread = lock(&self.unread);
        unread.size += data.len();
        unread.pieces.push_back(data);
        let holds = !unread.bounded && unread.size > HELD;
        while unread.bounded && unread.size > UNREAD && unread.pieces.len() > 1 {
            let oldest = unread.pieces.pop_front();
            unread.size -= oldest.map_or(0, |one| one.len());
        }
        drop(unread);
        self.arrived.notify_waiters();
        if holds {
            self.tells(true);
        }
    }

    /// Asks the machine to stop reading the terminal, or to read it again: one at a time, and
    /// the latest asked for.
    fn tells(self: &Arc<Self>, hold: bool) {
        let mut unread = lock(&self.unread);
        unread.hold = hold;
        if unread.told == hold || std::mem::replace(&mut unread.telling, true) {
            return;
        }
        drop(unread);
        let screen = self.clone();
        tokio::spawn(async move {
            loop {
                let hold = {
                    let mut unread = lock(&screen.unread);
                    if unread.told == unread.hold {
                        unread.telling = false;
                        return;
                    }
                    unread.told = unread.hold;
                    unread.told
                };
                let held = match screen.exec() {
                    Some(exec) => exec.hold(hold).await,
                    None => Err(Trouble::gone("")),
                };
                if held.is_err() {
                    let mut unread = lock(&screen.unread);
                    (unread.bounded, unread.telling) = (true, false);
                    return;
                }
            }
        });
    }

    fn takes(self: &Arc<Self>) -> Vec<u8> {
        let mut said = Vec::new();
        let mut unread = lock(&self.unread);
        while said.len() < READ {
            let Some(piece) = unread.pieces.pop_front() else {
                break;
            };
            unread.size -= piece.len();
            said.extend(piece);
        }
        let reads = unread.hold && unread.size <= HELD / 2;
        drop(unread);
        if reads {
            self.tells(false);
        }
        said
    }
}

#[async_trait]
impl Pty for FarPty {
    async fn read(&self) -> Vec<u8> {
        loop {
            let arrived = self.screen.arrived.notified();
            tokio::pin!(arrived);
            // Before looking, so that what arrives meanwhile is not missed.
            arrived.as_mut().enable();
            let ended = self.screen.status.borrow().is_some();
            let said = self.screen.takes();
            if ended || !said.is_empty() {
                return said;
            }
            arrived.await;
        }
    }

    async fn write(&self, data: &[u8]) {
        let _turn = self.typing.lock().await;
        if let Some(exec) = self.screen.exec().filter(|_| !data.is_empty()) {
            let _ = exec.types(data).await;
        }
    }

    async fn resize(&self, cols: u16, rows: u16) {
        // Those asked for while one is being sent are sent as the last of them.
        *lock(&self.window) = (cols, rows);
        let mut sent = self.sent.lock().await;
        let window = *lock(&self.window);
        if window != *sent
            && let Some(exec) = self.screen.exec()
        {
            *sent = window;
            let _ = exec.resize(window.0, window.1).await;
        }
    }

    async fn wait(&self) -> i32 {
        let mut status = self.screen.status.subscribe();
        let ended = status.wait_for(Option::is_some).await;
        ended.ok().and_then(|one| *one).unwrap_or(1)
    }

    async fn kill(&self) {
        self.killed.cancel();
        self.wait().await;
    }
}

#[async_trait]
impl Running for FarPty {
    async fn finished(&self) -> Result<Arc<Ended>, Failure> {
        Ok(Arc::new(Ended {
            status: self.wait().await,
            ..Ended::default()
        }))
    }

    fn kills(&self) {
        self.killed.cancel();
    }

    async fn kill(&self) {
        Pty::kill(self).await;
    }
}
