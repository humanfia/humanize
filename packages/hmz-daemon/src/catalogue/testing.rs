//! What the tests of this module are made with: a source on this machine, and a clock set by hand.

use std::sync::{Arc, Mutex};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::TcpListener;

use super::source::Reading;
use crate::seam::fake::FakeClock;
use crate::session::lock;

pub const READING: Reading = Reading {
    patience: Duration::from_secs(5),
    most: 1 << 20,
    plain: true,
};

/// A clock that says it is now, and stands still.
pub fn clock() -> Arc<FakeClock> {
    let clock = FakeClock::new(false);
    clock.passes(SystemTime::now().duration_since(UNIX_EPOCH).unwrap());
    clock
}

/// A server that answers every request with what it is set to, and keeps what it was asked.
pub struct Server {
    pub url: String,
    answer: Arc<Mutex<Vec<u8>>>,
    heard: Arc<Mutex<Vec<Vec<u8>>>>,
}

impl Server {
    pub async fn new(status: &str, headers: &str, body: &str) -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!("http://{}/data", listener.local_addr().unwrap());
        let (answer, heard) = (Arc::default(), Arc::default());
        let server = Self { url, answer, heard };
        server.answers(status, headers, body);
        let (answer, heard) = (server.answer.clone(), server.heard.clone());
        tokio::spawn(async move {
            while let Ok((mut stream, _)) = listener.accept().await {
                let said = whole(&mut stream).await;
                lock(&heard).push(said);
                let answer = lock(&answer).clone();
                let _ = stream.write_all(&answer).await;
            }
        });
        server
    }

    pub fn answers(&self, status: &str, headers: &str, body: &str) {
        let length = body.len();
        let said = format!(
            "HTTP/1.1 {status}\r\nContent-Length: {length}\r\nConnection: close\r\n{headers}\r\n{body}"
        );
        *lock(&self.answer) = said.into_bytes();
    }

    /// Every request so far, whole.
    pub fn heard(&self) -> Vec<String> {
        let text = |one: &Vec<u8>| String::from_utf8_lossy(one).into_owned();
        lock(&self.heard).iter().map(text).collect()
    }
}

async fn whole(stream: &mut tokio::net::TcpStream) -> Vec<u8> {
    let mut said = Vec::new();
    loop {
        let text = String::from_utf8_lossy(&said).to_lowercase();
        if let Some(head) = text.find("\r\n\r\n") {
            let length = text[..head].split("content-length: ").nth(1);
            let length = length.and_then(|one| one.lines().next()?.parse().ok());
            if said.len() >= head + 4 + length.unwrap_or(0) {
                return said;
            }
        }
        match stream.read_buf(&mut said).await {
            Ok(1..) => {}
            _ => return said,
        }
    }
}
