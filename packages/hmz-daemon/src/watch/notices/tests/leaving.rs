//! What is noticed of a host that goes, by what it says last.

use std::pin::Pin;
use std::task::{Context, Poll};

use tokio::io::{AsyncWrite, AsyncWriteExt};
use tokio::sync::mpsc;

use super::*;
use crate::places::Places;
use crate::session::{Carried, Sessions};

/// The way to a runner that is gone, which says so once it is written to.
struct Gone(mpsc::UnboundedSender<()>);

impl AsyncWrite for Gone {
    fn poll_write(self: Pin<&mut Self>, _: &mut Context<'_>, _: &[u8]) -> Poll<io::Result<usize>> {
        let _ = self.0.send(());
        Poll::Ready(Err(io::ErrorKind::BrokenPipe.into()))
    }

    fn poll_flush(self: Pin<&mut Self>, _: &mut Context<'_>) -> Poll<io::Result<()>> {
        Poll::Ready(Ok(()))
    }

    fn poll_shutdown(self: Pin<&mut Self>, _: &mut Context<'_>) -> Poll<io::Result<()>> {
        Poll::Ready(Ok(()))
    }
}

/// REQ-DAEMON-039: the end of a run whose host went as it ended is noticed though the daemon asked
/// that host how it stands as it went, and could not, before it read what it had said last.
#[tokio::test(start_paused = true)]
async fn an_end_is_noticed_of_a_host_asked_as_it_goes() {
    let chat = json!({"epic_kind": "chat", "run": 1, "turn": "done", "turns": 1});
    for (slot, how, more) in [
        ("exec:a", "done", json!({})),
        ("exec:b", "failed", json!({})),
        ("chat:c", "done", chat),
        ("", "done", json!({})),
    ] {
        let root = tempfile::tempdir().unwrap();
        let app = DaemonApp::new(Places::under(root.path()));
        let notices = app.part::<Notices>();
        assert!(notices.look(super::super::stands(&app).await).is_empty());
        let (mut runner, from) = tokio::io::duplex(1 << 16);
        let (says, mut broke) = mpsc::unbounded_channel();
        let session = Sessions::admit(&app, (from, Gone(says)), Carried::local(), || true);
        let said = json!({
            "workspace": "/work", "slot": slot, "pid": 1, "started": "", "protocol": "4.16.0",
            "version": "9999.0",
        });
        app.hosts.hello(&session.unwrap(), &said).unwrap();
        let mut made = Vec::new();
        let looks = async {
            made.extend(notices.look(super::super::stands(&app).await));
        };
        let goes = async {
            broke.recv().await.unwrap();
            for _ in 0..10 {
                tokio::task::yield_now().await;
            }
            let mut ended = over(how, notices.began + 1.0, "");
            ended["run"] = json!(1);
            let last = with(stands(json!([]), ended), more);
            let last = with(last, json!({"pid": 1, "started": ""}));
            let went = json!({"jsonrpc": "2.0", "method": "went", "params": last});
            let _ = runner.write_all(format!("{went}\n").as_bytes()).await;
            drop(runner);
        };
        tokio::join!(looks, goes);
        while !app.hosts.listed().is_empty() {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        for _ in 0..2 {
            made.extend(notices.look(super::super::stands(&app).await));
        }
        let kinds: Vec<_> = made
            .iter()
            .map(|one| (&one["kind"], &one["slot"]))
            .collect();
        assert_eq!(kinds, [(&json!(how), &json!(slot))]);
    }
}
