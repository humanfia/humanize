//! Archives fetched over HTTPS, through no proxy, and whole or not at all.

use std::error::Error;
use std::fs;
use std::path::Path;
use std::time::Duration;

use reqwest::redirect::Policy;
use reqwest::{Client, Url};
use tokio::io::AsyncWriteExt;
use tokio::runtime::Handle;

use super::manifest::reason;
use super::names::plain;
use super::placing::Holding;
use super::source::name_of;

/// How long a server is given to say anything more.
const PATIENCE: Duration = Duration::from_secs(60);
/// The most one may weigh: far beyond any package.
const MOST: u64 = 1 << 30;

/// Downloads an archive to a file, in place of what is there. It waits, so that it is called where
/// that may block, on a thread of a runtime.
pub fn download(url: &str, to: &Path) -> Result<(), String> {
    fetched(url, to, "https", MOST)
}

fn fetched(url: &str, to: &Path, scheme: &'static str, most: u64) -> Result<(), String> {
    let shown = plain(url);
    if !url.starts_with(&format!("{scheme}://")) {
        return Err(format!("{shown} is not an {scheme}:// URL"));
    }
    let holding = Holding::beside(to, PATIENCE * 10)?;
    let made = holding.0.join(name_of(to));
    let failed = |why: String| format!("{shown} could not be downloaded: {why}");
    let more = Handle::current().block_on(taken(url, &made, scheme, most));
    if more.map_err(failed)? {
        return Err(format!("{shown} is larger than {} MiB", most >> 20));
    }
    fs::rename(&made, to).map_err(|why| failed(reason(&why)))
}

/// Writes what a URL answers to a file. Whether there was more of it than there may be.
async fn taken(url: &str, to: &Path, scheme: &'static str, most: u64) -> Result<bool, String> {
    let followed = Policy::custom(move |asked| {
        if asked.url().scheme() != scheme {
            let to = plain(asked.url().as_str());
            return asked.error(format!("redirected to {to}, not {scheme}://"));
        }
        Policy::default().redirect(asked)
    });
    let client = Client::builder()
        .no_proxy()
        .redirect(followed)
        .connect_timeout(PATIENCE)
        .read_timeout(PATIENCE)
        .user_agent("hmz")
        .build()
        .map_err(|why| said(&why))?;
    let url = Url::parse(url).map_err(|why| why.to_string())?;
    let mut got = client.get(url).send().await.map_err(|why| said(&why))?;
    if !got.status().is_success() {
        return Err(format!("HTTP Error {}", got.status()));
    }
    let mut into = tokio::fs::File::create(to)
        .await
        .map_err(|why| reason(&why))?;
    let mut total = 0;
    while let Some(chunk) = got.chunk().await.map_err(|why| said(&why))? {
        total += chunk.len() as u64;
        if total > most {
            return Ok(true);
        }
        into.write_all(&chunk).await.map_err(|why| reason(&why))?;
    }
    into.flush().await.map_err(|why| reason(&why))?;
    Ok(false)
}

/// The cause at the bottom of an error, which is the one that says anything.
fn said(why: &reqwest::Error) -> String {
    let mut why: &dyn Error = why;
    while let Some(under) = why.source() {
        why = under;
    }
    plain(&why.to_string())
}

#[cfg(test)]
mod tests {
    use std::io::{Read, Write};
    use std::net::TcpListener;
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
        let does = move || fetched(&url, &to, "http", most);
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
            why.ends_with("could not be downloaded: HTTP Error 404 Not Found"),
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

        assert_eq!(fs::read(&to).unwrap(), b"held");
        assert_eq!(left(), 1);
    }

    #[test]
    fn only_https_is_downloaded() {
        let why = download("http://u:tok@h.test/x.zip", Path::new("/nowhere/x.zip")).unwrap_err();
        assert_eq!(why, "http://***@h.test/x.zip is not an https:// URL");
    }
}
