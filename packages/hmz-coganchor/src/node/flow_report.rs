//! What the fence of a flow's worker says it was put up with, as the node reads it.

use tokio::io::AsyncReadExt as _;
use tokio::net::unix::pipe::Receiver;
use tokio::process::Child;

/// What `child`, whose fence is reported on `report`, says there ([`crate::fence::seat::Started`],
/// in one write of lines): nothing where it ends without. Never waits for the report's end, which
/// a copy of the writing end that some other process holds would keep from coming.
pub(super) async fn said(mut report: Receiver, child: &mut Child) -> String {
    let (mut said, mut held) = ([0; 64], 0);
    while held < said.len() && !said[..held].contains(&b'\n') {
        let read = tokio::select! {
            biased;
            read = report.read(&mut said[held..]) => read.unwrap_or(0),
            _ = child.wait() => {
                // All it said is there by now, or is not to come.
                held += nix::unistd::read(&report, &mut said[held..]).unwrap_or(0);
                break;
            }
        };
        if read == 0 {
            break;
        }
        held += read;
    }
    String::from_utf8_lossy(&said[..held]).into_owned()
}

#[cfg(test)]
mod tests {
    use std::io::Write as _;
    use std::time::Duration;

    use super::*;

    /// What is read of a report on which `says` is written, where the worker runs `runs` and
    /// another process holds a copy of the writing end.
    async fn read_of(says: &[u8], runs: &str) -> String {
        let (read, write) = crate::fence::seat::pipe().unwrap();
        let copy = write.try_clone().unwrap();
        std::fs::File::from(write).write_all(says).unwrap();
        let mut child = tokio::process::Command::new("/bin/sh")
            .args(["-c", runs])
            .stdin(std::process::Stdio::null())
            .kill_on_drop(true)
            .spawn()
            .unwrap();
        let report = Receiver::from_owned_fd(read).unwrap();
        let read = tokio::time::timeout(Duration::from_secs(20), said(report, &mut child))
            .await
            .expect("the report is read though a copy of its writing end is held");
        drop(copy);
        read
    }

    #[tokio::test]
    async fn a_report_is_read_while_the_worker_runs_and_a_copy_of_its_end_is_held() {
        let said = read_of(b"landlock\nunhidden\n", "exec sleep 60").await;
        assert_eq!(said, "landlock\nunhidden\n");
    }

    #[tokio::test]
    async fn a_worker_that_ends_without_a_report_is_not_waited_for_on_a_copy_of_its_end() {
        assert_eq!(read_of(b"", "exit 125").await, "");
        // What it did say as it ended is read all the same.
        assert_eq!(read_of(b"bubblewrap\n", "exit 0").await, "bubblewrap\n");
    }
}
