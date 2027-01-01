//! The list fetched from a file and from a server of the test's own, and kept, as
//! `protocol/daemon/schemas/prices.schema.json` states it.

use std::path::PathBuf;

use serde_json::json;

use super::*;
use crate::catalogue::testing::{READING, Server, clock};
use crate::seam::fake::FakeClock;

const DAY: Duration = Duration::from_secs(24 * 3600);

struct Kept {
    root: tempfile::TempDir,
    clock: Arc<FakeClock>,
    list: Arc<PriceList>,
}

impl Kept {
    fn new() -> Self {
        let (root, clock) = (tempfile::tempdir().unwrap(), clock());
        let places = Places::under(root.path());
        std::fs::create_dir_all(&places.machine).unwrap();
        std::fs::create_dir_all(&places.config).unwrap();
        let list = PriceList::reading(places, clock.clone(), READING);
        Self { root, clock, list }
    }

    fn at(&self) -> PathBuf {
        self.list.places.prices_json()
    }

    fn sets(&self, source: &str) {
        let said = format!("prices = {}\n", toml::Value::from(source));
        std::fs::write(self.list.places.settings_toml(), said).unwrap();
    }

    /// Has the settings name a file that says this.
    fn says(&self, said: &str) -> PathBuf {
        let at = self.root.path().join("source.json");
        std::fs::write(&at, said).unwrap();
        self.sets(at.to_str().unwrap());
        at
    }

    /// Marks what is kept as written so long ago.
    fn ages(&self, age: Duration) {
        let kept = std::fs::File::options().write(true).open(self.at());
        kept.unwrap().set_modified(self.clock.wall() - age).unwrap();
    }

    fn input(&self) -> Option<f64> {
        let read = self.list.read().unwrap();
        read.price("claude-opus-5")
            .map(|one| one.per_million["input"])
    }

    async fn idle(&self) {
        let mut fetching = self.list.fetching.subscribe();
        fetching.wait_for(|one| !one).await.unwrap();
    }
}

/// A list whose one model costs that much a million tokens in.
fn list(input: &str) -> String {
    let said = r#"{"currency": "USD", "unit": "per 1M tokens", "versions": [{"date": "2026-09-01",
        "models": [{"id": "claude-opus-5", "name": "Claude Opus 5", "provider": "anthropic",
        "pricingItems": [{"category": "input_tokens", "price": INPUT}]}]}]}"#;
    said.replace("INPUT", input)
}

#[tokio::test]
async fn nothing_is_priced_before_anything_is_kept() {
    let kept = Kept::new();
    let read = kept.list.read().unwrap();
    assert!(read.is_empty() && read.price("claude-opus-5").is_none());
    let tokens = Tokens {
        kinds: [("input".to_owned(), 5.0)].into(),
        ..Tokens::default()
    };
    let quote = kept.list.quote("claude-opus-5", &tokens).unwrap();
    assert_eq!((quote.dollars, quote.complete), (0.0, false));
}

#[tokio::test]
async fn turned_off_nothing_is_fetched_and_what_is_kept_serves() {
    let kept = Kept::new();
    for off in ["false", "\"\"", "\"  \""] {
        let said = format!("prices = {off}\n");
        std::fs::write(kept.list.places.settings_toml(), said).unwrap();
        assert!(!kept.list.due());
        assert!(!kept.list.fetched().await);
        kept.list.refresh();
        assert!(!*kept.list.fetching.borrow());
    }
    assert!(!kept.list.ready(&CancellationToken::new()).await.unwrap());
}

#[tokio::test]
async fn what_is_kept_is_what_the_schema_says_and_says_when() {
    let kept = Kept::new();
    let at = kept.says(&list("5"));
    assert!(kept.list.fetched().await);
    let said: Value = serde_json::from_slice(&std::fs::read(kept.at()).unwrap()).unwrap();
    let fetched = kept.clock.wall().duration_since(UNIX_EPOCH).unwrap();
    let opus = json!({
        "provider": "anthropic", "name": "Claude Opus 5", "per_million": {"input": 5.0},
    });
    assert_eq!(
        said,
        json!({
            "source": at, "etag": "", "fetched": fetched.as_secs_f64(), "date": "2026-09-01",
            "models": {"claude-opus-5": opus},
        })
    );
    assert_eq!(kept.input(), Some(5.0));
}

/// A source is asked once an hour at most, another at once, and a reading taken before one lands
/// stays as it was.
#[tokio::test]
async fn a_source_is_asked_once_an_hour_and_a_reading_stays() {
    let kept = Kept::new();
    kept.says(&list("5"));
    let stopped = CancellationToken::new();
    let run = kept.list.for_run(true, &stopped).await.unwrap();
    kept.says(&list("6"));
    assert!(!kept.list.fetched().await, "within the hour");
    let other = kept.root.path().join("other.json");
    std::fs::write(&other, list("7")).unwrap();
    kept.sets(other.to_str().unwrap());
    assert!(kept.list.fetched().await);
    assert_eq!(kept.input(), Some(7.0));
    kept.says(&list("6"));
    kept.clock.passes(LEFT_ALONE);
    assert!(kept.list.fetched().await);
    assert_eq!(kept.input(), Some(6.0));
    assert_eq!(
        run.price("claude-opus-5").unwrap().per_million["input"],
        5.0
    );
}

#[tokio::test]
async fn a_list_a_day_old_is_fetched_in_the_background() {
    let kept = Kept::new();
    kept.says(&list("5"));
    kept.list.refresh();
    kept.idle().await;
    assert_eq!(kept.input(), Some(5.0));
    kept.says(&list("6"));
    kept.clock.passes(DAY);
    kept.ages(DAY - Duration::from_secs(1));
    assert!(!kept.list.due());
    kept.list.refresh();
    kept.idle().await;
    assert_eq!(kept.input(), Some(5.0));
    kept.ages(DAY);
    assert!(kept.list.due());
    kept.list.refresh();
    kept.idle().await;
    assert_eq!(kept.input(), Some(6.0));
}

/// A run held to a cost waits for no list where the one kept is fresh, whatever its source says now.
#[tokio::test]
async fn a_fresh_list_serves_a_run_as_it_is() {
    let kept = Kept::new();
    let stopped = CancellationToken::new();
    kept.says(&list("5"));
    assert!(kept.list.ready(&stopped).await.unwrap());
    kept.says(&list("6"));
    kept.clock.passes(LEFT_ALONE);
    kept.ages(LEFT_ALONE);
    assert!(kept.list.ready(&stopped).await.unwrap());
    kept.idle().await;
    assert_eq!(kept.input(), Some(5.0));
}

/// What cannot be read leaves what is kept serving, a run held to a cost among those served.
#[tokio::test]
async fn a_source_that_cannot_be_read_leaves_what_is_kept() {
    let kept = Kept::new();
    kept.says(&list("5"));
    assert!(kept.list.fetched().await);
    let foreign = list("6").replace("USD", "CNY");
    for broken in ["", "no json", "[]", "{}", &foreign, &list("\"6\"")] {
        kept.says(broken);
        kept.clock.passes(LEFT_ALONE);
        assert!(!kept.list.fetched().await, "{broken}");
        assert_eq!(kept.input(), Some(5.0));
    }
    kept.sets("/nowhere/prices.json");
    kept.ages(3 * DAY);
    assert!(kept.list.ready(&CancellationToken::new()).await.unwrap());
    assert_eq!(kept.input(), Some(5.0));
}

/// A session is priced by the list its driver was handed, whatever is fetched
/// since, and one handed none is never said to be priced in full.
#[tokio::test]
async fn a_session_is_priced_by_the_list_it_was_opened_with() {
    let kept = Kept::new();
    assert!(kept.list.pinned().is_none());
    kept.says(&list("5"));
    assert!(kept.list.fetched().await);
    let pinned = kept.list.pinned().unwrap();
    assert_eq!(pinned.sheet(), kept.list.sheet());
    kept.says(&list("8"));
    kept.clock.passes(LEFT_ALONE);
    assert!(kept.list.fetched().await);
    let tokens = Tokens {
        kinds: [("input".to_owned(), 1e6)].into(),
        ..Tokens::default()
    };
    let quote = |list: &dyn Prices| {
        let quote = list.quote("claude-opus-5", &tokens).unwrap();
        (quote.dollars, quote.complete, quote.counting)
    };
    assert_eq!(quote(&*pinned), (5.0, true, Counting::Exact));
    assert_eq!(quote(&*kept.list), (8.0, false, Counting::Unknown));
    // What was spent at no model in particular has no price.
    let none = pinned.quote("", &tokens).unwrap();
    let none = (none.dollars, none.complete, none.counting);
    assert_eq!(none, (0.0, false, Counting::Unknown));
}

/// A price that is no number refuses every price, until its source says another or another
/// source is named.
#[tokio::test]
async fn a_price_that_is_no_number_refuses_them_all() {
    let kept = Kept::new();
    kept.says(&list("5"));
    assert!(kept.list.fetched().await);
    let at = kept.says(&list("NaN"));
    kept.clock.passes(LEFT_ALONE);
    assert!(!kept.list.fetched().await);
    let why = format!(
        "the price list at {} prices claude-opus-5's input tokens at nan dollars, which is not a \
         number; point the setting prices at a list that prices it, or set it to false",
        at.display()
    );
    assert_eq!(kept.list.read().unwrap_err().0, why);
    let stopped = CancellationToken::new();
    let run = kept.list.for_run(false, &stopped).await;
    assert_eq!(Failure::from(run.unwrap_err()).message, why);
    let quote = kept
        .list
        .quote("claude-opus-5", &Tokens::default())
        .unwrap();
    assert_eq!((quote.dollars, quote.complete), (f64::INFINITY, false));
    assert_eq!(kept.list.sheet(), Listing::default().sheet());
    assert!(kept.list.pinned().is_none());
    // The list kept before is not lost, and serves under another source.
    kept.sets("");
    assert_eq!(kept.input(), Some(5.0));
    // Fixed within the hour, it is read as soon as anybody asks.
    kept.says(&list("8"));
    assert!(kept.list.fetched().await);
    assert_eq!(kept.input(), Some(8.0));
}

#[tokio::test]
async fn a_kept_price_that_is_no_number_refuses_them_all() {
    let kept = Kept::new();
    kept.sets("");
    let why = format!(
        "the price list kept at {} prices m's input tokens at inf dollars, which is not a number; \
         point the setting prices at a list that prices it, or set it to false, or delete it",
        kept.at().display()
    );
    for one in [
        r#"{"per_million": {"input": 1}, "tiers": {"9": {"input": 1e999}}}"#,
        r#"{"per_million": {"input": 1e999}}"#,
    ] {
        std::fs::write(kept.at(), format!(r#"{{"models": {{"m": {one}}}}}"#)).unwrap();
        // Another writing of it, whenever that was.
        kept.clock.passes(DAY);
        kept.ages(Duration::ZERO);
        assert_eq!(kept.list.read().unwrap_err().0, why);
    }
    std::fs::write(kept.at(), "no json").unwrap();
    kept.ages(DAY);
    assert!(kept.list.read().unwrap().is_empty());
}

#[tokio::test]
async fn a_url_is_asked_by_the_tag_of_its_own_last_answer() {
    let kept = Kept::new();
    let server = Server::new("200 OK", "ETag: \"one\"\r\n", &list("5")).await;
    kept.sets(&server.url);
    assert!(kept.list.fetched().await);
    assert_eq!(kept.input(), Some(5.0));
    server.answers("304 Not Modified", "", "");
    kept.clock.passes(LEFT_ALONE);
    kept.ages(2 * DAY);
    assert!(kept.list.due());
    assert!(kept.list.fetched().await);
    assert!(!kept.list.due(), "dated forward");
    assert_eq!(kept.input(), Some(5.0));
    let other = Server::new("500 Broken", "", &list("6")).await;
    kept.sets(&other.url);
    assert!(!kept.list.fetched().await);
    assert_eq!(kept.input(), Some(5.0));

    let heard = server.heard();
    assert_eq!(heard.len(), 2);
    let first = heard[0].to_lowercase();
    assert!(first.starts_with("get /data http/1.1\r\n"), "{first}");
    assert!(
        first.contains("accept: application/json\r\n")
            && first.contains("user-agent: humanize\r\n")
    );
    assert!(!first.contains("if-none-match"));
    assert!(
        heard[1]
            .to_lowercase()
            .contains("if-none-match: \"one\"\r\n")
    );
    assert!(!other.heard()[0].to_lowercase().contains("if-none-match"));
}

/// Only what `effects.yaml` allows is reached: a URL of any other scheme is not.
#[tokio::test]
async fn a_list_is_fetched_over_https_alone() {
    let kept = Kept::new();
    let server = Server::new("200 OK", "", &list("5")).await;
    let reading = Reading {
        plain: false,
        ..READING
    };
    let list = PriceList::reading(kept.list.places.clone(), kept.clock.clone(), reading);
    for url in [server.url.as_str(), "ftp://127.0.0.1/prices.json"] {
        kept.sets(url);
        assert!(!list.fetched().await);
    }
    assert!(server.heard().is_empty() && !kept.at().exists());
}

/// A run held to a cost waits for as long as a fetch may take, and not once it is stopped.
#[tokio::test]
async fn a_run_waits_for_a_list_only_so_long() {
    let kept = Kept::new();
    // It takes a connection, and never answers.
    let silent = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    kept.sets(&format!("http://{}/", silent.local_addr().unwrap()));
    let stopped = CancellationToken::new();
    let list = kept.list.clone();
    let waits = tokio::spawn(async move { list.ready(&CancellationToken::new()).await });
    while !*kept.list.fetching.borrow() {
        tokio::task::yield_now().await;
    }
    // Another waits on the same fetch, which stands.
    let (list, stops) = (kept.list.clone(), stopped.clone());
    let another = tokio::spawn(async move { list.ready(&stops).await });
    tokio::time::sleep(Duration::from_millis(20)).await;
    assert!(!waits.is_finished() && !another.is_finished());
    stopped.cancel();
    assert_eq!(another.await.unwrap(), Ok(false));
    assert!(!waits.is_finished());
    kept.clock.passes(WAITING);
    assert_eq!(waits.await.unwrap(), Ok(false));
    assert!(
        *kept.list.fetching.borrow(),
        "it lands for the turns after the first"
    );
}

#[tokio::test]
async fn copies_left_half_written_are_swept() {
    let kept = Kept::new();
    kept.says(&list("5"));
    let machine = &kept.list.places.machine;
    let copies = [
        ".prices.json.ab.new",
        ".prices.json.ab.hmz-tmp",
        "prices.json.123",
    ];
    let others = ["prices.jsonl", "releases.json", ".prices.json.new"];
    for name in copies.iter().chain(&others) {
        std::fs::write(machine.join(name), "").unwrap();
    }
    assert!(kept.list.fetched().await);
    assert!(
        copies.iter().all(|one| machine.join(one).exists()),
        "too new"
    );
    kept.clock.passes(LEFT_ALONE + ABANDONED);
    assert!(kept.list.fetched().await);
    assert!(copies.iter().all(|one| !machine.join(one).exists()));
    assert!(others[..2].iter().all(|one| machine.join(one).exists()));
}
