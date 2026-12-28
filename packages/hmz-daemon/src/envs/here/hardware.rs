//! What this machine has, read once per process.

use std::process::{Command, Stdio};
use std::sync::{LazyLock, OnceLock, mpsc};
use std::time::Duration;

use crate::seam::env::Hardware;

/// What asks for the GPUs, a line apiece: index, uuid, and memory in MiB.
const GPU_QUERY: [&str; 3] = [
    "nvidia-smi",
    "--query-gpu=index,uuid,memory.total",
    "--format=csv,noheader,nounits",
];

/// How long it is given.
const WITHIN: Duration = Duration::from_secs(30);

/// CPUs this process may run on, and bytes of memory.
pub fn cpus_and_memory() -> (u32, u64) {
    static READ: LazyLock<(u32, u64)> = LazyLock::new(|| {
        let memory = sysinfo::System::new().map_or(0, |mut system| {
            system.refresh_memory();
            system.total_memory()
        });
        (cpus().max(1), memory)
    });
    *READ
}

fn cpus() -> u32 {
    #[cfg(target_os = "linux")]
    {
        // SAFETY: an empty set is a valid one, which the call fills in.
        let counted = unsafe {
            let mut set: libc::cpu_set_t = std::mem::zeroed();
            let size = size_of::<libc::cpu_set_t>();
            (libc::sched_getaffinity(0, size, &raw mut set) == 0).then(|| libc::CPU_COUNT(&set))
        };
        if let Some(counted) = counted {
            return counted.try_into().unwrap_or(1);
        }
    }
    let there = std::thread::available_parallelism();
    there.map_or(1, |one| one.get().try_into().unwrap_or(1))
}

/// Whether the GPUs were asked about already, so that asking again waits for nothing.
pub fn is_probed() -> bool {
    GPUS.get().is_some()
}

static GPUS: OnceLock<(u32, u64)> = OnceLock::new();

/// The GPUs a command started here sees, and the bytes of the smallest. Blocks for as long as
/// `nvidia-smi` takes, the first time.
pub fn gpus() -> (u32, u64) {
    *GPUS.get_or_init(|| {
        let visible = std::env::var("CUDA_VISIBLE_DEVICES").ok();
        let said = asked().unwrap_or_default();
        gpus_of(said.lines(), visible.as_deref())
    })
}

/// What `nvidia-smi` says, or None where there is none that answers.
fn asked() -> Option<String> {
    let mut command = Command::new(GPU_QUERY[0]);
    command
        .args(&GPU_QUERY[1..])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    let mut child = command.spawn().ok()?;
    let mut out = child.stdout.take()?;
    let (tells, told) = mpsc::channel();
    std::thread::spawn(move || {
        let mut said = String::new();
        let read = std::io::Read::read_to_string(&mut out, &mut said);
        let _ = tells.send(read.ok().map(|_| said));
    });
    let said = told.recv_timeout(WITHIN).ok().flatten();
    if said.is_none() {
        let _ = child.kill();
    }
    let ended = child.wait().ok()?;
    said.filter(|_| ended.success())
}

/// The GPUs a process sees, of the lines printed, and the bytes of the smallest.
///
/// `visible` is `CUDA_VISIBLE_DEVICES` where it is set, which narrows them as CUDA does: indices
/// and uuid prefixes, read up to the first that is neither or names none.
pub fn gpus_of<'a>(said: impl Iterator<Item = &'a str>, visible: Option<&str>) -> (u32, u64) {
    let digits = |text: &str| !text.is_empty() && text.bytes().all(|one| one.is_ascii_digit());
    let mut there: Vec<(u64, &str, u64)> = Vec::new();
    for line in said {
        let fields: Vec<&str> = line.split(',').map(str::trim).collect();
        let [index, uuid, mib, ..] = fields[..] else {
            continue;
        };
        if let Some(index) = digits(index).then(|| index.parse().ok()).flatten() {
            let mib = digits(mib).then(|| mib.parse::<u64>().ok()).flatten();
            there.push((index, uuid, mib.unwrap_or(0).saturating_mul(1 << 20)));
        }
    }
    if let Some(visible) = visible {
        let mut chosen = Vec::new();
        for token in visible.split(',').map(str::trim) {
            let found = there.iter().find(|one| {
                if digits(token) {
                    token.parse() == Ok(one.0)
                } else {
                    token.starts_with("GPU-") && one.1.starts_with(token)
                }
            });
            let Some(found) = found else { break };
            if !chosen.contains(found) {
                chosen.push(*found);
            }
        }
        there = chosen;
    }
    let least = there.iter().map(|one| one.2).min().unwrap_or(0);
    (there.len().try_into().unwrap_or(u32::MAX), least)
}

pub fn read(asked_gpus: bool) -> Hardware {
    let (cpus, memory) = cpus_and_memory();
    let (gpus, gpu_memory) = if asked_gpus { gpus() } else { (0, 0) };
    Hardware {
        cpus,
        memory,
        gpus,
        gpu_memory,
    }
}
