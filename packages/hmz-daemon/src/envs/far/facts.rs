//! What a machine says of itself once it is reached.

use std::collections::{BTreeSet, HashMap};
use std::sync::Arc;
use std::time::Duration;

use nix::errno::Errno;

use super::anchor::{Anchor, Said, next};
use crate::envs::here::gpus_of;
use crate::envs::machine::{script, text};
use crate::envs::trouble::{Trouble, kind};
use crate::envs::{paths, words};
use crate::seam::Failure;
use crate::seam::env::Hardware;

/// How long saying it may take.
const WITHIN: Duration = Duration::from_secs(60);

/// Its places, what it has, and which of the programs environments are served with it has.
pub const PROBE: &str = r#"
printf 'home=%s\n' "$HOME"
s=${XDG_STATE_HOME:-}; case $s in /*) ;; *) s=$HOME/.local/state;; esac
s=$s/hmz
printf 'state=%s\n' "$s"
printf 'cpus=%s\n' "$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null \
  || sysctl -n hw.ncpu 2>/dev/null)"
if [ -r /proc/meminfo ]; then
  printf 'memkb=%s\n' "$(sed -n 's/^MemTotal: *\([0-9]*\) kB$/\1/p' /proc/meminfo)"
else
  printf 'memory=%s\n' "$(sysctl -n hw.memsize 2>/dev/null)"
fi
[ -z "${CUDA_VISIBLE_DEVICES+set}" ] || printf 'cuda=%s\n' "$CUDA_VISIBLE_DEVICES"
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=index,uuid,memory.total --format=csv,noheader,nounits 2>/dev/null | sed 's/^/gpu=/'
fi
for tool in bash git; do
  if command -v "$tool" >/dev/null 2>&1; then printf '%s=1\n' "$tool"
  else printf '%s=0\n' "$tool"
  fi
done
printf 'uid=%s\n' "$(id -u 2>/dev/null)"
if [ -r /etc/machine-id ]; then
  printf 'machine_id=%s\n' "$(tr -d '\r\n' </etc/machine-id)"
elif [ -r /var/lib/dbus/machine-id ]; then
  printf 'machine_id=%s\n' "$(tr -d '\r\n' </var/lib/dbus/machine-id)"
fi
exit 0
"#;

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Facts {
    pub home: String,
    /// Humanize's state directory.
    pub state: String,
    pub hardware: Hardware,
    /// The programs it said anything of, and those of them on its PATH.
    asked: BTreeSet<String>,
    there: BTreeSet<String>,
    pub machine_id: Option<String>,
    pub uid: Option<u32>,
}

impl Facts {
    /// Whether a program is on its PATH, or None where it said nothing of it.
    pub fn has(&self, tool: &str) -> Option<bool> {
        self.asked.contains(tool).then(|| self.there.contains(tool))
    }

    /// Reads what [`PROBE`] printed.
    pub fn read(said: &str) -> Result<Self, Failure> {
        let mut values: HashMap<&str, &str> = HashMap::new();
        let mut gpus = Vec::new();
        for line in said.lines() {
            let (key, value) = line.split_once('=').unwrap_or((line, ""));
            if key == "gpu" {
                gpus.push(value);
            } else {
                values.entry(key).or_insert(value.trim());
            }
        }
        let value = |name: &str| values.get(name).copied().filter(|one| !one.is_empty());
        let number = |name: &str| {
            let digits = value(name).filter(|one| one.bytes().all(|one| one.is_ascii_digit()));
            digits.and_then(|one| one.parse::<u64>().ok())
        };
        let Some(home) = value("home").filter(|one| one.starts_with('/')) else {
            let said = words::repr(said);
            let why = format!("the host did not say where its home is: {said}");
            return Err(Failure::new(kind::CONNECTION, why));
        };
        let state = paths::join(home, value("state").unwrap_or(".local/state/hmz"));
        let memory = number("memkb").map(|one| one.saturating_mul(1024));
        let (count, least) = gpus_of(gpus.into_iter(), values.get("cuda").copied());
        let tools = ["bash", "git"].into_iter();
        let asked = tools.filter(|one| matches!(value(one), Some("0" | "1")));
        let asked: BTreeSet<String> = asked.map(str::to_owned).collect();
        let there = asked.iter().filter(|one| value(one) == Some("1"));
        Ok(Self {
            home: paths::pure(home),
            state: paths::normal(&state),
            hardware: Hardware {
                cpus: number("cpus").map_or(1, |one| one.clamp(1, u32::MAX.into()) as u32),
                memory: memory.or_else(|| number("memory")).unwrap_or(0),
                gpus: count,
                gpu_memory: least,
            },
            there: there.cloned().collect(),
            asked,
            machine_id: value("machine_id").map(str::to_owned),
            uid: number("uid").and_then(|one| one.try_into().ok()),
        })
    }
}

/// Asks a machine what it has.
pub async fn asked(anchor: &Arc<Anchor>) -> Result<String, Trouble> {
    let argv = script(PROBE, &[]);
    let (exec, mut heard) = anchor.start(&argv[..3], "/", &HashMap::new(), None).await?;
    let _ = exec.ends_input().await;
    let (mut out, mut err) = (Vec::new(), Vec::new());
    let reading = async {
        loop {
            match next(&mut heard).await {
                Said::Wrote(data, false) => out.extend(data),
                Said::Wrote(data, true) => err.extend(data),
                Said::Exited(status) => return Ok(status),
                Said::Gone => return Err(Trouble::gone("the session to the controller ended")),
            }
        }
    };
    let Ok(ended) = tokio::time::timeout(WITHIN, reading).await else {
        let _ = exec.kills().await;
        let why = format!("/bin/sh took longer than {}s", WITHIN.as_secs());
        return Err(Trouble::says(Errno::ETIMEDOUT as i32, why));
    };
    match ended? {
        0 => Ok(text(&out)),
        status => {
            let why = match text(&err).trim() {
                "" => format!("exit {status}"),
                said => said.to_owned(),
            };
            Err(Trouble::says(
                Errno::EIO as i32,
                format!("/bin/sh failed: {why}"),
            ))
        }
    }
}
