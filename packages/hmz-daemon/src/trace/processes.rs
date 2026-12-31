//! The processes of this machine, as a run's profile looks at them.

/// One process there is.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Running {
    pub pid: i32,
    pub ppid: i32,
    /// When it started, by a count of the system's own: a pid is given out again, and the two
    /// together never are.
    pub started: u64,
}

/// What one of them is.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct About {
    pub name: String,
    /// Empty where it cannot be read, as of one that has ended and is not waited for yet.
    pub argv: Vec<String>,
    /// When it started, in epoch seconds.
    pub began: f64,
    /// The seconds of processor time each thread has used, by its id. Empty where the platform
    /// does not say.
    pub threads: Vec<(i32, f64)>,
    /// The seconds of processor time all of it has used, threads that have ended too.
    pub cpu: f64,
    /// Whether it has ended, and is not waited for yet.
    pub ended: bool,
}

/// What says which processes there are.
pub trait Table: Send {
    fn running(&mut self) -> Vec<Running>;
    /// The one a pid is of now.
    fn one(&mut self, pid: i32) -> Option<Running>;
    /// What one is, or None where it has gone.
    fn about(&mut self, one: &Running) -> Option<About>;
}

/// The table of this machine.
#[cfg(target_os = "linux")]
pub use linux::{Proc as Machine, environ};
#[cfg(not(target_os = "linux"))]
pub use portable::{System as Machine, environ};

/// What a process was started with a variable of its environment as; None where it had none, or the
/// system does not say.
pub fn variable(pid: i32, name: &str) -> Option<String> {
    environ(pid).iter().find_map(|one| {
        let one = one.strip_prefix(name.as_bytes())?.strip_prefix(b"=")?;
        Some(String::from_utf8_lossy(one).into_owned())
    })
}

/// Read out of `/proc`.
#[cfg(target_os = "linux")]
mod linux {
    use std::fs;
    use std::path::Path;

    use nix::unistd::{SysconfVar, sysconf};

    use super::{About, Running, Table};

    /// The longest name the kernel keeps of a process.
    const NAMED: usize = 15;

    pub struct Proc {
        /// How many of what the kernel counts a second in there are to one.
        ticks: f64,
        /// When the machine booted, in epoch seconds.
        booted: f64,
    }

    impl Default for Proc {
        fn default() -> Self {
            let said = fs::read_to_string("/proc/stat").unwrap_or_default();
            let booted = said.lines().find_map(|one| one.strip_prefix("btime "));
            let ticks = sysconf(SysconfVar::CLK_TCK).ok().flatten().unwrap_or(100);
            Self {
                ticks: ticks as f64,
                booted: booted
                    .and_then(|one| one.trim().parse().ok())
                    .unwrap_or(0.0),
            }
        }
    }

    /// What a `stat` says of a process or a thread.
    struct Stat {
        name: String,
        state: String,
        ppid: i32,
        /// What follows the `ppid`.
        numbers: Vec<u64>,
    }

    /// Reads one. The name may hold anything, parentheses too.
    fn stat(at: &Path) -> Option<Stat> {
        let said = fs::read(at.join("stat")).ok()?;
        let said = String::from_utf8_lossy(&said).into_owned();
        let (_, rest) = said.split_once('(')?;
        let (name, rest) = rest.rsplit_once(") ")?;
        let mut rest = rest.split_ascii_whitespace();
        let state = rest.next()?.to_owned();
        let ppid = rest.next()?.parse().ok()?;
        let numbers = rest.map(|one| one.parse().unwrap_or(0));
        Some(Stat {
            name: name.to_owned(),
            state,
            ppid,
            numbers: numbers.collect(),
        })
    }

    /// Where in what follows a `ppid` some of the numbers of a `stat` are.
    const UTIME: usize = 9;
    const STIME: usize = 10;
    const STARTED: usize = 17;

    fn argv(at: &Path) -> Vec<String> {
        let said = fs::read(at.join("cmdline")).unwrap_or_default();
        let said = String::from_utf8_lossy(&said).into_owned();
        let whole = said.strip_suffix('\0').unwrap_or(&said);
        if whole.is_empty() {
            return Vec::new();
        }
        // One that wrote over its arguments, as some do to say what they are at, may leave them
        // as one line.
        let by = if whole.contains('\0') { '\0' } else { ' ' };
        whole.split(by).map(str::to_owned).collect()
    }

    /// What a process was started with in its environment, each `<name>=<value>`.
    pub fn environ(pid: i32) -> Vec<Vec<u8>> {
        let said = fs::read(format!("/proc/{pid}/environ")).unwrap_or_default();
        said.split(|one| *one == 0).map(<[u8]>::to_vec).collect()
    }

    impl Table for Proc {
        fn running(&mut self) -> Vec<Running> {
            let held = fs::read_dir("/proc").into_iter().flatten().flatten();
            let held = held.filter_map(|one| {
                let pid = one.file_name().to_str()?.parse().ok()?;
                self.one(pid)
            });
            held.collect()
        }

        fn one(&mut self, pid: i32) -> Option<Running> {
            let said = stat(&Path::new("/proc").join(pid.to_string()))?;
            Some(Running {
                pid,
                ppid: said.ppid,
                started: *said.numbers.get(STARTED)?,
            })
        }

        fn about(&mut self, one: &Running) -> Option<About> {
            let at = Path::new("/proc").join(one.pid.to_string());
            let Stat {
                mut name,
                state,
                numbers,
                ..
            } = stat(&at)?;
            if numbers.get(STARTED) != Some(&one.started) {
                return None;
            }
            let argv = argv(&at);
            if name.len() >= NAMED {
                let whole = argv.first().and_then(|one| one.rsplit('/').next());
                let whole = whole.filter(|one| one.starts_with(&name));
                name = whole.map_or(name.clone(), str::to_owned);
            }
            let tasks = fs::read_dir(at.join("task"))
                .into_iter()
                .flatten()
                .flatten();
            let tasks = tasks.filter_map(|one| {
                let tid = one.file_name().to_str()?.parse().ok()?;
                let numbers = stat(&one.path())?.numbers;
                let used = numbers.get(UTIME)? + numbers.get(STIME)?;
                Some((tid, used as f64 / self.ticks))
            });
            let mut threads: Vec<(i32, f64)> = tasks.collect();
            threads.sort_by_key(|one| one.0);
            Some(About {
                name,
                argv,
                began: self.booted + one.started as f64 / self.ticks,
                threads,
                cpu: (numbers.get(UTIME)? + numbers.get(STIME)?) as f64 / self.ticks,
                ended: ["Z", "X"].contains(&state.as_str()),
            })
        }
    }
}

/// As any system says it, to the second but where macOS is asked for more. It says nothing of
/// threads: macOS lets another program's be read only through a port that a hardened system can
/// leave waiting for good.
#[cfg(any(test, not(target_os = "linux")))]
mod portable {
    use std::os::unix::ffi::OsStrExt;

    use sysinfo::{Pid, ProcessRefreshKind, ProcessStatus, ProcessesToUpdate, UpdateKind};

    use super::{About, Running, Table};

    /// None where the system says nothing of them.
    pub struct System(Option<sysinfo::System>);

    impl Default for System {
        fn default() -> Self {
            Self(sysinfo::System::new().ok())
        }
    }

    /// What one is that is there no more but to who waits for it, which macOS tells apart.
    #[cfg(target_vendor = "apple")]
    fn ended(one: &Running) -> Option<About> {
        let name = crate::lifecycle::unreaped(one.pid)?;
        let began = crate::lifecycle::began(one.pid)?;
        (began as u64 == one.started).then(|| About {
            name,
            began,
            ended: true,
            ..About::default()
        })
    }

    /// When one started. By the second alone, one just started would seem to have been there
    /// before what started it.
    #[cfg(target_vendor = "apple")]
    fn began(one: &Running) -> f64 {
        let began = crate::lifecycle::began(one.pid);
        let began = began.filter(|began| *began as u64 == one.started);
        began.unwrap_or(one.started as f64)
    }

    #[cfg(not(target_vendor = "apple"))]
    fn began(one: &Running) -> f64 {
        one.started as f64
    }

    #[cfg(not(target_vendor = "apple"))]
    fn ended(_: &Running) -> Option<About> {
        None
    }

    fn told(one: &sysinfo::Process) -> Option<Running> {
        Some(Running {
            pid: i32::try_from(one.pid().as_u32()).ok()?,
            ppid: one.parent().map_or(0, |one| one.as_u32() as i32),
            started: one.start_time(),
        })
    }

    /// What a process was started with in its environment, each `<name>=<value>`. A Mac says that
    /// of no program of its own.
    pub fn environ(pid: i32) -> Vec<Vec<u8>> {
        let (Ok(pid), Ok(mut now)) = (u32::try_from(pid), sysinfo::System::new()) else {
            return Vec::new();
        };
        let pid = Pid::from_u32(pid);
        let how = ProcessRefreshKind::nothing()
            .without_tasks()
            .with_environ(UpdateKind::Always);
        now.refresh_processes_specifics(ProcessesToUpdate::Some(&[pid]), true, how);
        let held = now.process(pid).map(sysinfo::Process::environ);
        let all = held.unwrap_or_default().iter();
        all.map(|one| one.as_bytes().to_vec()).collect()
    }

    impl Table for System {
        fn running(&mut self) -> Vec<Running> {
            let how = ProcessRefreshKind::nothing().without_tasks();
            let Some(now) = &mut self.0 else {
                return Vec::new();
            };
            now.refresh_processes_specifics(ProcessesToUpdate::All, true, how);
            let held = now.processes().values().filter_map(told);
            held.collect()
        }

        fn one(&mut self, pid: i32) -> Option<Running> {
            let pid = Pid::from_u32(u32::try_from(pid).ok()?);
            let how = ProcessRefreshKind::nothing().without_tasks();
            let now = self.0.as_mut()?;
            now.refresh_processes_specifics(ProcessesToUpdate::Some(&[pid]), true, how);
            now.process(pid).and_then(told)
        }

        fn about(&mut self, one: &Running) -> Option<About> {
            let pid = Pid::from_u32(one.pid as u32);
            let how = ProcessRefreshKind::nothing()
                .without_tasks()
                .with_cpu()
                .with_cmd(UpdateKind::Always);
            // Anew: of one it has seen before it says the name of what that was then, though it
            // has become another program since.
            let mut now = sysinfo::System::new().ok()?;
            now.refresh_processes_specifics(ProcessesToUpdate::Some(&[pid]), true, how);
            let Some(held) = now.process(pid) else {
                return ended(one);
            };
            if held.start_time() != one.started {
                return None;
            }
            let text = |one: &std::ffi::OsStr| one.to_string_lossy().into_owned();
            Some(About {
                name: text(held.name()),
                argv: held.cmd().iter().map(|one| text(one)).collect(),
                began: began(one),
                threads: Vec::new(),
                cpu: held.accumulated_cpu_time() as f64 / 1000.0,
                ended: matches!(held.status(), ProcessStatus::Zombie | ProcessStatus::Dead),
            })
        }
    }
}

#[cfg(test)]
mod tests {
    use std::process::{Child, Command, Stdio};
    use std::time::{Duration, Instant, SystemTime};

    use super::*;

    struct Ended(Child);

    impl Drop for Ended {
        fn drop(&mut self) {
            let _ = self.0.kill();
            let _ = self.0.wait();
        }
    }

    fn sleeping() -> Ended {
        Ended(Command::new("sleep").arg("30").spawn().unwrap())
    }

    fn found(table: &mut dyn Table, of: &Ended) -> (Running, About) {
        let me = std::process::id() as i32;
        let running = table.running();
        let mut all = running.iter();
        let one = *all.find(|one| one.pid == of.0.id() as i32).unwrap();
        assert_eq!(one.ppid, me);
        // Between its fork and its exec it is still a copy of this program, and amid its exec it
        // has its name before its arguments.
        for _ in 0..200 {
            let about = table.about(&one).unwrap();
            if about.name == "sleep" && !about.argv.is_empty() {
                return (one, about);
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        panic!("it never was `sleep`");
    }

    fn holds(table: &mut dyn Table, threads: usize) {
        let mut child = sleeping();
        let (one, about) = found(table, &child);
        assert_eq!(about.argv, ["sleep", "30"]);
        assert_eq!(about.threads.len(), threads);
        let now = SystemTime::now().duration_since(SystemTime::UNIX_EPOCH);
        assert!((now.unwrap().as_secs_f64() - about.began).abs() < 5.0);
        let other = Running {
            started: one.started + 1,
            ..one
        };
        assert_eq!(table.about(&other), None);
        assert!(!about.ended);
        child.0.kill().unwrap();
        // Until it is waited for it is there, and says that it ended.
        let ended = (0..200).any(|_| {
            std::thread::sleep(std::time::Duration::from_millis(10));
            table.about(&one).unwrap().ended
        });
        assert!(ended, "it ended");
        child.0.wait().unwrap();
        assert_eq!(table.about(&one), None);
        assert!(!table.running().contains(&one));
    }

    #[test]
    #[ignore = "what the next one starts, as a Mac tells the environment of no program of its own"]
    fn waits_to_be_ended() {
        let _ = std::io::stdin().read_line(&mut String::new());
    }

    /// What a process was started with is read alike however it is asked of, and nothing of one
    /// that has ended.
    #[test]
    fn a_process_says_what_it_was_started_with() {
        let mut one = Command::new(std::env::current_exe().unwrap());
        let waits = "trace::processes::tests::waits_to_be_ended";
        one.args(["--ignored", "--exact", waits]);
        one.env("SAID_OF_IT", "a word=of its own");
        one.stdin(Stdio::piped()).stdout(Stdio::null());
        let mut child = Ended(one.spawn().unwrap());
        let pid = child.0.id() as i32;
        let until = Instant::now() + Duration::from_secs(30);
        // It is this program still until it has become the other one.
        while variable(pid, "SAID_OF_IT").as_deref() != Some("a word=of its own") {
            assert!(Instant::now() < until, "it never says its own");
            std::thread::sleep(Duration::from_millis(5));
        }
        assert!(portable::environ(pid).contains(&b"SAID_OF_IT=a word=of its own".to_vec()));
        for name in ["SAID_OF", "OF_IT", "said_of_it"] {
            assert_eq!(variable(pid, name), None, "{name}");
        }
        child.0.kill().unwrap();
        child.0.wait().unwrap();
        assert_eq!(variable(pid, "SAID_OF_IT"), None);
    }

    /// A process is told by the program it is, and not by the one it was as it was first seen.
    #[test]
    fn a_process_that_becomes_another_program_is_that_one() {
        let tables: [&mut dyn Table; 2] =
            [&mut Machine::default(), &mut portable::System::default()];
        for table in tables {
            let mut shell = Command::new("sh");
            shell.args(["-c", "read -r line; exec sleep 30"]);
            let mut child = Ended(shell.stdin(Stdio::piped()).spawn().unwrap());
            let of = |all: Vec<Running>| {
                let mut all = all.into_iter();
                all.find(|one| one.pid == child.0.id() as i32).unwrap()
            };
            let one = of(table.running());
            table.about(&one).unwrap();
            drop(child.0.stdin.take());
            let until = Instant::now() + Duration::from_secs(10);
            while table.about(&one).unwrap().name != "sleep" {
                assert!(Instant::now() < until, "it never was `sleep`");
                std::thread::sleep(Duration::from_millis(10));
                table.running();
            }
        }
    }

    /// A program is laid in a profile after what started it.
    #[cfg(target_vendor = "apple")]
    #[test]
    fn a_process_began_no_earlier_than_it_was_started() {
        let now = || SystemTime::now().duration_since(SystemTime::UNIX_EPOCH);
        // Late in a second, where one taken for its start is the furthest from it.
        while now().unwrap().subsec_millis() < 500 {
            std::thread::sleep(Duration::from_millis(10));
        }
        let before = now().unwrap().as_secs_f64();
        let mut child = sleeping();
        let mut table = Machine::default();
        let (one, about) = found(&mut table, &child);
        assert!(about.began >= before, "{} and {before}", about.began);
        child.0.kill().unwrap();
        // Nothing is said of it for the instant in which it is ending.
        let until = Instant::now() + Duration::from_secs(10);
        while !table.about(&one).is_some_and(|about| about.ended) {
            assert!(Instant::now() < until, "it is never said to have ended");
            std::thread::sleep(Duration::from_millis(10));
        }
        assert_eq!(table.about(&one).unwrap().began, about.began);
    }

    #[test]
    fn this_machines_processes_are_read() {
        holds(
            &mut Machine::default(),
            usize::from(cfg!(target_os = "linux")),
        );
    }

    #[test]
    fn any_systems_processes_are_read() {
        holds(&mut portable::System::default(), 0);
    }
}
