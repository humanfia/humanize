//! Foreground TCP connector (`hmz-connector tcp <ADDR:PORT>`).

use std::io::Write;
use std::time::Duration;

use socket2::{SockRef, TcpKeepalive};
use tokio::net::{TcpListener, TcpStream};
use tokio::signal::unix::{SignalKind, signal as unix_signal};

use crate::ingress::carry_to_ingress;
use crate::route::{format_tcp_route, parse_host_port};
use crate::secrets::SecretsStore;

const POLL_INTERVAL: Duration = Duration::from_millis(500);
const INITIAL_BACKOFF: Duration = Duration::from_secs(1);
const MAX_BACKOFF: Duration = Duration::from_secs(60);

/// How often a machine that says nothing is asked whether it is still there, and how many times
/// it may not answer: as `ssh` is told for a route of its own.
const ASKS: Duration = Duration::from_secs(15);
const UNANSWERED: u32 = 3;

/// Has a carrier send what it is given at once, and end once the machine at its other end is gone
/// without a word: nothing else would tell of it while neither side has anything to say.
pub(crate) fn kept(stream: &TcpStream) {
    let _ = stream.set_nodelay(true);
    let asks = TcpKeepalive::new()
        .with_time(ASKS)
        .with_interval(ASKS)
        .with_retries(UNANSWERED);
    if let Err(why) = SockRef::from(stream).set_tcp_keepalive(&asks) {
        tracing::warn!("tcp: a peer that vanishes will not be found out: {why}");
    }
}

pub async fn run(addr_arg: &str) -> i32 {
    let (host, port) = match parse_host_port(addr_arg) {
        Ok(pair) => pair,
        Err(why) => {
            eprintln!("error: {why}");
            return 2;
        }
    };

    let secrets = SecretsStore::default_store();

    let mut sigterm = match unix_signal(SignalKind::terminate()) {
        Ok(s) => s,
        Err(why) => {
            eprintln!("error: failed to register SIGTERM handler: {why}");
            return 1;
        }
    };
    let mut sigint = match unix_signal(SignalKind::interrupt()) {
        Ok(s) => s,
        Err(why) => {
            eprintln!("error: failed to register SIGINT handler: {why}");
            return 1;
        }
    };
    // SIGHUP is ignored; secrets.json is reloaded on every poll & handshake.
    let _sighup = unix_signal(SignalKind::hangup()).ok();

    let mut listener: Option<TcpListener> = None;
    let mut backoff = INITIAL_BACKOFF;
    let mut next_bind_attempt = tokio::time::Instant::now();
    let mut poll = tokio::time::interval(POLL_INTERVAL);
    let mut next_accept = next_bind_attempt;

    loop {
        if let Some(ref active) = listener {
            tokio::select! {
                _ = sigterm.recv() => {
                    drop(listener);
                    return 0;
                }
                _ = sigint.recv() => {
                    drop(listener);
                    return 0;
                }
                _ = poll.tick() => {
                    if !secrets.has_any() {
                        tracing::info!("tcp: all secrets removed; closing listener");
                        listener = None;
                        backoff = INITIAL_BACKOFF;
                        next_bind_attempt = tokio::time::Instant::now();
                    }
                }
                accepted = async {
                    tokio::time::sleep_until(next_accept).await;
                    active.accept().await
                } => {
                    match accepted {
                        Ok((stream, _peer)) => {
                            kept(&stream);
                            let store = secrets.clone();
                            tokio::spawn(async move {
                                carry_to_ingress(stream, store, "tcp").await;
                            });
                        }
                        Err(why) => {
                            // Out of descriptors, the peer waits on and would be met with the
                            // same at once.
                            tracing::warn!("tcp: accept error: {why}");
                            next_accept = tokio::time::Instant::now() + INITIAL_BACKOFF;
                        }
                    }
                }
            }
        } else {
            tokio::select! {
                _ = sigterm.recv() => {
                    return 0;
                }
                _ = sigint.recv() => {
                    return 0;
                }
                _ = poll.tick() => {
                    if !secrets.has_any() {
                        backoff = INITIAL_BACKOFF;
                        continue;
                    }
                    let now = tokio::time::Instant::now();
                    if now < next_bind_attempt {
                        continue;
                    }
                    match TcpListener::bind((host.as_str(), port)).await {
                        Ok(bound) => {
                            let local = match bound.local_addr() {
                                Ok(a) => a,
                                Err(why) => {
                                    tracing::warn!("tcp: local_addr failed: {why}");
                                    continue;
                                }
                            };
                            let mut stdout = std::io::stdout().lock();
                            let _ = writeln!(
                                stdout,
                                "{}",
                                format_tcp_route(&local.ip().to_string(), local.port())
                            );
                            let _ = stdout.flush();
                            listener = Some(bound);
                            backoff = INITIAL_BACKOFF;
                        }
                        Err(why) => {
                            tracing::warn!(
                                "tcp: bind {host}:{port} failed: {why}; retrying in {}s",
                                backoff.as_secs()
                            );
                            next_bind_attempt = now + backoff;
                            backoff = (backoff * 2).min(MAX_BACKOFF);
                        }
                    }
                }
            }
        }
    }
}
