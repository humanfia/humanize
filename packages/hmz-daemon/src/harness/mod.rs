//! The coding agents: each a session in the process of its harness driver.

mod check;
mod names;
mod process;
mod session;
pub mod spec;

use std::collections::{BTreeSet, HashMap};
use std::path::Path;
use std::sync::{Arc, Mutex, Weak};

use async_trait::async_trait;
use hmz_wire::harness::{
    Agent, AgentCheckParams, AgentCheckResult, DriverInfo, ErrorKind, GivenSkill, Nothing, Owner,
    Permission, SessionOpenParams, Strictness, ToolOffer, method,
};
use serde::Serialize;
use serde::de::DeserializeOwned;
use serde_json::{Map, Value};

use crate::places::Places;
use crate::plugins::{DiscoveredPlugin, Kind, find_plugin};
use crate::seam::Failure;
use crate::seam::agent::{AgentDriver, AgentSession, Opened, Opening, Working};
use crate::seam::reach::{Agents, Driving as How, Prices};
use crate::seam::record::SessionLine;
use crate::session::lock;

pub use check::Asking;
pub use names::codename;
use process::Driving;
use session::{Made, Talk};
use spec::Spec;

/// Whether there is a harness of a name, or an alias; or why the driver of one cannot be used.
pub fn known(places: &Places, name: &str) -> Result<bool, String> {
    Ok(find_plugin(places, Kind::Harness, name).is_some())
}

/// The processes of the harness drivers in use, one to a package.
pub struct Harnesses {
    places: Places,
    owner: Owner,
    prices: Option<Arc<dyn Prices>>,
    held: Mutex<HashMap<String, Slot>>,
}

/// Where the process of one package is held, which whoever needs it started waits at.
type Slot = Arc<tokio::sync::Mutex<Option<Arc<Driving>>>>;

impl Harnesses {
    /// Drives agents for `owner`, which is this process.
    pub fn new(places: Places, owner: Owner, prices: Option<Arc<dyn Prices>>) -> Arc<Self> {
        Arc::new(Self {
            places,
            owner,
            prices,
            held: Mutex::default(),
        })
    }

    /// The process of a package, started where it does not run.
    async fn driving(&self, plugin: &DiscoveredPlugin) -> Result<Arc<Driving>, Failure> {
        let id = plugin.manifest.id.clone();
        let slot = lock(&self.held).entry(id).or_default().clone();
        let mut held = slot.lock().await;
        if let Some(driving) = held.as_ref().filter(|one| !one.is_closed()) {
            return Ok(driving.clone());
        }
        let driving = Arc::new(Driving::start(plugin, &self.owner).await?);
        *held = Some(driving.clone());
        Ok(driving)
    }

    /// Asks the driver of a harness something that is about no session.
    pub async fn asks<T: DeserializeOwned>(
        &self,
        harness: &str,
        method: &'static str,
        params: &impl Serialize,
    ) -> Result<T, Failure> {
        let plugin = find_plugin(&self.places, Kind::Harness, harness);
        let bad = || Failure::refused(400, format!("{harness} is no harness."));
        let driving = self.driving(&plugin.ok_or_else(bad)?).await?;
        driving.call(method, params).await
    }

    /// Ends every process.
    pub async fn close(&self) {
        let held: Vec<Slot> = lock(&self.held).drain().map(|one| one.1).collect();
        let ending = held.into_iter().map(|slot| {
            tokio::spawn(async move {
                if let Some(driving) = slot.lock().await.take() {
                    driving.close().await;
                }
            })
        });
        for one in ending.collect::<Vec<_>>() {
            let _ = one.await;
        }
    }
}

#[async_trait]
impl Agents for Arc<Harnesses> {
    async fn open(&self, spec: &str, how: How) -> Result<Arc<dyn AgentDriver>, Failure> {
        let bad = |why: String| Failure::refused(400, why);
        let read = Spec::read(spec, &|name| known(&self.places, name)).map_err(bad)?;
        if !read.provider.is_empty() {
            let why = format!("{spec}: an agent on a saved account is not implemented yet.");
            return Err(Failure::refused(-32603, why));
        }
        let plugin = find_plugin(&self.places, Kind::Harness, &read.harness);
        let plugin = plugin.ok_or_else(|| bad(format!("{} is no harness.", read.harness)))?;
        let name = if how.name.is_empty() {
            codename()
        } else {
            how.name.clone()
        };
        Ok(Arc::new(Driver {
            harnesses: self.clone(),
            plugin,
            read,
            name,
            how,
            open: Mutex::default(),
        }))
    }
}

/// One agent: a harness, a model and an effort.
struct Driver {
    harnesses: Arc<Harnesses>,
    plugin: DiscoveredPlugin,
    read: Spec,
    name: String,
    how: How,
    open: Mutex<Vec<Weak<Talk>>>,
}

impl Driver {
    fn words(&self, name: &str) -> Option<BTreeSet<String>> {
        let said = self.plugin.manifest.words(name)?;
        Some(said.into_iter().map(str::to_owned).collect())
    }

    fn forks(&self) -> bool {
        let serves = self.capabilities();
        serves.contains("fork") || serves.contains("fork-in-place")
    }

    fn agent(&self, memory: Option<&Path>) -> Result<Agent, Failure> {
        let fence = Some(self.how.fence.as_str()).filter(|one| !one.is_empty());
        let fence = fence.map(|one| {
            one.parse()
                .map_err(|_| Failure::refused(400, format!("{one} puts up no fence.")))
        });
        Ok(Agent {
            name: self.name.clone(),
            harness: self.plugin.manifest.id.clone(),
            command: None,
            model: self.read.model.clone(),
            effort: self.read.effort.clone(),
            service_tier: None,
            account: None,
            goals: None,
            memory: Some(self.how.memory),
            memory_dir: memory.map(said),
            fence_backend: fence.transpose()?,
            strictness: Strictness::Off,
            offered: None,
        })
    }
}

fn said(at: &Path) -> String {
    at.to_string_lossy().into_owned()
}

/// Lets go of what a session was being opened in, where it did not come to be.
struct Opens<'a>(&'a Driving, Option<&'a str>);

impl Drop for Opens<'_> {
    fn drop(&mut self) {
        if let Some(id) = self.1 {
            self.0.unroutes(id);
        }
    }
}

#[async_trait]
impl AgentDriver for Driver {
    fn name(&self) -> &str {
        &self.name
    }

    fn harness(&self) -> &str {
        &self.plugin.manifest.id
    }

    fn model(&self) -> &str {
        &self.read.model
    }

    fn effort(&self) -> &str {
        &self.read.effort
    }

    fn provider(&self) -> &str {
        &self.read.provider
    }

    fn capabilities(&self) -> BTreeSet<String> {
        self.words("agent-mixins").unwrap_or_default()
    }

    fn reflective(&self) -> BTreeSet<String> {
        let both = || ["cli", "mcp"].map(str::to_owned).into();
        self.words("reflective").unwrap_or_else(both)
    }

    fn needs_environment(&self) -> bool {
        self.plugin.manifest.driver["environment"] != Value::Bool(false)
    }

    async fn efforts(&self) -> Result<Vec<String>, Failure> {
        let id = &self.plugin.manifest.id;
        let info = self.harnesses.asks(id, method::DRIVER_INFO, &Nothing {});
        let info: DriverInfo = info.await?;
        Ok(info.profile.efforts)
    }

    async fn unheld(
        &self,
        permission: &Permission,
        working: &Working,
    ) -> Result<Option<String>, Failure> {
        let asked = AgentCheckParams {
            agent: self.agent(None)?,
            permission: permission.clone(),
            dirs: working.dirs.iter().map(|one| said(one)).collect(),
            elsewhere: working.elsewhere,
            fenceless: working.fenceless,
            probe: true,
        };
        let id = &self.plugin.manifest.id;
        let checked = self.harnesses.asks(id, method::AGENT_CHECK, &asked);
        match checked.await {
            Ok(checked) => {
                let checked: AgentCheckResult = checked;
                Ok(Some(checked.unheld).filter(|one| !one.is_empty()))
            }
            // Such a driver refuses the session itself.
            Err(why) if why.kind == ErrorKind::MethodNotFound.as_str() => Ok(None),
            Err(why) => Err(why),
        }
    }

    async fn open(&self, opening: Opening) -> Result<Arc<dyn AgentSession>, Failure> {
        let driving = self.harnesses.driving(&self.plugin).await?;
        let fork_of = match &opening.fork_of {
            None => None,
            Some(of) => {
                let open = lock(&self.open)
                    .iter()
                    .filter_map(Weak::upgrade)
                    .collect::<Vec<_>>();
                let same = |one: &&Arc<Talk>| {
                    std::ptr::addr_eq(Arc::as_ptr(one), Arc::as_ptr(of)) && one.is_of(&driving)
                };
                let Some(of) = open.iter().find(same) else {
                    let why = "The session it is a fork of is not open.";
                    return Err(Failure::new("SessionError", why));
                };
                Some(of.id().to_owned())
            }
        };
        let session_id = uuid::Uuid::new_v4().simple().to_string();
        let harness = self.plugin.manifest.id.clone();
        let (clis, tools): (Vec<_>, Vec<_>) = opening.tools.iter().partition(|one| one.cli);
        let offers = tools.into_iter().map(|one| ToolOffer {
            name: one.name.clone(),
            about: one.description.clone(),
            takes: one.parameters.as_object().cloned().unwrap_or_default(),
        });
        let skills = opening.skills.iter().map(|one| GivenSkill {
            name: one.name.clone(),
            at: said(&one.at),
        });
        let kept = Some(opening.sessions.as_path()).filter(|one| !one.as_os_str().is_empty());
        let sheet = self.harnesses.prices.as_ref().map(|one| one.sheet());
        let asked = SessionOpenParams {
            session_id: session_id.clone(),
            agent: self.agent(opening.memory.as_deref())?,
            placement: opening.placement.wire.clone(),
            permission: opening.permission.clone(),
            skills: skills.collect(),
            hooks: session::hung(&opening.hooks),
            tools: offers.collect(),
            clis: clis.into_iter().map(|one| one.name.clone()).collect(),
            sessions: kept.map(said),
            prices: match sheet {
                Some(Value::Object(sheet)) => sheet,
                _ => Map::new(),
            },
            fork_of,
            carry_on: opening.carry_on.clone(),
        };
        let parent = opening.fork_of.as_ref().and_then(|one| one.id());
        let line = SessionLine {
            agent: self.name.clone(),
            backend: harness.clone(),
            provider: self.read.provider.clone(),
            parent: parent.unwrap_or_default(),
            ..SessionLine::default()
        };
        let talk = Talk::new(Made {
            id: session_id.clone(),
            driving: driving.clone(),
            prices: self.harnesses.prices.clone(),
            hooks: opening.hooks.clone(),
            tools: opening.tools.clone(),
            watch: opening.watch.clone(),
            record: opening.record.clone(),
            line,
            model: self.read.model.clone(),
            effort: self.read.effort.clone(),
        });
        // Before it is asked for: what the driver says of it may come ahead of the answer.
        let route: Arc<dyn process::Route> = talk.clone();
        driving.routes(&session_id, Arc::downgrade(&route));
        let mut opens = Opens(&driving, Some(&session_id));
        driving
            .call::<Nothing>(method::SESSION_OPEN, &asked)
            .await?;
        opens.1 = None;
        {
            let mut open = lock(&self.open);
            open.retain(|one| one.strong_count() > 0);
            open.push(Arc::downgrade(&talk));
        }
        let session: Arc<dyn AgentSession> = talk;
        opening.watch.opened(
            &session,
            &Opened {
                role: opening.role.clone(),
                agent: self.name.clone(),
                cli: harness.clone(),
                model: self.read.model.clone(),
                provider: self.read.provider.clone(),
                // The contract has no driver say which kinds of token its CLI counts.
                counts: Vec::new(),
                forks: self.forks(),
                kept: kept.map_or(String::new(), |one| said(&one.join(harness))),
                placement: Some(opening.placement.clone()),
                harness: String::new(),
            },
        );
        Ok(session)
    }

    async fn close(&self) {
        let open = std::mem::take(&mut *lock(&self.open));
        for one in open.iter().filter_map(Weak::upgrade) {
            one.close().await;
        }
    }
}
