//! The price list as OpenLLMPrices publishes it, as this machine keeps it, and as a harness
//! driver is handed it.

use std::collections::BTreeMap;
use std::fmt;
use std::path::Path;
use std::sync::LazyLock;

use regex::Regex;
use serde_json::{Map, Value, json};

use super::listing::{HOUR, Listing, Price, Rates};
use super::loose::{number, text};

/// A list that gives some model a price that is not a finite number of dollars: what else it is
/// wrong about is not known, so nothing is priced by it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PriceError(pub String);

impl fmt::Display for PriceError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for PriceError {}

/// What each priced category is called here. `cache_storage` is charged by the hour, and there
/// is no count of tokens to put it against.
const CATEGORIES: [(&str, &str); 4] = [
    ("input_tokens", "input"),
    ("output_tokens", "output"),
    ("cache_read_tokens", "cache_read"),
    ("cache_write_tokens", "cache_write"),
];

/// Where a `contextRange` puts a floor under the prompt: `input > 272k tokens`, `32k < input <=
/// 128k tokens`. A range with a ceiling alone is of the standard price.
static FLOOR: LazyLock<Regex> = LazyLock::new(|| {
    let floor = r"(?i)([\d.]+)\s*([km]?)\s*<\s*(?:input|prompt)|(?:input|prompt)\s*(>=?)\s*([\d.]+)\s*([km]?)";
    Regex::new(floor).expect("a pattern of this file's")
});

/// Cuts a published list down to what is kept: the prices per token of its newest version. None
/// for a document that is no such list, or is in another currency or by another unit.
pub fn trimmed(
    said: &Value,
    source: &str,
    etag: &str,
    fetched: f64,
) -> Result<Option<Value>, PriceError> {
    let is_ours = text(said.get("currency")) == "USD" && text(said.get("unit")).contains("1M");
    let versions = said.get("versions").and_then(Value::as_array);
    let (true, Some(versions)) = (is_ours, versions) else {
        return Ok(None);
    };
    // By its date, and not by its place: the first of those dated alike.
    let mut newest: Option<(&Value, String)> = None;
    for one in versions.iter().filter(|one| one.is_object()) {
        let date = text(one.get("date"));
        if newest.as_ref().is_none_or(|newest| date > newest.1) {
            newest = Some((one, date));
        }
    }
    let Some((newest, date)) = newest else {
        return Ok(None);
    };
    let yuan = yuan(said.get("exchangeRate"));
    let mut models = Map::new();
    let every = newest.get("models").and_then(Value::as_array);
    for one in every.into_iter().flatten().filter(|one| one.is_object()) {
        let named = text(one.get("id"));
        let mut tiers = per_million(one.get("pricingItems"), &named, yuan)?;
        let Some(per) = tiers.remove(&0).filter(|_| !named.is_empty()) else {
            continue;
        };
        let mut kept = json!({
            "provider": text(one.get("provider")),
            "name": text(one.get("name")),
            "per_million": per,
        });
        if !tiers.is_empty() {
            let tiers = tiers
                .into_iter()
                .map(|one| (one.0.to_string(), one.1.into()));
            kept["tiers"] = Value::Object(tiers.collect());
        }
        models.insert(named, kept);
    }
    Ok((!models.is_empty()).then(|| {
        json!({
            "source": source, "etag": etag, "fetched": fetched, "date": date, "models": models,
        })
    }))
}

/// How many yuan the list says a dollar buys, where it says so in a figure that can be used.
fn yuan(said: Option<&Value>) -> Option<f64> {
    let said = said.filter(|one| one.get("pair").and_then(Value::as_str) == Some("USD/CNY"))?;
    number(said.get("usdCny")?).filter(|rate| rate.is_finite() && *rate > 0.0)
}

/// What a model costs per million tokens, by the line a prompt must be longer than and then by
/// kind. Within a tier the first price of a kind stands, but that a write to a cache kept for an
/// hour is a kind beside the one kept for five minutes, whichever comes first.
fn per_million(
    items: Option<&Value>,
    named: &str,
    yuan: Option<f64>,
) -> Result<BTreeMap<i64, Map<String, Value>>, PriceError> {
    let mut tiers: BTreeMap<i64, Map<String, Value>> = BTreeMap::new();
    for item in items.and_then(Value::as_array).into_iter().flatten() {
        let category = text(item.get("category"));
        let Some(&(_, kind)) = CATEGORIES.iter().find(|one| one.0 == category) else {
            continue;
        };
        let conditions = item.get("conditions");
        let lasting = conditions.and_then(|one| one.get("cacheDuration"));
        let is_hour = kind == "cache_write" && lasting.and_then(Value::as_str) == Some("1h");
        let kind = if is_hour { HOUR } else { kind };
        let Some(rate) = item.get("price").and_then(number) else {
            continue;
        };
        finite(named, kind, rate)?;
        let exchange = match text(item.get("currency")).as_str() {
            "" | "USD" => Some(1.0),
            "CNY" => yuan,
            _ => None,
        };
        let per = tiers.entry(line(conditions)).or_default();
        if let Some(exchange) = exchange.filter(|_| rate >= 0.0 && !per.contains_key(kind)) {
            per.insert(kind.into(), finite(named, kind, rate / exchange)?.into());
        }
    }
    tiers.retain(|_, per| !per.is_empty());
    Ok(tiers)
}

/// The line a prompt is longer than under an item's `contextRange`, or 0. `>= 32k` is past
/// 31,999.
fn line(conditions: Option<&Value>) -> i64 {
    let said = text(conditions.and_then(|one| one.get("contextRange")));
    let Some(floor) = FLOOR.captures(&said) else {
        return 0;
    };
    let of = |digits: usize| {
        let scale = match floor[digits + 1].to_ascii_lowercase().as_str() {
            "k" => 1e3,
            "m" => 1e6,
            _ => 1.0,
        };
        floor[digits]
            .parse::<f64>()
            .ok()
            .map(|one| (one * scale) as i64)
    };
    if floor.get(1).is_some() {
        return of(1).unwrap_or(0);
    }
    of(4).map_or(0, |line| line - i64::from(&floor[3] == ">="))
}

fn finite(named: &str, kind: &str, rate: f64) -> Result<f64, PriceError> {
    if rate.is_finite() {
        return Ok(rate);
    }
    let said = if rate.is_nan() {
        "nan".to_owned()
    } else {
        rate.to_string()
    };
    Err(PriceError(format!(
        "prices {named}'s {kind} tokens at {said} dollars, which is not a number; point the \
         setting prices at a list that prices it, or set it to false"
    )))
}

/// The list as it was kept at a path. What cannot be read as one lists nothing.
pub fn kept(said: &Value, at: &Path) -> Result<Listing, PriceError> {
    let refused = |why: PriceError| {
        let at = at.display();
        PriceError(format!("the price list kept at {at} {why}, or delete it"))
    };
    let mut models = Vec::new();
    for (named, one) in said
        .get("models")
        .and_then(Value::as_object)
        .into_iter()
        .flatten()
    {
        if !one.is_object() {
            continue;
        }
        let per_million = rates(named, one.get("per_million")).map_err(refused)?;
        let mut tiers = BTreeMap::new();
        for (line, tier) in one
            .get("tiers")
            .and_then(Value::as_object)
            .into_iter()
            .flatten()
        {
            let digits = line.bytes().all(|one| one.is_ascii_digit());
            let Some(line) = line.parse().ok().filter(|line| digits && *line > 0) else {
                continue;
            };
            let tier = rates(named, Some(tier)).map_err(refused)?;
            if !tier.is_empty() {
                tiers.insert(line, tier);
            }
        }
        if !per_million.is_empty() {
            models.push(Price {
                model: named.clone(),
                name: text(one.get("name")),
                provider: text(one.get("provider")),
                per_million,
                tiers,
            });
        }
    }
    Ok(Listing::new(text(said.get("date")), models))
}

fn rates(named: &str, per: Option<&Value>) -> Result<Rates, PriceError> {
    let each = per.and_then(Value::as_object).into_iter().flatten();
    let each = each.filter_map(|(kind, rate)| Some((kind, number(rate)?)));
    each.map(|(kind, rate)| Ok((kind.clone(), finite(named, kind, rate)?)))
        .collect()
}

/// A reading in the form the list is published in: read again, it is the same.
pub fn sheet(listing: &Listing) -> Value {
    let models = listing.models().map(|one| {
        let standard = std::iter::once((None, &one.per_million));
        let past = one.tiers.iter().map(|(line, tier)| (Some(line), tier));
        let items = standard.chain(past).flat_map(|(line, per)| {
            per.iter().filter_map(move |(kind, rate)| {
                let (kind, is_hour) = match kind.as_str() {
                    HOUR => ("cache_write", true),
                    kind => (kind, false),
                };
                let category = CATEGORIES.iter().find(|one| one.1 == kind)?.0;
                let mut conditions = Map::new();
                if let Some(line) = line {
                    let range = format!("input > {line} tokens");
                    conditions.insert("contextRange".into(), range.into());
                }
                if is_hour {
                    conditions.insert("cacheDuration".into(), "1h".into());
                }
                Some(json!({"category": category, "price": rate, "conditions": conditions}))
            })
        });
        json!({
            "id": one.model, "name": one.name, "provider": one.provider,
            "pricingItems": items.collect::<Vec<_>>(),
        })
    });
    json!({
        "currency": "USD",
        "unit": "per 1M tokens",
        "versions": [{"date": listing.date, "models": models.collect::<Vec<_>>()}],
    })
}
