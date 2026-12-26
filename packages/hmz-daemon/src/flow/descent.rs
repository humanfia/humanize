//! What a worker on this machine started, told from all else in the process group it shares with
//! this process: settling a runner that died kills the group, and the worker with it.

use std::collections::HashSet;
use std::time::Duration;

/// A process: its number, its parent's and its group's.
struct Process {
    pid: i32,
    parent: i32,
    group: i32,
}

/// Every process that has not ended.
#[cfg(target_os = "linux")]
fn processes() -> Vec<Process> {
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

#[cfg(not(target_os = "linux"))]
fn processes() -> Vec<Process> {
    let listed = std::process::Command::new("ps")
        .args(["-A", "-o", "pid=,ppid=,pgid=,stat="])
        .output();
    let listed = listed.map(|one| one.stdout).unwrap_or_default();
    let listed = String::from_utf8_lossy(&listed).into_owned();
    let read = listed.lines().filter_map(|line| {
        let mut said = line.split_whitespace();
        let mut number = || said.next()?.parse().ok();
        let one = Process {
            pid: number()?,
            parent: number()?,
            group: number()?,
        };
        (!said.next()?.starts_with('Z')).then_some(one)
    });
    read.collect()
}

/// Whether a process was started with a text in its environment, as all a worker starts is, unless
/// it was given another: what lost its parent is still told by it. Where there is no `/proc` it is
/// not, and outlives the worker.
fn says(pid: i32, text: &str) -> bool {
    let environ = std::fs::read(format!("/proc/{pid}/environ")).unwrap_or_default();
    let mut all = environ.windows(text.len());
    all.any(|one| one == text.as_bytes())
}

/// Kills a worker that this process started and has not waited for, whichever process group it is
/// in, and all it started that is in the group of either. `token` is what the environment of the
/// worker alone says.
pub fn kills(worker: i32, token: &str) {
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
                    && (its.contains(&one.parent) || says(one.pid, token))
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
