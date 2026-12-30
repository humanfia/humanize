//! The callback socket: a flow worker's connections, each let in by its token and its uid.

use std::fs;
use std::io;
use std::os::unix::fs::{FileTypeExt, MetadataExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use crate::wire::flow::{CallbackHelloParams, method};
use crate::wire::line::{Read, longest, next};
use serde_json::Value;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::unix::{OwnedReadHalf, OwnedWriteHalf};
use tokio::net::{UnixListener, UnixStream};
use tokio_util::sync::CancellationToken;

use super::rpc::too_long;
use super::talk::{Dispatch, Speaker, Talk};
use crate::places::ensure_own_dir;

/// How long a connection is given to say who it is.
const GREETING: Duration = Duration::from_secs(30);

/// How many hexadecimal digits a socket is named by, those that say whose it is included: a longer
/// name would leave fewer directories whose path a socket may have.
const NAMED: usize = 12;
/// How many names are tried where each is taken.
const TRIES: usize = 100;

/// One worker's socket, gone from the disk and shut once let go of.
pub struct Socket {
    pub at: PathBuf,
    pub token: String,
    open: CancellationToken,
}

impl Socket {
    /// Listens under a directory for the connections of one worker of a process, named by `whose`.
    pub fn open(
        under: &Path,
        whose: &str,
        talk: Arc<Talk>,
        dispatch: Arc<dyn Dispatch>,
    ) -> io::Result<Self> {
        ensure_own_dir(under).map_err(io::Error::other)?;
        let (at, listener) = listens(under, whose)?;
        let open = CancellationToken::new();
        let one = Self {
            at,
            token: hex::encode(rand::random::<[u8; 32]>()),
            open: open.clone(),
        };
        fs::set_permissions(&one.at, fs::Permissions::from_mode(0o600))?;
        let token = one.token.clone();
        tokio::spawn(async move {
            loop {
                let stream = tokio::select! {
                    () = open.cancelled() => return,
                    taken = listener.accept() => match taken {
                        Ok((stream, _)) => stream,
                        // Out of descriptors, say: another may be let go of meanwhile.
                        Err(_) => {
                            tokio::time::sleep(Duration::from_millis(50)).await;
                            continue;
                        }
                    },
                };
                let (talk, dispatch) = (talk.clone(), dispatch.clone());
                let (token, open) = (token.clone(), open.clone());
                tokio::spawn(async move {
                    let speaker = Speaker::default();
                    tokio::select! {
                        () = open.cancelled() => {}
                        _ = serves(stream, &token, &talk, &speaker, &*dispatch) => {}
                    }
                    talk.hung_up(&speaker).await;
                });
            }
        });
        Ok(one)
    }
}

impl Drop for Socket {
    fn drop(&mut self) {
        self.open.cancel();
        let _ = fs::remove_file(&self.at);
    }
}

fn listens(under: &Path, whose: &str) -> io::Result<(PathBuf, UnixListener)> {
    let mut tries = 1..=TRIES;
    loop {
        let own = uuid::Uuid::new_v4().simple().to_string();
        let own = &own[..NAMED - whose.len()];
        let at = under.join(format!("flow-{whose}{own}.sock"));
        match UnixListener::bind(&at) {
            Err(why) if why.kind() == io::ErrorKind::AddrInUse && tries.next().is_some() => {}
            bound => return bound.map(|listener| (at, listener)),
        }
    }
}

/// The sockets under a directory that the workers of a process called back on, named by `whose`:
/// this user's own, and nothing else that has such a name.
pub fn left(under: &Path, whose: &str) -> Vec<PathBuf> {
    let own = |name: &str| {
        let own = name.strip_prefix("flow-")?.strip_suffix(".sock")?;
        let own = own.strip_prefix(whose)?;
        let hex = |one: u8| matches!(one, b'0'..=b'9' | b'a'..=b'f');
        (whose.len() + own.len() == NAMED && own.bytes().all(hex)).then_some(())
    };
    let user = nix::unistd::getuid().as_raw();
    let there = fs::read_dir(under).into_iter().flatten().flatten();
    there
        .filter(|one| one.file_name().to_str().and_then(own).is_some())
        // Of a link, what it is itself.
        .filter(|one| {
            let of = one.metadata();
            of.is_ok_and(|of| of.file_type().is_socket() && of.uid() == user)
        })
        .map(|one| one.path())
        .collect()
}

async fn serves(
    stream: UnixStream,
    token: &str,
    talk: &Talk,
    speaker: &Speaker,
    dispatch: &dyn Dispatch,
) -> io::Result<()> {
    if peer(&stream)? != nix::unistd::getuid().as_raw() {
        return Ok(());
    }
    let (from, mut to) = stream.into_split();
    let mut from = BufReader::with_capacity(longest::FLOW, from);
    let hello = tokio::time::timeout(GREETING, next(&mut from, longest::FLOW, false)).await;
    match hello {
        Ok(Ok(Read::Line(line))) if greets(&line, token) => {}
        _ => return Ok(()),
    }
    loop {
        match next(&mut from, longest::FLOW, false).await? {
            Read::End => return Ok(()),
            Read::TooLong => return refuses(from, to).await,
            Read::Line(line) => {
                let answered = tokio::select! {
                    biased;
                    said = talk.answer(&line, speaker, dispatch) => said,
                    () = closes(&mut from) => return Ok(()),
                };
                if let Some(answered) = answered {
                    let written = to.write_all(&answered).await;
                    if written.is_err() {
                        talk.unheard(&answered);
                    }
                    written?;
                    speaker.written();
                }
            }
        }
    }
}

/// The uid of whoever connected. One that has hung up since is still told from another user's:
/// what it said before is to be heard, a call it gave up among it.
#[cfg(not(target_os = "macos"))]
fn peer(stream: &UnixStream) -> io::Result<u32> {
    Ok(stream.peer_cred()?.uid())
}

/// The same, of what macOS kept as it connected: `peer_cred` asks for its pid too, which macOS
/// says of nobody that has hung up.
#[cfg(target_os = "macos")]
fn peer(stream: &UnixStream) -> io::Result<u32> {
    Ok(nix::unistd::getpeereid(stream)?.0.as_raw())
}

/// Says that a line is too long, and reads the rest of it away: closed over what was not read,
/// the connection would be reset, and the answer lost with it.
async fn refuses(mut from: BufReader<OwnedReadHalf>, mut to: OwnedWriteHalf) -> io::Result<()> {
    to.write_all(&too_long()).await?;
    to.shutdown().await?;
    let away = async {
        while let Ok(some) = from.fill_buf().await
            && !some.is_empty()
        {
            let read = some.len();
            from.consume(read);
        }
    };
    let _ = tokio::time::timeout(GREETING, away).await;
    Ok(())
}

/// Whether a first line is the greeting of whoever holds the token.
fn greets(line: &[u8], token: &str) -> bool {
    let Ok(mut said) = serde_json::from_slice::<Value>(line) else {
        return false;
    };
    if said["method"] != method::CALLBACK_HELLO || said.get("id").is_some() {
        return false;
    }
    let said = serde_json::from_value::<CallbackHelloParams>(said["params"].take());
    said.is_ok_and(|said| same(said.token.as_bytes(), token.as_bytes()))
}

/// Compares in a time that says nothing of where two differ.
fn same(one: &[u8], other: &[u8]) -> bool {
    let differ = one.iter().zip(other).fold(0, |all, (a, b)| all | (a ^ b));
    one.len() == other.len() && differ == 0
}

/// Waits for the other end to close, reading nothing it has sent meanwhile.
async fn closes(from: &mut BufReader<OwnedReadHalf>) {
    match from.fill_buf().await {
        // What came is read once the call before it is answered; until then a close behind it
        // is not seen.
        Ok(some) if !some.is_empty() => std::future::pending().await,
        _ => {}
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// REQ-FLOW-014: whose a connection is can be told of one that has hung up.
    #[tokio::test]
    async fn whoever_has_hung_up_is_still_told_from_another_user() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("s");
        let listener = UnixListener::bind(&at).unwrap();
        drop(std::os::unix::net::UnixStream::connect(&at).unwrap());
        let (stream, _) = listener.accept().await.unwrap();
        // Why `peer` asks otherwise there. Once this fails, `peer_cred` does on a Mac too.
        #[cfg(target_os = "macos")]
        assert_eq!(
            stream.peer_cred().unwrap_err().raw_os_error(),
            Some(libc::ENOTCONN)
        );
        assert_eq!(peer(&stream).unwrap(), nix::unistd::getuid().as_raw());
    }
}
