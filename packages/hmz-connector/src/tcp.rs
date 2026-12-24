//! Foreground TCP connector (`hmz-connector tcp <ADDR:PORT>`).

use std::io::Write;
use std::time::Duration;

use tokio::net::TcpListener;
use tokio::signal::unix::{SignalKind, signal as unix_signal};

use crate::ingress::carry_to_ingress;
use crate::route::{format_tcp_route, parse_host_port};
use crate::secrets::SecretsStore;

const POLL_INTERVAL: Duration = Duration::from_millis(500);
const INITIAL_BACKOFF: Duration = Duration::from_secs(1);
const MAX_BACKOFF: Duration = Duration::from_secs(60);

pub async fn run(addr_arg: &str) -> i32 {
    let (host, port) = match parse_host_port(addr_arg, true) {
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
                accepted = active.accept() => {
                    match accepted {
                        Ok((stream, _peer)) => {
                            let _ = stream.set_nodelay(true);
                            let store = secrets.clone();
                            tokio::spawn(async move {
                                carry_to_ingress(stream, store, "tcp").await;
                            });
                        }
                        Err(why) => {
                            tracing::warn!("tcp: accept error: {why}");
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
