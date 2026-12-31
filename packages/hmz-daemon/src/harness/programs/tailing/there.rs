//! What is asked of the other machine, each by one of the [`scripts`].

use std::collections::BTreeSet;
use std::sync::Arc;
use std::time::Duration;

use tokio_util::sync::CancellationToken;

use super::{Home, Log, Piece, globs, scripts};
use crate::coganchor::anchor::{Anchor, Start};
use crate::coganchor::running::{Status, Stream};
use crate::seam::reach::ControllerSession;

/// How long it may say nothing: well under what the end of a turn that is given up is waited for.
const QUIET: Duration = Duration::from_secs(20);
/// How long one command may take that goes on saying something.
pub const ASKING: Duration = Duration::from_secs(if cfg!(test) { 6 } else { 120 });
/// The most a listing may come to.
const LISTING: usize = 16 << 20;
/// How much is kept of why a command failed.
const WHY: usize = 4 << 10;

/// Why something did not come of a command.
pub struct Failed {
    pub why: String,
    /// Whether it went on to say something, and had not said all in its time.
    pub is_slow: bool,
}

impl From<String> for Failed {
    fn from(why: String) -> Self {
        Self {
            why,
            is_slow: false,
        }
    }
}

impl From<Failed> for String {
    fn from(failed: Failed) -> Self {
        failed.why
    }
}

/// What comes of something, unless it takes too long, or nobody waits for it any more.
async fn within<T>(
    stop: &CancellationToken,
    longest: Duration,
    does: impl Future<Output = T>,
) -> Result<T, String> {
    tokio::select! {
        biased;
        () = stop.cancelled() => Err("it was given up".to_owned()),
        done = tokio::time::timeout(longest, does) => {
            done.map_err(|_| "it takes too long".to_owned())
        }
    }
}

/// Opens the machine.
pub async fn opened(
    controller: &Arc<dyn ControllerSession>,
    target: &str,
    stop: &CancellationToken,
) -> Result<Anchor, String> {
    let opens = Anchor::open(controller, target, &[("/", "/")], None);
    let anchor = within(stop, QUIET, opens).await?;
    anchor.map_err(|why| why.message)
}

/// What one of the scripts wrote, run there with these words, or why it did not.
async fn ran(
    anchor: &Anchor,
    script: &str,
    home: &Home,
    words: Vec<String>,
    most: usize,
    stop: &CancellationToken,
) -> Result<Vec<u8>, Failed> {
    let moved = if home.moved { "moved" } else { "" };
    let argv = [
        "/bin/sh",
        "-c",
        script,
        "humanize",
        &home.at,
        &home.within,
        moved,
    ];
    let argv = argv.map(str::to_owned).into_iter().chain(words);
    let running = within(stop, QUIET, anchor.start(Start::new(argv, "/"))).await?;
    let running = running.map_err(|why| why.message)?;
    // One that has ended by now reads nothing.
    let _ = within(stop, QUIET, running.finish()).await?;
    let (mut out, mut err) = (Vec::new(), Vec::new());
    let reads = async {
        while let Some((stream, data)) = within(stop, QUIET, running.read()).await? {
            match stream {
                Stream::Out if out.len() + data.len() > most => {
                    return Err("it says more than is read".to_owned());
                }
                Stream::Out => out.extend(data),
                Stream::Err => err.extend(data.into_iter().take(WHY - err.len())),
            }
        }
        Ok(running.wait().await)
    };
    let read = within(stop, ASKING, reads).await;
    let read = read.map_err(|why| Failed {
        why,
        is_slow: !stop.is_cancelled(),
    });
    match read?? {
        Status::Exited(0) if running.dropped() == 0 => Ok(out),
        Status::Exited(0) => Err("it says more than is read".to_owned().into()),
        Status::Lost => Err("the way there is gone".to_owned().into()),
        status => {
            let said = String::from_utf8_lossy(&err);
            let code = status.code();
            let why = format!("the shell there ended with {code}: {}", said.trim());
            Err(why.into())
        }
    }
}

/// The logs there are of these patterns under a home.
pub async fn listed(
    anchor: &Anchor,
    home: &Home,
    patterns: &[String],
    stop: &CancellationToken,
) -> Result<Vec<Log>, String> {
    let roots: BTreeSet<_> = patterns
        .iter()
        .map(|one| match globs::root(one) {
            "" => ".".to_owned(),
            root => root.to_owned(),
        })
        .collect();
    let text = |one: &str| one.to_owned();
    let mut words: Vec<String> = roots.into_iter().collect();
    words.extend(["-type", "f", "("].map(text));
    for (at, one) in patterns.iter().enumerate() {
        words.extend((at > 0).then(|| text("-o")));
        words.extend([text("-path"), one.clone()]);
    }
    words.push(text(")"));
    let said = ran(anchor, scripts::LIST, home, words, LISTING, stop).await?;
    let matching: Vec<_> = patterns
        .iter()
        .filter_map(|one| globs::matching(one))
        .collect();
    let logs = said.split(|one| *one == b'\n').filter_map(|line| {
        let mut parts = std::str::from_utf8(line).ok()?.splitn(3, ' ');
        let log = Log {
            size: parts.next()?.parse().ok()?,
            is: parts.next()?.to_owned(),
            path: parts.next()?.to_owned(),
        };
        // A name may be made to read as more than one line.
        let leads_away = log.path.starts_with('/') || log.path.split('/').any(|one| one == "..");
        let is_named = matching.iter().any(|one| one.is_match(&log.path));
        (is_named && !leads_away).then_some(log)
    });
    Ok(logs.collect())
}

/// What there is of each of these, None for one that is no longer the file it was or so long; or
/// None for all of them, where one was cut short as it was read.
pub async fn read(
    anchor: &Anchor,
    home: &Home,
    pieces: &[Piece],
    stop: &CancellationToken,
) -> Result<Option<Vec<Option<Vec<u8>>>>, Failed> {
    let (mut words, mut sizes) = (Vec::new(), Vec::new());
    for one in pieces {
        let (from, to) = (one.from.to_string(), one.to.to_string());
        words.extend([one.log.path.clone(), one.log.is.clone(), from, to]);
        sizes.push((one.to - one.from) as usize);
    }
    let most = sizes.iter().sum::<usize>() + sizes.len() * 2;
    let said = ran(anchor, scripts::READ, home, words, most, stop).await?;
    let mut rest = said.as_slice();
    let mut all = Vec::new();
    for size in sizes {
        if let Some(after) = rest.strip_prefix(b"-\n") {
            rest = after;
            all.push(None);
            continue;
        }
        let Some((data, after)) = rest
            .strip_prefix(b"+\n")
            .and_then(|rest| rest.split_at_checked(size))
        else {
            return Ok(None);
        };
        rest = after;
        all.push(Some(data.to_vec()));
    }
    Ok(rest.is_empty().then_some(all))
}
