//! What a process on this machine started, and all of that killed with it.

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

/// Kills all that is found among the processes there are, until nothing more is: one may have
/// started another as it was looked for.
fn kills_found(mut found: impl FnMut(&[Process]) -> Vec<i32>) {
    for _ in 0..100 {
        let some = found(&processes());
        if some.is_empty() {
            return;
        }
        for one in some {
            // SAFETY: a plain system call on a process seen a moment ago.
            unsafe { libc::kill(one, libc::SIGKILL) };
        }
        std::thread::sleep(Duration::from_millis(5));
    }
}

/// Adds to those found every process that is `one_of` those known, each of which is known then,
/// and so on to the last. Never this process.
fn follows(
    all: &[Process],
    known: &mut HashSet<i32>,
    found: &mut Vec<i32>,
    one_of: impl Fn(&Process, &HashSet<i32>) -> bool,
) {
    let own = std::process::id() as i32;
    loop {
        let more = all
            .iter()
            .filter(|one| one.pid != own && !found.contains(&one.pid) && one_of(one, known));
        let more: Vec<i32> = more.map(|one| one.pid).collect();
        if more.is_empty() {
            return;
        }
        known.extend(&more);
        found.extend(more);
    }
}

/// Whether a process is there that has not ended.
#[cfg(test)]
pub fn is_running(pid: i32) -> bool {
    processes().iter().any(|one| one.pid == pid)
}

/// Kills a worker that this process started and has not waited for, whichever process group it is
/// in, and all it started that is in the group of either: it shares this process's, which is
/// killed where a runner that died is settled. `token` is what the environment of the worker
/// alone says.
pub fn kills(worker: i32, token: &str) {
    // SAFETY: plain system calls.
    let (own, group) = unsafe { (libc::getpid(), libc::getpgid(0)) };
    let mut groups = HashSet::from([group]);
    let mut its = HashSet::from([worker]);
    kills_found(|all| {
        let mut found = Vec::new();
        // It may have put itself in a group of its own, as `timeout` and `setsid` do.
        if let Some(one) = all
            .iter()
            .find(|one| one.pid == worker && one.parent == own)
        {
            groups.insert(one.group);
            found.push(one.pid);
        }
        follows(all, &mut its, &mut found, |one, its| {
            groups.contains(&one.group) && (its.contains(&one.parent) || says(one.pid, token))
        });
        found
    });
}

/// Kills a process that this one started and has not waited for, which leads a process group of
/// its own, with that group and all that descends from either, whatever group or session that
/// put itself in. What was left without a parent before, and is in another group, is not found.
///
/// All there is to find now is killed as this returns, and what that started meanwhile soon
/// after.
pub fn kills_all(leader: i32) {
    let mut its = HashSet::from([leader]);
    let mut found = move |all: &[Process]| {
        let mut found = Vec::new();
        follows(all, &mut its, &mut found, |one, its| {
            one.pid == leader || one.group == leader || its.contains(&one.parent)
        });
        found
    };
    let first = found(&processes());
    // SAFETY: plain system calls, the first on a group whose leader has not been waited for.
    unsafe {
        libc::killpg(leader, libc::SIGKILL);
        for one in first {
            libc::kill(one, libc::SIGKILL);
        }
    }
    std::thread::spawn(move || kills_found(found));
}

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use std::process::{Child, Command};

    use super::{Process, asked, listed};

    /// Every way there is to ask says the same of a process, and nothing of one that has ended.
    #[test]
    fn a_process_is_said_alike_however_it_is_asked_of() {
        let starts = |program: &str| -> Child {
            let mut one = Command::new(program);
            one.arg("60").env("SAID_OF_IT", "a word of its own");
            one.spawn().unwrap()
        };
        let mut one = starts("sleep");
        let pid = i32::try_from(one.id()).unwrap();
        let ways = [listed::processes, asked::processes];
        let of = |all: Vec<Process>| all.into_iter().find(|one| one.pid == pid);
        // SAFETY: plain system calls.
        let (parent, group) = unsafe { (libc::getpid(), libc::getpgid(0)) };
        for way in ways {
            assert_eq!(of(way()), Some(Process { pid, parent, group }));
        }
        let began = std::time::Instant::now();
        // It is this program still until it has become the other one.
        let said = b"SAID_OF_IT=a word of its own";
        for way in [listed::environ, asked::environ] {
            while !way(pid).windows(said.len()).any(|one| one == said) {
                assert!(began.elapsed().as_secs() < 30, "it says its own");
                std::thread::yield_now();
            }
        }
        one.kill().unwrap();
        // Until it is waited for, a process that has ended is there still.
        for way in ways {
            while of(way()).is_some() {
                assert!(began.elapsed().as_secs() < 30, "it has ended");
                std::thread::yield_now();
            }
        }
        one.wait().unwrap();
    }
}
