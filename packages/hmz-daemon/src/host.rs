//! The hosts this daemon keeps, and the subscriptions to them. Nothing opens one yet.

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::Mutex;

use crate::rpc::RpcError;
use serde_json::Value;

#[derive(Clone, Debug)]
pub struct HostSlot {
    pub workspace: String,
    pub slot: String,
    pub state: String,
    pub run: Option<String>,
    pub epic_kind: String,
    pub flow: Option<String>,
    pub epic: Option<String>,
    pub chat: Option<String>,
    pub task: Option<String>,
    pub clients: usize,
    pub board: HashMap<String, Value>,
    pub pending: Vec<Value>,
    pub envs: HashMap<String, PathBuf>,
}

impl HostSlot {
    pub fn new(workspace: String, slot: String) -> Self {
        let mut envs = HashMap::new();
        envs.insert("workspace".to_owned(), PathBuf::from(&workspace));
        envs.insert("default".to_owned(), PathBuf::from(&workspace));
        Self {
            workspace,
            slot,
            state: "idle".to_owned(),
            run: None,
            epic_kind: "epic".to_owned(),
            flow: None,
            epic: None,
            chat: None,
            task: None,
            clients: 0,
            board: HashMap::new(),
            pending: Vec::new(),
            envs,
        }
    }
}

#[derive(Clone, Debug)]
pub struct Subscription {
    pub sub: String,
    pub workspace: String,
    pub slot: String,
}

#[derive(Default)]
pub struct HostManager {
    pub hosts: Mutex<HashMap<(String, String), HostSlot>>,
    pub subs: Mutex<HashMap<String, Subscription>>,
}

impl HostManager {
    pub fn resolve_sub(&self, sub_id: &str) -> Result<Subscription, RpcError> {
        self.subs
            .lock()
            .unwrap()
            .get(sub_id)
            .cloned()
            .ok_or_else(|| RpcError::new(410, format!("There is no subscription {sub_id}.")))
    }

    pub fn env_root_for_sub(&self, sub_id: &str, env_id: &str) -> Result<PathBuf, RpcError> {
        let sub = self.resolve_sub(sub_id)?;
        let hosts = self.hosts.lock().unwrap();
        let host = hosts
            .get(&(sub.workspace.clone(), sub.slot.clone()))
            .ok_or_else(|| RpcError::not_found("Host is not open."))?;
        Ok(host
            .envs
            .get(env_id)
            .cloned()
            .unwrap_or_else(|| PathBuf::from(&sub.workspace)))
    }
}
