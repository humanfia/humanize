//! Where the price list and the newest release are read from: a URL, or a file.

use std::time::Duration;

use reqwest::StatusCode;
use reqwest::header::{ACCEPT, ETAG, IF_NONE_MATCH, USER_AGENT};
use serde_json::Value;

use crate::places::Places;
use crate::store::settings::read_settings_json;

/// What the settings say something is read from: `otherwise` where they say nothing, and None
/// where they turn it off.
pub fn named(places: &Places, key: &str, otherwise: &str) -> Option<String> {
    let settings = read_settings_json(&places.settings_toml()).unwrap_or_default();
    let said = match settings.get(key) {
        Some(Value::Bool(false)) => "",
        Some(Value::String(said)) => said.trim(),
        _ => otherwise,
    };
    Some(said.to_owned()).filter(|one| !one.is_empty())
}

/// How something is read, and how much of it.
#[derive(Debug, Clone, Copy)]
pub struct Reading {
    /// How long whoever answers may be silent.
    pub patience: Duration,
    /// The most bytes read of the answer.
    pub most: usize,
    /// Whether a URL may be `http://`, which one of a test's own server is.
    pub plain: bool,
}

pub enum Answer {
    /// What it says, and its entity tag, or "".
    Said(Vec<u8>, String),
    /// It says what it said under the tag it was asked with.
    Unchanged,
}

impl Reading {
    /// Reads a source, or says why it could not be.
    pub async fn read(&self, source: &str, etag: &str) -> Result<Answer, String> {
        if source.contains("://") {
            return self.fetched(source, etag).await;
        }
        let read = tokio::fs::read(source).await;
        let said = read.map_err(|why| why.to_string())?;
        Ok(Answer::Said(said, String::new()))
    }

    /// Through the proxy the environment names, where it names one.
    async fn fetched(&self, url: &str, etag: &str) -> Result<Answer, String> {
        let why = |why: reqwest::Error| why.without_url().to_string();
        let client = reqwest::Client::builder()
            .https_only(!self.plain)
            .connect_timeout(self.patience)
            .read_timeout(self.patience)
            .build()
            .map_err(why)?;
        let mut asked = client
            .get(url)
            .header(ACCEPT, "application/json")
            .header(USER_AGENT, "humanize");
        if !etag.is_empty() {
            asked = asked.header(IF_NONE_MATCH, etag);
        }
        let mut answer = asked.send().await.map_err(why)?;
        if answer.status() == StatusCode::NOT_MODIFIED {
            return Ok(Answer::Unchanged);
        }
        if !answer.status().is_success() {
            return Err(format!("it answered {}", answer.status()));
        }
        let etag = answer.headers().get(ETAG).and_then(|one| one.to_str().ok());
        let etag = etag.unwrap_or("").to_owned();
        let mut said = Vec::new();
        while said.len() < self.most
            && let Some(piece) = answer.chunk().await.map_err(why)?
        {
            said.extend_from_slice(&piece);
        }
        said.truncate(self.most);
        Ok(Answer::Said(said, etag))
    }
}
