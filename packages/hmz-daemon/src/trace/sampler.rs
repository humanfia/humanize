//! Sampling the programs a run starts, while it goes.
//!
//! Nothing here is between an agent and what it runs: a program that lived for less than a sample
//! is missed, which is no reason for a run to stop.

use std::collections::{HashMap, HashSet};
use std::fs::OpenOptions;
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender, channel};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant, SystemTime};

use crate::wire::pyjson::{Style, dumps};
use serde_json::{Value, json};
use tokio::sync::oneshot;

use super::processes::{About, Machine, Running, Table};
use super::profile::{PROFILE, Program, Thread};
use crate::session::lock;

/// How often the programs are looked at: often enough to catch a `grep`.
const EVERY: Duration = Duration::from_millis(50);
/// How much longer than the last look the wait for the next one is at least, so that looking at
/// a machine of very many processes does not take one of its processors.
const APART: u32 = 4;
/// How long the last look of a run that ends is waited for.
const ENDING: Duration = Duration::from_secs(2);

/// The processes a run's programs are started from.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Roots {
    /// The runner. What it starts is the run's, and it is not.
    pub ours: Vec<i32>,
    /// The flow's worker and the drivers, which it started: Humanize's own as well. Where a
    /// package starts one through another program that waits for it, this names that program.
    pub started: Vec<i32>,
    /// The turns something else holds for the run, themselves the run's.
    pub turns: Vec<Running>,
}

/// The sampling of one run, which ends with it.
pub struct Sampler {
    ends: Sender<()>,
    ended: oneshot::Receiver<()>,
    seen: Arc<Mutex<Seen>>,
}

impl Sampler {
    /// Begins to sample into an epic's profile, on a thread of its own. What is there already is
    /// none of the run's: it is looked at before this returns. `roots` is asked before and after
    /// each listing, so that one of ours that came or went meanwhile is not taken for the run's.
    pub fn start(epic: &Path, roots: impl Fn() -> Roots + Send + 'static) -> Self {
        let mut look = Looking::new(&epic.join(PROFILE), Machine::default());
        look.passes_over(&roots);
        let seen = look.seen.clone();
        let (ends, waits) = channel();
        let (done, ended) = oneshot::channel();
        let samples = move || {
            sampling(&mut look, &roots, &waits);
            lock(&look.seen).ends();
            let _ = done.send(());
        };
        // One that cannot be started is a run without a profile.
        let _ = std::thread::Builder::new().spawn(samples);
        Self { ends, ended, seen }
    }

    /// Ends it, with what still runs written down as it was last seen: here, where the last look
    /// takes longer than it is waited for, and that look then writes nothing.
    pub async fn stop(self) {
        let _ = self.ends.send(());
        let _ = tokio::time::timeout(ENDING, self.ended).await;
        lock(&self.seen).ends();
    }
}

fn sampling(look: &mut Looking<Machine>, roots: &dyn Fn() -> Roots, ends: &Receiver<()>) {
    loop {
        let began = Instant::now();
        look.look(roots, now());
        // Dropped rather than ended, it ends too.
        if ends.recv_timeout(EVERY.max(began.elapsed() * APART)) != Err(RecvTimeoutError::Timeout) {
            return look.look(roots, now());
        }
    }
}

fn now() -> f64 {
    let since = SystemTime::now().duration_since(SystemTime::UNIX_EPOCH);
    since.unwrap_or_default().as_secs_f64()
}

type Key = (i32, u64);

fn key(of: &Running) -> Key {
    (of.pid, of.started)
}

/// The processes there were at one look, by what started them.
struct Listed {
    roots: Roots,
    /// Those of the turns that run still.
    turns: Vec<Running>,
    children: HashMap<i32, Vec<Running>>,
}

impl Listed {
    /// Takes the turns and what these roots started, but for Humanize's own and what is to be
    /// passed over, each with all it started.
    fn under(&mut self, roots: &[i32], passed: &HashSet<Key>) -> Vec<Running> {
        let mut waiting = std::mem::take(&mut self.turns);
        for root in roots {
            waiting.extend(self.children.remove(root).into_iter().flatten());
        }
        let (mut held, mut met) = (Vec::new(), HashSet::new());
        while let Some(one) = waiting.pop() {
            let own = [&self.roots.ours, &self.roots.started];
            if own.iter().any(|own| own.contains(&one.pid)) || passed.contains(&key(&one)) {
                continue;
            }
            waiting.extend(self.children.remove(&one.pid).into_iter().flatten());
            if met.insert(one.pid) {
                held.push(one);
            }
        }
        held
    }
}

/// The programs of a run seen so far, and the profile they are written down in.
struct Seen {
    at: PathBuf,
    /// In the order they were first seen, with whether each has been written down as gone.
    held: Vec<(Key, Program, bool)>,
    known: HashMap<Key, usize>,
    /// Whether the run has ended, after which nothing is written.
    over: bool,
}

struct Looking<T> {
    table: T,
    seen: Arc<Mutex<Seen>>,
    /// What was under the runner before the run: neither it nor what it starts is the run's.
    before: HashSet<Key>,
    /// What was under a worker or a driver before the run, and may be the worker or the driver:
    /// not the run's, though what it starts is.
    parts: HashSet<Key>,
}

impl<T: Table> Looking<T> {
    fn new(at: &Path, table: T) -> Self {
        let seen = Seen {
            at: at.to_owned(),
            held: Vec::new(),
            known: HashMap::new(),
            over: false,
        };
        Self {
            table,
            seen: Arc::new(Mutex::new(seen)),
            before: HashSet::new(),
            parts: HashSet::new(),
        }
    }

    fn passes_over(&mut self, roots: &dyn Fn() -> Roots) {
        let mut listed = self.listed(roots);
        let Roots { ours, started, .. } = listed.roots.clone();
        let none = HashSet::new();
        self.before
            .extend(listed.under(&ours, &none).iter().map(key));
        self.parts
            .extend(listed.under(&started, &none).iter().map(key));
    }

    fn listed(&mut self, roots: &dyn Fn() -> Roots) -> Listed {
        let (before, running) = (roots(), self.table.running());
        let mut roots = roots();
        roots.ours.extend(before.ours);
        roots.started.extend(before.started);
        roots.turns.extend(before.turns);
        let mut listed = Listed {
            roots,
            turns: Vec::new(),
            children: HashMap::new(),
        };
        for one in running {
            if listed.roots.turns.iter().any(|turn| key(turn) == key(&one)) {
                listed.turns.push(one);
            }
            listed.children.entry(one.ppid).or_default().push(one);
        }
        listed
    }

    /// Every program of the run: those under the roots, but for what was there before it.
    fn under(&mut self, roots: &dyn Fn() -> Roots) -> Vec<Running> {
        let mut listed = self.listed(roots);
        let Roots { ours, started, .. } = listed.roots.clone();
        let mut held = listed.under(&[ours, started].concat(), &self.before);
        held.retain(|one| !self.parts.contains(&key(one)));
        held.sort_by_key(|one| (one.started, one.pid));
        held
    }

    /// Looks once: writes down each program that is new, and each that has gone since.
    fn look(&mut self, roots: &dyn Fn() -> Roots, now: f64) {
        let mut running = HashSet::new();
        for one in self.under(roots) {
            let Some(about) = self.table.about(&one) else {
                continue;
            };
            running.insert(key(&one));
            lock(&self.seen).saw(&one, about, now);
        }
        lock(&self.seen).leaves(|one| !running.contains(one));
    }
}

impl Seen {
    /// Takes what one of them is at a look, and writes it down where it is new.
    fn saw(&mut self, one: &Running, about: About, now: f64) {
        if self.over {
            return;
        }
        let known = self.known.get(&key(one)).copied();
        // One that ended before it was ever looked at: nothing says any more what it was.
        if known.is_none() && about.ended {
            return;
        }
        let was = known.map_or(&[][..], |at| &self.held[at].1.threads);
        let threads = about.threads.iter().map(|(tid, cpu)| {
            let tid = i64::from(*tid);
            let was = was.iter().find(|one| one.tid == tid);
            Thread {
                tid,
                began: was.map_or(now, |one| one.began),
                ended: now,
                cpu: *cpu,
            }
        });
        let threads: Vec<Thread> = threads.collect();
        if let Some(at) = known {
            // One that outlives a turn is seen again in the next: how it ends is written again.
            self.held[at].2 = false;
            let held = &mut self.held[at].1;
            held.ended = now;
            if !threads.is_empty() {
                held.threads = threads;
            }
            // One first seen between its fork and its exec carried the line of what forked
            // it. A line that reads empty, as one that ended does, leaves the last.
            if !about.argv.is_empty() && about.argv != held.argv {
                held.name = about.name;
                held.argv = about.argv;
            }
            return;
        }
        let made = Program {
            pid: one.pid.into(),
            ppid: one.ppid.into(),
            name: about.name,
            argv: about.argv,
            began: about.began,
            seen: now,
            ended: now,
            threads,
        };
        self.wrote("ran", &made);
        self.known.insert(key(one), self.held.len());
        self.held.push((key(one), made, false));
    }

    /// Writes down all that still run as gone, and nothing from then on.
    fn ends(&mut self) {
        self.leaves(|_| true);
        self.over = true;
    }

    fn leaves(&mut self, gone: impl Fn(&Key) -> bool) {
        if self.over {
            return;
        }
        for at in 0..self.held.len() {
            let (one, _, left) = &self.held[at];
            if !left && gone(one) {
                self.wrote("left", &self.held[at].1);
                self.held[at].2 = true;
            }
        }
    }

    fn wrote(&self, event: &str, one: &Program) {
        let threads = one.threads.iter();
        let threads = threads.map(|one| json!([one.tid, one.began, one.ended, one.cpu]));
        let line = json!({
            "event": event, "pid": one.pid, "ppid": one.ppid, "name": one.name, "argv": one.argv,
            "began": one.began, "seen": one.seen, "ended": one.ended,
            "threads": threads.collect::<Vec<_>>(),
        });
        // A profile is not a thing to fail a run over.
        let _ = appended(&self.at, &[line]);
    }
}

fn appended(at: &Path, lines: &[Value]) -> io::Result<()> {
    let mut said = String::new();
    for one in lines {
        said.push_str(&dumps(one, Style::DEFAULT));
        said.push('\n');
    }
    let mut to = OpenOptions::new().append(true).create(true).open(at)?;
    to.write_all(said.as_bytes())
}

#[cfg(test)]
mod tests {
    use std::process::Command;
    use std::sync::atomic::{AtomicBool, Ordering};

    use super::super::profile::programs;
    use super::*;

    /// A table a test writes: each process with its parent, when it started and its line.
    #[derive(Default)]
    struct Written(Vec<(Running, About)>);

    impl Table for Written {
        fn running(&mut self) -> Vec<Running> {
            self.0.iter().map(|one| one.0).collect()
        }
        fn one(&mut self, pid: i32) -> Option<Running> {
            self.running().into_iter().find(|one| one.pid == pid)
        }
        fn about(&mut self, one: &Running) -> Option<About> {
            let found = self.0.iter().find(|held| held.0 == *one)?;
            Some(found.1.clone())
        }
    }

    fn process(pid: i32, ppid: i32, started: u64, line: &str) -> (Running, About) {
        let argv: Vec<String> = line.split_whitespace().map(str::to_owned).collect();
        let about = About {
            name: argv.first().cloned().unwrap_or_default(),
            argv,
            began: started as f64,
            threads: vec![(pid, 0.5)],
            cpu: 0.5,
            ended: line.is_empty(),
        };
        (Running { pid, ppid, started }, about)
    }

    fn ours(pids: &[i32]) -> Roots {
        Roots {
            ours: pids.to_vec(),
            ..Roots::default()
        }
    }

    fn names(look: &Looking<Written>) -> Vec<String> {
        let seen = lock(&look.seen);
        seen.held.iter().map(|one| one.1.name.clone()).collect()
    }

    #[test]
    fn only_what_the_run_started_is_its_own() {
        let epic = tempfile::tempdir().unwrap();
        let mut look = Looking::new(&epic.path().join(PROFILE), Written::default());
        look.table.0 = vec![
            process(1, 0, 1, "init"),
            process(10, 1, 2, "runner"),
            process(11, 10, 3, "driver"),
            process(12, 10, 4, "earlier"),
        ];
        let roots = Roots {
            ours: vec![10],
            started: vec![11],
            turns: vec![process(40, 1, 8, "turn").0],
        };
        let roots = || roots.clone();
        look.passes_over(&roots);
        look.look(&roots, 5.0);
        assert!(names(&look).is_empty());
        look.table.0.extend([
            process(20, 11, 6, "claude"),
            process(21, 20, 7, "make"),
            process(22, 12, 7, "not-ours"),
            process(23, 1, 7, "elsewhere"),
            process(40, 1, 8, "turn"),
            process(41, 40, 9, "grep"),
        ]);
        look.look(&roots, 10.0);
        assert_eq!(names(&look), ["claude", "make", "turn", "grep"]);
        // The pid of one that was there before, given out again.
        look.table.0.retain(|one| ![12, 22].contains(&one.0.pid));
        look.table.0.push(process(12, 10, 12, "again"));
        look.look(&roots, 13.0);
        assert_eq!(names(&look), ["claude", "make", "turn", "grep", "again"]);
    }

    /// A turn's number given to another once it ended is no turn's; and one that goes on past its
    /// turn, and is seen in the next, is written down as it ended at last.
    #[test]
    fn a_turn_is_its_process_and_not_its_number() {
        let epic = tempfile::tempdir().unwrap();
        let mut look = Looking::new(&epic.path().join(PROFILE), Written::default());
        look.passes_over(&|| ours(&[10]));
        let turn = process(40, 1, 8, "turn");
        let at = |turns: Vec<Running>| Roots {
            turns,
            ..ours(&[10])
        };
        look.table.0 = vec![turn.clone(), process(41, 40, 9, "make")];
        look.look(&|| at(vec![turn.0]), 10.0);
        look.look(&|| at(Vec::new()), 11.0);
        look.look(&|| at(vec![turn.0]), 20.0);
        look.look(&|| at(Vec::new()), 21.0);
        let held = programs(epic.path());
        let held: Vec<_> = held.iter().map(|one| (&*one.name, one.ended)).collect();
        assert_eq!(held, [("turn", 20.0), ("make", 20.0)]);
        look.table.0 = vec![
            process(40, 1, 30, "another"),
            process(42, 40, 31, "not-ours"),
        ];
        look.look(&|| at(vec![turn.0]), 32.0);
        assert_eq!(names(&look), ["turn", "make"]);
    }

    /// A package may start its driver through a program that waits for it: what the driver
    /// starts is the run's all the same, and neither of the two is.
    #[test]
    fn a_driver_behind_a_program_of_its_own_is_not_the_runs_and_what_it_starts_is() {
        let epic = tempfile::tempdir().unwrap();
        let mut look = Looking::new(&epic.path().join(PROFILE), Written::default());
        look.table.0 = vec![
            process(10, 1, 2, "runner"),
            process(11, 10, 3, "uv run driver.py"),
            process(12, 11, 4, "python driver.py"),
            process(13, 10, 4, "earlier"),
        ];
        let roots = || Roots {
            ours: vec![10],
            started: vec![11],
            turns: Vec::new(),
        };
        look.passes_over(&roots);
        look.table.0.extend([
            process(20, 12, 6, "claude"),
            process(21, 20, 7, "make"),
            process(22, 13, 7, "not-ours"),
        ]);
        look.look(&roots, 8.0);
        assert_eq!(names(&look), ["claude", "make"]);
    }

    /// What ended before it was first looked at has no line to be told by: it is not written.
    #[test]
    fn one_first_seen_after_it_ended_is_no_program() {
        let epic = tempfile::tempdir().unwrap();
        let mut look = Looking::new(&epic.path().join(PROFILE), Written::default());
        let roots = || ours(&[1]);
        look.table.0 = vec![process(5, 1, 100, ""), process(6, 5, 101, "cc")];
        // One that runs may have no line of its own.
        let mut bare = process(7, 1, 102, "");
        bare.1.ended = false;
        look.table.0.push(bare);
        look.look(&roots, 103.0);
        look.look(&roots, 104.0);
        lock(&look.seen).ends();
        let seen: Vec<_> = lock(&look.seen).held.iter().map(|one| one.1.pid).collect();
        assert_eq!(seen, [6, 7]);
    }

    /// One of ours that started after the roots were first asked for, or was waited for before
    /// they were asked for again, is still ours.
    #[test]
    fn one_of_ours_that_comes_or_goes_meanwhile_is_not_the_runs() {
        let epic = tempfile::tempdir().unwrap();
        let mut look = Looking::new(&epic.path().join(PROFILE), Written::default());
        look.table.0 = vec![
            process(10, 1, 2, "runner"),
            process(11, 10, 3, "went"),
            process(12, 10, 4, "came"),
            process(13, 12, 5, "claude"),
        ];
        let asked = std::cell::Cell::new(0);
        let roots = || {
            asked.set(asked.get() + 1);
            ours(if asked.get() == 1 {
                &[10, 11]
            } else {
                &[10, 12]
            })
        };
        look.look(&roots, 6.0);
        assert_eq!(names(&look), ["claude"]);
    }

    #[test]
    fn a_run_that_started_nothing_has_no_profile() {
        let epic = tempfile::tempdir().unwrap();
        let mut look = Looking::new(&epic.path().join(PROFILE), Written::default());
        look.table.0 = vec![process(1, 0, 1, "init"), process(2, 1, 1, "runner")];
        look.passes_over(&|| ours(&[2]));
        look.look(&|| ours(&[2]), 5.0);
        lock(&look.seen).ends();
        assert!(!epic.path().join(PROFILE).exists());
    }

    #[test]
    fn a_program_is_written_as_it_comes_and_as_it_goes() {
        let epic = tempfile::tempdir().unwrap();
        let mut look = Looking::new(&epic.path().join(PROFILE), Written::default());
        let roots = || ours(&[1]);
        look.table.0 = vec![process(5, 1, 100, "sh -c make")];
        look.look(&roots, 101.0);
        look.table.0 = vec![process(5, 1, 100, "make"), process(6, 5, 102, "cc")];
        look.table.0[0].1.threads = vec![(5, 0.75), (7, 0.25)];
        look.look(&roots, 103.0);
        // Ended and not waited for: nothing of its line, or its threads, is left to read.
        look.table.0 = vec![process(5, 1, 100, "")];
        look.table.0[0].1.threads.clear();
        look.look(&roots, 104.0);
        // The same pid of a program started since is another.
        look.table.0 = vec![process(5, 1, 105, "ld")];
        look.look(&roots, 106.0);
        lock(&look.seen).ends();
        lock(&look.seen).ends();

        let said = std::fs::read_to_string(epic.path().join(PROFILE)).unwrap();
        let lines: Vec<Value> = said
            .lines()
            .map(|one| serde_json::from_str(one).unwrap())
            .collect();
        let told: Vec<_> = lines
            .iter()
            .map(|one| {
                let text = |name: &str| one[name].as_str().unwrap();
                (text("event"), text("name"), one["ended"].as_f64().unwrap())
            })
            .collect();
        assert_eq!(
            told,
            [
                ("ran", "sh", 101.0),
                ("ran", "cc", 103.0),
                ("left", "cc", 103.0),
                ("ran", "ld", 106.0),
                ("left", "make", 104.0),
                ("left", "ld", 106.0),
            ]
        );
        let first = r#"{"event": "ran", "pid": 5, "ppid": 1, "name": "sh", "argv": ["sh", "-c", "make"], "began": 100.0, "seen": 101.0, "ended": 101.0, "threads": [[5, 101.0, 101.0, 0.5]]}"#;
        assert_eq!(said.lines().next(), Some(first));

        let read = programs(epic.path());
        let threads: Vec<_> = read[0]
            .threads
            .iter()
            .map(|one| (one.tid, one.began))
            .collect();
        assert_eq!(threads, [(5, 101.0), (7, 103.0)]);
        assert_eq!(read.len(), 3);
    }

    #[tokio::test]
    async fn what_a_run_starts_on_this_machine_is_sampled() {
        let epic = tempfile::tempdir().unwrap();
        let mut before = Command::new("sleep").arg("20.5").spawn().unwrap();
        let me = std::process::id() as i32;
        let sampler = Sampler::start(epic.path(), move || ours(&[me]));
        let mut child = Command::new("sleep").arg("20.25").spawn().unwrap();
        let named = |one: &Program, of: &str| one.argv == ["sleep", of];
        for _ in 0..100 {
            tokio::time::sleep(Duration::from_millis(50)).await;
            // Named by the line it goes with, where it was first seen before its exec.
            if !programs(epic.path()).is_empty() {
                break;
            }
        }
        tokio::time::sleep(Duration::from_millis(300)).await;
        sampler.stop().await;
        for one in [&mut before, &mut child] {
            one.kill().unwrap();
            one.wait().unwrap();
        }
        let held = programs(epic.path());
        let one = held.iter().find(|one| named(one, "20.25")).unwrap();
        assert_eq!((one.pid, one.ppid), (child.id().into(), me.into()));
        assert_eq!(one.name, "sleep");
        assert!(one.ended > one.began);
        assert!(!held.iter().any(|one| named(one, "20.5")));
    }

    /// The last look of a run may take longer than its end is held up for: what was running is
    /// said to have ended all the same, and the look writes nothing once it is through.
    #[tokio::test]
    async fn a_run_that_ends_before_its_last_look_does_has_said_all() {
        let epic = tempfile::tempdir().unwrap();
        let me = std::process::id() as i32;
        let held_up = Arc::new(AtomicBool::new(false));
        let roots = {
            let held_up = held_up.clone();
            move || {
                while held_up.load(Ordering::SeqCst) {
                    std::thread::sleep(Duration::from_millis(5));
                }
                ours(&[me])
            }
        };
        let sampler = Sampler::start(epic.path(), roots);
        let mut child = Command::new("sleep").arg("20.125").spawn().unwrap();
        let pid = i64::from(child.id());
        let has_child = || programs(epic.path()).iter().any(|one| one.pid == pid);
        for _ in 0..400 {
            if has_child() {
                break;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
        held_up.store(true, Ordering::SeqCst);
        // What a look that is under way still writes is written by then.
        sampler.stop().await;
        let read = || std::fs::read_to_string(epic.path().join(PROFILE)).unwrap();
        let said = read();
        // One that comes meanwhile is none that the run is to say anything of.
        let mut late = Command::new("sleep").arg("20.0625").spawn().unwrap();
        held_up.store(false, Ordering::SeqCst);
        // The thread lets go of what it asks for the roots by as it ends.
        for _ in 0..400 {
            if Arc::strong_count(&held_up) == 1 {
                break;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
        let over = Arc::strong_count(&held_up) == 1;
        for one in [&mut child, &mut late] {
            one.kill().unwrap();
            one.wait().unwrap();
        }
        assert!(over, "the look goes on");
        let of = |event: &str| said.matches(&format!(r#""event": "{event}""#)).count();
        assert!(of("ran") > 0);
        assert_eq!(of("ran"), of("left"), "{said}");
        assert_eq!(read(), said);
    }
}
