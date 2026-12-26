//! What a worker or a `git` on this machine started, told from all else in the process group it
//! shares with this process: settling a runner that died kills the group, and that with it.

use std::collections::HashSet;
use std::time::Duration;

/// A process: its number, its parent's and its group's.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Process {
    pid: i32,
    parent: i32,
    group: i32,
}

/// The processes of this machine, as Linux says them.
#[cfg(target_os = "linux")]
mod listed {
    use super::Process;

    /// Every process that has not ended.
    pub fn processes() -> Vec<Process> {
        let all = std::fs::read_dir("/proc").into_iter().flatten().flatten();
        let numbered = all.filter_map(|one| one.file_name().to_str()?.parse::<i32>().ok());
        let read = numbered.filter_map(|pid| {
            let stat = std::fs::read(format!("/proc/{pid}/stat")).ok()?;
            let stat = String::from_utf8_lossy(&stat);
            // The name before these may hold anything, a bracket among it.
            let mut rest = stat.rsplit_once(") ")?.1.split(' ');
            if matches!(rest.next()?, "Z" | "X") {
                return None;
            }
            Some(Process {
                pid,
                parent: rest.next()?.parse().ok()?,
                group: rest.next()?.parse().ok()?,
            })
        });
        read.collect()
    }

    /// What a process was started with in its environment.
    pub fn environ(pid: i32) -> Vec<u8> {
        std::fs::read(format!("/proc/{pid}/environ")).unwrap_or_default()
    }
}

/// The same where there is no `/proc`: no program is run to ask.
#[cfg(any(not(target_os = "linux"), test))]
mod asked {
    use std::os::unix::ffi::OsStrExt;

    use sysinfo::{Pid, ProcessRefreshKind, ProcessStatus, ProcessesToUpdate, System, UpdateKind};

    use super::Process;

    pub fn processes() -> Vec<Process> {
        let mut system = System::new();
        let nothing_more = ProcessRefreshKind::nothing();
        system.refresh_processes_specifics(ProcessesToUpdate::All, true, nothing_more);
        let read = system.processes().iter().filter_map(|(pid, one)| {
            if matches!(one.status(), ProcessStatus::Zombie | ProcessStatus::Dead) {
                return None;
            }
            let pid = i32::try_from(pid.as_u32()).ok()?;
            // SAFETY: a plain system call, which fails for a process that has gone.
            let group = unsafe { libc::getpgid(pid) };
            let parent = one.parent().map_or(0, Pid::as_u32);
            (group > 0).then_some(Process {
                pid,
                parent: i32::try_from(parent).ok()?,
                group,
            })
        });
        read.collect()
    }

    pub fn environ(pid: i32) -> Vec<u8> {
        let Ok(pid) = u32::try_from(pid).map(Pid::from_u32) else {
            return Vec::new();
        };
        let mut system = System::new();
        let its = ProcessRefreshKind::nothing().with_environ(UpdateKind::Always);
        system.refresh_processes_specifics(ProcessesToUpdate::Some(&[pid]), true, its);
        let all = system.process(pid).map(|one| one.environ());
        let all: Vec<&[u8]> = all
            .iter()
            .flat_map(|one| one.iter())
            .map(|one| one.as_bytes())
            .collect();
        all.join(&0)
    }
}

#[cfg(not(target_os = "linux"))]
use asked::{environ, processes};
#[cfg(target_os = "linux")]
use listed::{environ, processes};

/// Whether a process was started with a text in its environment, as all a worker starts is, unless
/// it was given another: what lost its parent is still told by it. A system that says nothing of
/// the environment of one leaves it to outlive the worker.
fn says(pid: i32, text: &str) -> bool {
    let environ = environ(pid);
    let mut all = environ.windows(text.len());
    all.any(|one| one == text.as_bytes())
}

/// Whether a process is there that has not ended.
#[cfg(test)]
pub fn is_running(pid: i32) -> bool {
    processes().iter().any(|one| one.pid == pid)
}

/// Kills a program that this process started and has not waited for, whichever process group it is
/// in, and all it started that is in the group of either. `token` is what the environment of a
/// worker alone says; without one, what lost its parent is let be.
pub fn kills(worker: i32, token: Option<&str>) {
    // SAFETY: plain system calls.
    let (own, group) = unsafe { (libc::getpid(), libc::getpgid(0)) };
    let mut groups = HashSet::from([group]);
    let mut its = HashSet::from([worker]);
    // Again until none is left: one may have started another as it was looked for.
    for _ in 0..100 {
        let all = processes();
        let mut found = Vec::new();
        // It may have put itself in a group of its own, as `timeout` and `setsid` do.
        if let Some(one) = all
            .iter()
            .find(|one| one.pid == worker && one.parent == own)
        {
            groups.insert(one.group);
            found.push(one.pid);
        }
        loop {
            let more = all.iter().filter(|one| {
                groups.contains(&one.group)
                    && one.pid != own
                    && !found.contains(&one.pid)
                    && (its.contains(&one.parent)
                        || token.is_some_and(|token| says(one.pid, token)))
            });
            let more: Vec<i32> = more.map(|one| one.pid).collect();
            if more.is_empty() {
                break;
            }
            its.extend(&more);
            found.extend(more);
        }
        if found.is_empty() {
            return;
        }
        for one in found {
            // SAFETY: a plain system call on a process seen a moment ago.
            unsafe { libc::kill(one, libc::SIGKILL) };
        }
        std::thread::sleep(Duration::from_millis(5));
    }
}

#[cfg(test)]
mod tests {
    use std::process::{Child, Command, Stdio};

    #[cfg(target_os = "linux")]
    use super::listed;
    use super::{Process, asked};

    type Way = (fn() -> Vec<Process>, fn(i32) -> Vec<u8>);

    const WAYS: &[Way] = &[
        #[cfg(target_os = "linux")]
        (listed::processes, listed::environ),
        (asked::processes, asked::environ),
    ];

    #[test]
    #[ignore = "what the next one starts, as a Mac tells the environment of no program of its own"]
    fn waits_to_be_ended() {
        let _ = std::io::stdin().read_line(&mut String::new());
    }

    /// Every way there is to ask says the same of a process, and nothing of one that has ended.
    #[test]
    fn a_process_is_said_alike_however_it_is_asked_of() {
        let starts = || -> Child {
            let mut one = Command::new(std::env::current_exe().unwrap());
            one.args([
                "--ignored",
                "--exact",
                "flow::descent::tests::waits_to_be_ended",
            ]);
            one.env("SAID_OF_IT", "a word of its own");
            one.stdin(Stdio::piped()).stdout(Stdio::null());
            one.spawn().unwrap()
        };
        let mut one = starts();
        let pid = i32::try_from(one.id()).unwrap();
        let of = |all: Vec<Process>| all.into_iter().find(|one| one.pid == pid);
        // SAFETY: plain system calls.
        let (parent, group) = unsafe { (libc::getpid(), libc::getpgid(0)) };
        for (way, _) in WAYS {
            assert_eq!(of(way()), Some(Process { pid, parent, group }));
        }
        let began = std::time::Instant::now();
        // It is this program still until it has become the other one.
        let said = b"SAID_OF_IT=a word of its own";
        for (_, way) in WAYS {
            while !way(pid).windows(said.len()).any(|one| one == said) {
                assert!(began.elapsed().as_secs() < 30, "it says its own");
                std::thread::yield_now();
            }
        }
        one.kill().unwrap();
        // Until it is waited for, a process that has ended is there still.
        for (way, _) in WAYS {
            while of(way()).is_some() {
                assert!(began.elapsed().as_secs() < 30, "it has ended");
                std::thread::yield_now();
            }
        }
        one.wait().unwrap();
    }
}
