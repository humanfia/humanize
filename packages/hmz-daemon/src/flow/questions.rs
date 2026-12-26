//! The workers a process started to ask what flows declare, where its own end does not end them.

use std::collections::HashSet;
use std::io;
use std::sync::Mutex;

use tokio::process::{Child, Command};

use crate::api::{DaemonApp, Part};
use crate::session::lock;

/// The process group of each, which holds a worker and what the code of its flow started. None
/// once all of them were ended, and none is started any more.
pub struct Questions(Mutex<Option<HashSet<i32>>>);

impl Default for Questions {
    fn default() -> Self {
        Self(Mutex::new(Some(HashSet::new())))
    }
}

impl Part for Questions {
    fn new(_app: &DaemonApp) -> Self {
        Self::default()
    }
}

impl Questions {
    /// Starts one in a process group of its own.
    pub fn starts(&self, command: &mut Command) -> io::Result<Child> {
        // Held as it starts, so that it is seen by whoever ends them all.
        let mut held = lock(&self.0);
        let groups = held
            .as_mut()
            .ok_or_else(|| io::Error::other("the daemon is stopping"))?;
        let child = command.process_group(0).spawn()?;
        groups.extend(child.id().and_then(|one| i32::try_from(one).ok()));
        Ok(child)
    }

    /// Ends what one that is gone left running in its group.
    pub fn ends(&self, group: i32) {
        if let Some(groups) = &mut *lock(&self.0)
            && groups.remove(&group)
        {
            kills(group);
        }
    }

    /// Ends all there are at once, and has no other start.
    pub fn over(&self) {
        lock(&self.0).take().into_iter().flatten().for_each(kills);
    }
}

fn kills(group: i32) {
    // SAFETY: a plain system call; the group is of a worker this process started.
    unsafe { libc::killpg(group, libc::SIGKILL) };
}

#[cfg(test)]
mod tests {
    use std::process::Stdio;

    use super::*;

    #[tokio::test]
    async fn none_starts_once_they_are_over() {
        let questions = Questions::default();
        let mut command = Command::new("sleep");
        command.arg("600").stdin(Stdio::null());
        let mut child = questions.starts(&mut command).unwrap();
        questions.over();
        assert!(!child.wait().await.unwrap().success());
        let why = questions.starts(&mut command).unwrap_err();
        assert_eq!(why.to_string(), "the daemon is stopping");
    }
}
