//! Archives fetched over HTTPS, through no proxy, and whole or not at all.

use std::collections::HashMap;
use std::error::Error;
use std::ffi::CStr;
use std::path::Path;
use std::time::{Duration, Instant};
use std::{fs, io};

use reqwest::header::LOCATION;
use reqwest::redirect::Policy;
use reqwest::{Client, Response, Url};
use tokio::io::AsyncWriteExt;
use tokio::runtime::Handle;

use super::names::plain;
use super::placing::{Holding, Turn, unmoved};
use super::program::{GIVEN_UP, cancelled};
use super::source::name_of;
use crate::epic::{strerror, whole};

/// How long a server is given to say anything more.
const PATIENCE: Duration = Duration::from_secs(60);
/// The most one may weigh: far beyond any package.
const MOST: u64 = 1 << 30;

/// Downloads an archive to a file, in place of what is there. It waits, so that it is called where
/// that may block, on a thread of a runtime.
pub fn download(url: &str, to: &Path) -> Result<(), String> {
    fetched(url, to, "https", MOST, PATIENCE)
}

/// Downloads an archive of Humanize's own repository, which no server may send on to elsewhere: by
/// the proxy the environment names, where it names one, and by `until`.
pub fn humanizes(url: &str, to: &Path, until: Instant) -> Result<(), String> {
    from_humanize(url, to, "https", until)
}

/// As [`humanizes`] does, of a URL of this scheme.
pub(crate) fn from_humanize(
    url: &str,
    to: &Path,
    scheme: &str,
    until: Instant,
) -> Result<(), String> {
    if !url.starts_with(&format!("{scheme}://")) {
        return Err(format!("{} is not an {scheme}:// URL", plain(url)));
    }
    let client = Client::builder()
        .redirect(Policy::none())
        .connect_timeout(PATIENCE)
        .read_timeout(PATIENCE)
        .user_agent("hmz")
        .build();
    let cancelled = cancelled();
    let does = async {
        let client = client.map_err(|why| Fault::Theirs(said(&why)))?;
        let url = Url::parse(url).map_err(|why| Fault::Theirs(why.to_string()))?;
        let asked = client.get(url).send().await;
        writes(asked.map_err(|why| lost(&why))?, to, MOST).await
    };
    let more = Handle::current().block_on(async {
        tokio::select! {
            more = tokio::time::timeout_at(until.into(), does) => more,
            () = cancelled.cancelled() => return Err(GIVEN_UP.to_owned()),
        }
        .map_err(|_| "there was no time left for it".to_owned())
    })?;
    match more {
        Ok(false) => Ok(()),
        Ok(true) => Err(format!("it is larger than {} MiB", MOST >> 20)),
        Err(Fault::Theirs(why) | Fault::Ours(why)) => Err(why),
    }
}

fn fetched(
    url: &str,
    to: &Path,
    scheme: &'static str,
    most: u64,
    patience: Duration,
) -> Result<(), String> {
    let shown = plain(url);
    if !url.starts_with(&format!("{scheme}://")) {
        return Err(format!("{shown} is not an {scheme}:// URL"));
    }
    // However long another of it takes, what that has so far is not taken for left behind.
    let _turn = Turn::at(to)?;
    let holding = Holding::beside(to, PATIENCE * 10)?;
    let made = holding.0.join(name_of(to));
    let cancelled = cancelled();
    let more = Handle::current().block_on(async {
        tokio::select! {
            more = taken(url, &made, scheme, most, patience) => more,
            () = cancelled.cancelled() => Err(Fault::Ours(GIVEN_UP.to_owned())),
        }
    });
    match more {
        Ok(false) => {}
        Ok(true) => return Err(format!("{shown} is larger than {} MiB", most >> 20)),
        Err(Fault::Theirs(why)) => {
            return Err(format!("{shown} could not be downloaded: {why}"));
        }
        Err(Fault::Ours(why)) => return Err(why),
    }
    fs::rename(&made, to).map_err(|why| unmoved(&why, &made, to))
}

/// Why nothing was downloaded: for what a server or the way to it does, or for what this machine
/// does.
enum Fault {
    Theirs(String),
    Ours(String),
}

impl From<io::Error> for Fault {
    fn from(why: io::Error) -> Self {
        Self::Ours(unnamed(&why))
    }
}

/// Writes what a URL answers to a file. Whether there was more of it than there may be.
async fn taken(
    url: &str,
    to: &Path,
    scheme: &'static str,
    most: u64,
    patience: Duration,
) -> Result<bool, Fault> {
    let client = Client::builder()
        .no_proxy()
        // Each server is asked by a request of its own: the time for an answer runs through all
        // that one request follows.
        .redirect(Policy::none())
        // The shorter, as that of an answer runs from before there is a connection: which of the two
        // it was that took too long is said.
        .connect_timeout(patience * 9 / 10)
        .read_timeout(patience)
        // The system would else give a connection up before either.
        .tcp_keepalive(None);
    #[cfg(any(target_os = "linux", target_os = "android"))]
    let client = client.tcp_user_timeout(None);
    let client = client.user_agent("hmz").build();
    let client = client.map_err(|why| Fault::Theirs(said(&why)))?;
    let url = Url::parse(url).map_err(|why| Fault::Theirs(why.to_string()))?;
    writes(answered(&client, url, scheme).await?, to, most).await
}

/// Writes what was answered to a file, where it is what was asked for. Whether there was more of it
/// than there may be.
async fn writes(mut got: Response, to: &Path, most: u64) -> Result<bool, Fault> {
    let status = got.status();
    if !status.is_success() {
        let why = status.canonical_reason().unwrap_or("");
        let why = format!("HTTP Error {}: {why}", status.as_u16());
        return Err(Fault::Theirs(why));
    }
    let into = tokio::fs::File::create(to).await;
    let mut into = into.map_err(|why| Fault::Ours(whole(&why, to)))?;
    let mut total = 0;
    while let Some(chunk) = got.chunk().await.map_err(|why| lost(&why))? {
        total += chunk.len() as u64;
        if total > most {
            return Ok(true);
        }
        into.write_all(&chunk).await?;
    }
    into.flush().await?;
    Ok(false)
}

/// What is answered where a URL leads, over one scheme only.
async fn answered(client: &Client, mut url: Url, scheme: &str) -> Result<Response, Fault> {
    let mut been = HashMap::new();
    loop {
        let got = client.get(url.clone()).send().await;
        let got = got.map_err(|why| match why.is_connect() {
            true => Fault::Theirs(format!("<urlopen error {}>", said(&why))),
            false => lost(&why),
        })?;
        let Some(next) = onward(&url, &got) else {
            return Ok(got);
        };
        if next.scheme() != scheme {
            let to = plain(next.as_str());
            let why = format!("<urlopen error redirected to {to}, not {scheme}://>");
            return Err(Fault::Theirs(why));
        }
        let many = been.len();
        let times = been.entry(next.clone()).or_insert(0);
        if *times >= 4 || many >= 10 {
            let status = got.status();
            let (number, why) = (status.as_u16(), status.canonical_reason().unwrap_or(""));
            return Err(Fault::Theirs(format!(
                "HTTP Error {number}: The HTTP server returned a redirect error that would lead to \
                 an infinite loop.\nThe last 30x error message was:\n{why}"
            )));
        }
        *times += 1;
        url = next;
    }
}

/// Where an answer sends whoever asked. Whom the URL signs in as is told the same server again, and
/// no other.
fn onward(url: &Url, got: &Response) -> Option<Url> {
    if !matches!(got.status().as_u16(), 301 | 302 | 303 | 307 | 308) {
        return None;
    }
    let to = got.headers().get(LOCATION)?;
    let mut next = url.join(std::str::from_utf8(to.as_bytes()).ok()?).ok()?;
    if next.origin() == url.origin() && next.username().is_empty() && next.password().is_none() {
        next.set_username(url.username()).ok()?;
        next.set_password(url.password()).ok()?;
    }
    Some(next)
}

/// What the system says of a call that failed, of no file, with its number.
fn unnamed(why: &io::Error) -> String {
    if let Some(number) = why.raw_os_error() {
        return format!("[Errno {number}] {}", strerror(why));
    }
    let said = why.to_string();
    // Of a host that is not found, whose errors have numbers of their own.
    let sought = said.strip_prefix("failed to lookup address information: ");
    let number = sought.and_then(|sought| {
        let all = [
            libc::EAI_NONAME,
            libc::EAI_AGAIN,
            libc::EAI_FAIL,
            libc::EAI_NODATA,
        ];
        all.into_iter().find(|number| {
            // SAFETY: a text of the C library's own, that ends in a NUL and is never freed.
            let named = unsafe { CStr::from_ptr(libc::gai_strerror(*number)) };
            named.to_bytes() == sought.as_bytes()
        })
    });
    match (number, sought) {
        (Some(number), Some(sought)) => format!("[Errno {number}] {sought}"),
        _ => said,
    }
}

/// The cause at the bottom of an error, which is the one that says anything.
fn bottom(why: &reqwest::Error) -> &(dyn Error + 'static) {
    let mut why: &(dyn Error + 'static) = why;
    loop {
        // One of the system's that TLS passes on is held in another, which does not name it as its
        // source.
        let held = why.downcast_ref::<io::Error>();
        let held = held.and_then(|why| why.get_ref()?.downcast_ref::<io::Error>());
        match held.map(|held| held as _).or_else(|| why.source()) {
            Some(under) => why = under,
            None => return why,
        }
    }
}

/// What is said of an error.
fn said(why: &reqwest::Error) -> String {
    let under = bottom(why);
    let system = under.downcast_ref::<io::Error>();
    match system {
        Some(system) if system.raw_os_error().is_some() => unnamed(system),
        _ if why.is_timeout() && why.is_connect() => "timed out".to_owned(),
        _ if why.is_timeout() => "The read operation timed out".to_owned(),
        Some(system) => unnamed(system),
        None => plain(&under.to_string()),
    }
}

/// Why no answer came of a server that was asked, or not all of it. What the system says of the
/// connection is said alone, but for that it took too long.
fn lost(why: &reqwest::Error) -> Fault {
    let system = bottom(why).downcast_ref::<io::Error>();
    let number = system.and_then(io::Error::raw_os_error);
    match number.is_some_and(|number| number != libc::ETIMEDOUT) {
        true => Fault::Ours(said(why)),
        false => Fault::Theirs(said(why)),
    }
}

#[cfg(test)]
mod tests {
    use std::io::{Read, Write};
    use std::net::{TcpListener, TcpStream};
    use std::path::PathBuf;

    use super::*;

    /// A server that answers every request with the same, and where it is.
    fn serving(answer: Vec<u8>) -> String {
        let server = TcpListener::bind("127.0.0.1:0").unwrap();
        let at = format!("http://{}", server.local_addr().unwrap());
        std::thread::spawn(move || {
            for asked in server.incoming() {
                let mut asked = asked.unwrap();
                let _ = asked.read(&mut [0; 4096]);
                let _ = asked.write_all(&answer);
            }
        });
        at
    }

    fn answer(status: &str, more: &str, body: &[u8]) -> Vec<u8> {
        let head = format!(
            "HTTP/1.1 {status}\r\ncontent-length: {}\r\nconnection: close\r\n{more}\r\n",
            body.len()
        );
        [head.as_bytes(), body].concat()
    }

    async fn asked(url: String, to: PathBuf, most: u64) -> Result<(), String> {
        let does = move || fetched(&url, &to, "http", most, PATIENCE);
        tokio::task::spawn_blocking(does).await.unwrap()
    }

    #[tokio::test]
    async fn an_archive_is_in_its_place_whole_or_not_at_all() {
        let root = tempfile::tempdir().unwrap();
        let to = root.path().join("downloads/x.zip");
        let left = || to.parent().unwrap().read_dir().unwrap().count();

        let good = serving(answer("200 OK", "", b"held"));
        asked(good.clone(), to.clone(), 4).await.unwrap();
        assert_eq!(fs::read(&to).unwrap(), b"held");

        let why = asked(good, to.clone(), 3).await.unwrap_err();
        assert!(why.ends_with("is larger than 0 MiB"), "{why}");
        let gone = serving(answer("404 Not Found", "", b""));
        let why = asked(gone, to.clone(), 4).await.unwrap_err();
        assert!(
            why.ends_with("could not be downloaded: HTTP Error 404: Not Found"),
            "{why}"
        );
        let cut = serving(b"HTTP/1.1 200 OK\r\ncontent-length: 9\r\n\r\nhel".to_vec());
        asked(cut, to.clone(), 99).await.unwrap_err();
        let away = "location: https://h.test/x.zip\r\n";
        let away = serving(answer("302 Found", away, b""));
        let why = asked(away, to.clone(), 99).await.unwrap_err();
        assert!(
            why.contains("redirected to https://h.test/x.zip, not http://"),
            "{why}"
        );
        let nowhere = serving(answer("302 Found", "", b""));
        let why = asked(nowhere, to.clone(), 99).await.unwrap_err();
        assert!(why.ends_with("HTTP Error 302: Found"), "{why}");
        let round = serving(answer("302 Found", "location: /x.zip\r\n", b""));
        let why = asked(round, to.clone(), 99).await.unwrap_err();
        assert!(
            why.ends_with(
                "could not be downloaded: HTTP Error 302: The HTTP server returned a redirect \
                 error that would lead to an infinite loop.\nThe last 30x error message was:\n\
                 Found"
            ),
            "{why}"
        );

        assert_eq!(fs::read(&to).unwrap(), b"held");
        assert_eq!(left(), 1);
    }

    /// Why nothing comes of a server that takes a connection and does this with it.
    async fn failed(scheme: &'static str, does: fn(TcpStream)) -> String {
        let server = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("{scheme}://{}/x.zip", server.local_addr().unwrap());
        std::thread::spawn(move || does(server.accept().unwrap().0));
        let root = tempfile::tempdir().unwrap();
        let to = root.path().join("x.zip");
        let (from, patience) = (url.clone(), Duration::from_secs(2));
        let asks = move || fetched(&from, &to, scheme, 99, patience);
        let why = tokio::task::spawn_blocking(asks).await.unwrap();
        why.unwrap_err().replace(&url, "URL")
    }

    /// Resets a connection once something is asked on it.
    fn resets(asked: TcpStream) {
        asked.peek(&mut [0]).unwrap();
        let at_once = libc::linger {
            l_onoff: 1,
            l_linger: 0,
        };
        nix::sys::socket::setsockopt(&asked, nix::sys::socket::sockopt::Linger, &at_once).unwrap();
    }

    #[tokio::test]
    async fn only_what_keeps_a_server_from_being_asked_is_an_error_of_opening_its_url() {
        let hangs = |asked: TcpStream| {
            std::thread::sleep(Duration::from_secs(5));
            drop(asked);
        };
        let slow = "URL could not be downloaded: ";
        let said = failed("http", hangs).await;
        assert_eq!(said, format!("{slow}The read operation timed out"));
        let said = failed("https", hangs).await;
        assert_eq!(said, format!("{slow}<urlopen error timed out>"));

        let reset = unnamed(&io::Error::from_raw_os_error(libc::ECONNRESET));
        assert_eq!(failed("http", resets).await, reset);
        let said = failed("https", resets).await;
        assert_eq!(said, format!("{slow}<urlopen error {reset}>"));
        let cut = |mut asked: TcpStream| {
            asked.peek(&mut [0]).unwrap();
            let _ = asked.write_all(b"HTTP/1.1 200 OK\r\ncontent-length: 9\r\n\r\nhel");
            // What was sent is read before it is lost to the reset.
            std::thread::sleep(Duration::from_millis(500));
            resets(asked);
        };
        assert_eq!(failed("http", cut).await, reset);
    }

    /// One the system gives up is said with the URL and its number, as one timed out here is.
    #[tokio::test]
    async fn a_connection_the_system_timed_out_is_no_fault_of_this_machine() {
        let gone = async { Err::<Vec<u8>, _>(io::Error::from_raw_os_error(libc::ETIMEDOUT)) };
        let body = reqwest::Body::wrap_stream(futures_util::stream::once(gone));
        let at = serving(answer("200 OK", "", b""));
        let why = Client::new().post(at).body(body).send().await.unwrap_err();
        assert!(why.is_timeout() && !why.is_connect(), "{why:?}");
        let Fault::Theirs(said) = lost(&why) else {
            panic!("said of this machine: {}", said(&why));
        };
        let system = unnamed(&io::Error::from_raw_os_error(libc::ETIMEDOUT));
        assert_eq!(said, system);
    }

    /// A server that answers what it is asked once so much time is over, and where it is.
    fn slowly(after: Duration, answer: Vec<u8>) -> String {
        let server = TcpListener::bind("127.0.0.1:0").unwrap();
        let at = format!("http://{}", server.local_addr().unwrap());
        std::thread::spawn(move || {
            let mut asked = server.accept().unwrap().0;
            let _ = asked.read(&mut [0; 4096]);
            std::thread::sleep(after);
            let _ = asked.write_all(&answer);
        });
        at
    }

    /// Each server a download is sent on to is given as long as the first.
    #[tokio::test]
    async fn every_server_on_the_way_has_a_time_of_its_own() {
        let root = tempfile::tempdir().unwrap();
        let to = root.path().join("x.zip");
        let after = Duration::from_millis(1300);
        let away = |at: &str| answer("302 Found", &format!("location: {at}/y.zip\r\n"), b"");
        let asks = |url: String| {
            let to = to.clone();
            let does = move || fetched(&url, &to, "http", 99, Duration::from_secs(2));
            async { tokio::task::spawn_blocking(does).await.unwrap() }
        };
        let last = slowly(after, answer("200 OK", "", b"held"));
        asks(slowly(after, away(&last))).await.unwrap();
        assert_eq!(fs::read(&to).unwrap(), b"held");

        // The last asks for more than it is given time for, and one never takes a connection.
        let hangs = slowly(Duration::from_secs(9), Vec::new());
        let url = slowly(after, away(&hangs));
        let slow = format!("{url} could not be downloaded: ");
        let why = asks(url).await.unwrap_err();
        assert_eq!(why, format!("{slow}The read operation timed out"));
        #[cfg(target_os = "linux")]
        {
            let (full, _held) = full();
            let url = slowly(after, away(&full));
            let slow = format!("{url} could not be downloaded: ");
            let why = asks(url).await.unwrap_err();
            assert_eq!(why, format!("{slow}<urlopen error timed out>"));
        }
    }

    /// Where a server is that has as many connections waiting as it lets, and what holds them:
    /// Linux drops what asks for another.
    #[cfg(target_os = "linux")]
    fn full() -> (String, impl Sized) {
        use nix::sys::socket::{
            AddressFamily, Backlog, SockFlag, SockType, SockaddrIn, bind, getsockname, listen,
            socket,
        };
        let (family, flags) = (AddressFamily::Inet, SockFlag::SOCK_CLOEXEC);
        let server = socket(family, SockType::Stream, flags, None).unwrap();
        let number = std::os::fd::AsRawFd::as_raw_fd(&server);
        bind(number, &SockaddrIn::new(127, 0, 0, 1, 0)).unwrap();
        listen(&server, Backlog::new(0).unwrap()).unwrap();
        let at: SockaddrIn = getsockname(number).unwrap();
        let address = std::net::SocketAddr::from(std::net::SocketAddrV4::from(at));
        let wait = Duration::from_millis(200);
        let tries = std::iter::from_fn(|| TcpStream::connect_timeout(&address, wait).ok());
        let held: Vec<TcpStream> = tries.take(64).collect();
        assert!(held.len() < 64, "it takes any number of connections");
        (format!("http://{address}"), (server, held))
    }

    /// Whom a URL signs in as is kept on the way to the same server, and told no other.
    #[tokio::test]
    async fn a_sign_in_goes_no_further_than_its_server() {
        let (tells, told) = std::sync::mpsc::channel();
        let server = |answers: Vec<Vec<u8>>| {
            let server = TcpListener::bind("127.0.0.1:0").unwrap();
            let at = server.local_addr().unwrap();
            let tells = tells.clone();
            std::thread::spawn(move || {
                for said in answers {
                    let mut asked = server.accept().unwrap().0;
                    let mut held = [0; 4096];
                    let many = asked.read(&mut held).unwrap();
                    let text = String::from_utf8_lossy(&held[..many]).to_lowercase();
                    tells.send(text.contains("authorization: basic")).unwrap();
                    asked.write_all(&said).unwrap();
                }
            });
            at
        };
        let to = |at: &str| answer("302 Found", &format!("location: {at}\r\n"), b"");
        let other = server(vec![answer("200 OK", "", b"held")]);
        let first = server(vec![to("/y.zip"), to(&format!("http://{other}/z.zip"))]);
        let root = tempfile::tempdir().unwrap();
        let url = format!("http://u:tok@{first}/x.zip");
        asked(url, root.path().join("x.zip"), 9).await.unwrap();
        let signed: Vec<bool> = told.try_iter().collect();
        assert_eq!(signed, [true, true, false]);
    }

    #[tokio::test]
    async fn one_path_is_downloaded_to_by_one_at_a_time() {
        use std::sync::Arc;
        use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
        use std::time::{Duration, Instant};
        let server = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}", server.local_addr().unwrap());
        let (going, most) = (Arc::new(AtomicUsize::new(0)), Arc::new(AtomicUsize::new(0)));
        let (counts, highest) = (going, most.clone());
        // Whether one is answered only once there is another.
        let together = Arc::new(AtomicBool::new(false));
        let joins = together.clone();
        std::thread::spawn(move || {
            for asked in server.incoming() {
                let (counts, highest) = (counts.clone(), highest.clone());
                let joins = joins.clone();
                std::thread::spawn(move || {
                    let mut asked = asked.unwrap();
                    let _ = asked.read(&mut [0; 4096]);
                    let now = counts.fetch_add(1, Ordering::SeqCst) + 1;
                    highest.fetch_max(now, Ordering::SeqCst);
                    std::thread::sleep(Duration::from_millis(200));
                    let until = Instant::now() + Duration::from_secs(20);
                    while joins.load(Ordering::SeqCst)
                        && highest.load(Ordering::SeqCst) < 2
                        && Instant::now() < until
                    {
                        std::thread::sleep(Duration::from_millis(5));
                    }
                    counts.fetch_sub(1, Ordering::SeqCst);
                    let _ = asked.write_all(&answer("200 OK", "", b"held"));
                });
            }
        });
        let root = tempfile::tempdir().unwrap();
        let to = |name: &str| asked(url.clone(), root.path().join(name), 9);
        let (one, other) = tokio::join!(to("x.zip"), to("x.zip"));
        one.and(other).unwrap();
        assert_eq!(most.load(Ordering::SeqCst), 1);
        together.store(true, Ordering::SeqCst);
        let (one, other) = tokio::join!(to("a.zip"), to("b.zip"));
        one.and(other).unwrap();
        assert_eq!(most.load(Ordering::SeqCst), 2);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn a_host_that_is_not_found_is_said_by_its_number() {
        let why = "failed to lookup address information: Name or service not known";
        let said = "[Errno -2] Name or service not known";
        assert_eq!(unnamed(&io::Error::other(why)), said);
        assert_eq!(unnamed(&io::Error::other("else")), "else");
        let full = io::Error::from_raw_os_error(libc::ENOSPC);
        assert_eq!(unnamed(&full), "[Errno 28] No space left on device");
    }

    #[test]
    fn only_https_is_downloaded() {
        let why = download("http://u:tok@h.test/x.zip", Path::new("/nowhere/x.zip")).unwrap_err();
        assert_eq!(why, "http://***@h.test/x.zip is not an https:// URL");
    }
}
