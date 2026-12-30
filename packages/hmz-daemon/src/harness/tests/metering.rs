//! What is counted of reports that come in any order.

use std::collections::BTreeMap;

use crate::wire::harness::{Billing, Charge, Counting as Told};
use proptest::prelude::*;

use super::super::meter::Meter;
use super::*;
use crate::seam::money::UsageSink;

/// One report: which attempt, how much of `m` and `n` it wrote and read in all, how well counted,
/// and whether a subscription covers it.
type Report = (usize, u32, u32, u32, u8, bool);

fn charge(report: &Report) -> Charge {
    let (attempt, m, n, input, counting, subscribed) = *report;
    let of = |output: u32| Tokens {
        kinds: BTreeMap::from([
            ("input".to_owned(), input.into()),
            ("output".to_owned(), output.into()),
        ]),
        ..Tokens::default()
    };
    Charge {
        session_id: "s".into(),
        turn_id: format!("t{attempt}"),
        models: BTreeMap::from([("m".to_owned(), of(m)), ("n".to_owned(), of(n))]),
        counting: [Told::Exact, Told::Accounted, Told::Unknown][usize::from(counting)],
        billing: if subscribed {
            Billing::Subscribed
        } else {
            Billing::Metered
        },
    }
}

fn reports() -> impl Strategy<Value = Vec<Report>> {
    let one = (
        0..3usize,
        0..50u32,
        0..50u32,
        0..50u32,
        0..3u8,
        any::<bool>(),
    );
    proptest::collection::vec(one, 1..20)
}

/// Every step told to a sink.
#[derive(Default)]
struct Steps(Mutex<Vec<Usage>>);

impl crate::seam::money::UsageSink for Steps {
    fn add(&self, more: Usage) {
        lock(&self.0).push(more);
    }
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(200))]

    /// INV-HRNDRV-002, REQ-HRNDRV-012: what is known of an attempt never grows, and each report
    /// stands in place of the attempt's last.
    #[test]
    fn inv_hrndrv_002_an_attempt_is_counted_once_and_never_better(all in reports()) {
        let meter = Meter::new(FakeClock::new(false), Some(Arc::new(List)));
        let sink = Arc::new(Steps::default());
        meter.begin(sink.clone(), Limits::default());
        for one in 0..3 {
            meter.opens(&format!("t{one}"));
        }
        let mut last = [None; 3];
        let mut worst = [2u8; 3];
        for one in &all {
            let least = [2, 1, 0][usize::from(one.4)];
            worst[one.0] = worst[one.0].min(least);
            prop_assert_eq!(meter.charged(charge(one)), None);
            last[one.0] = Some(*one);
            let told = lock(&sink.0).last().unwrap().counting;
            let known = [Counting::Unknown, Counting::Accounted, Counting::Exact];
            prop_assert_eq!(told, known[usize::from(worst[one.0])]);
        }
        let mut whole = Usage::default();
        for one in lock(&sink.0).iter() {
            whole.add(*one);
        }
        let last: Vec<Report> = last.into_iter().flatten().collect();
        let cost: f64 = last.iter().map(|one| f64::from(one.1) + 2.0 * f64::from(one.2)).sum();
        prop_assert!((whole.cost - cost).abs() < 1e-6);
        let covered = last.iter().filter(|one| one.5);
        let covered: f64 = covered.map(|one| f64::from(one.1) + 2.0 * f64::from(one.2)).sum();
        prop_assert!((whole.api_equivalent - covered).abs() < 1e-6);
        // Tokens once written stay written, whatever a later report says of them.
        let most = (0..3).map(|at| {
            let of = all.iter().filter(|one| one.0 == at);
            of.map(|one| u64::from(one.1 + one.2)).max().unwrap_or_default()
        });
        prop_assert_eq!(whole.output_tokens, most.sum::<u64>());
        prop_assert_eq!(meter.usage(), whole);
        prop_assert!(meter.ends().is_ok());
    }

    /// REQ-DAEMON-044: a turn is past its limit from the first report that brings it there.
    #[test]
    fn req_daemon_044_a_limit_is_reached_once(all in reports(), most in 1..200u32) {
        let meter = Meter::new(FakeClock::new(false), Some(Arc::new(List)));
        let limits = Limits { cost: Some(most.into()), cost_graceful: false, ..Limits::default() };
        meter.begin(Arc::new(Steps::default()), limits);
        for one in 0..3 {
            meter.opens(&format!("t{one}"));
        }
        let (mut costs, mut over) = ([0.0; 3], false);
        for one in &all {
            costs[one.0] = f64::from(one.1) + 2.0 * f64::from(one.2);
            let past = costs.iter().sum::<f64>() >= most.into();
            let reached = meter.charged(charge(one)).is_some();
            prop_assert_eq!(reached, past && !over);
            over |= past;
            prop_assert_eq!(meter.is_over(), over);
        }
        prop_assert_eq!(meter.ends().is_err(), over);
    }
}

fn metered(prices: Option<Arc<dyn Prices>>) -> (Meter, Arc<Spent>) {
    let meter = Meter::new(FakeClock::new(false), prices);
    let sink = Arc::new(Spent::default());
    meter.begin(sink.clone(), Limits::default());
    meter.opens("t0");
    (meter, sink)
}

/// REQ-DAEMON-044: a turn is over only once all that was charged to it is where it is added up.
#[test]
fn a_turn_waits_for_what_was_charged_to_it() {
    struct Slow {
        taken: Mutex<Vec<u64>>,
        entered: Mutex<std::sync::mpsc::Sender<()>>,
        released: Mutex<std::sync::mpsc::Receiver<()>>,
    }
    impl UsageSink for Slow {
        fn add(&self, more: Usage) {
            if more.output_tokens > 0 {
                lock(&self.entered).send(()).unwrap();
                lock(&self.released).recv().unwrap();
            }
            lock(&self.taken).push(more.output_tokens);
        }
    }
    let (enters, entered) = std::sync::mpsc::channel();
    let (releases, released) = std::sync::mpsc::channel();
    let sink = Arc::new(Slow {
        taken: Mutex::default(),
        entered: Mutex::new(enters),
        released: Mutex::new(released),
    });
    let meter = Meter::new(FakeClock::new(false), None);
    meter.begin(sink.clone(), Limits::default());
    meter.opens("t0");
    std::thread::scope(|scope| {
        scope.spawn(|| meter.charged(charge(&(0, 3, 0, 1, 0, false))));
        entered.recv().unwrap();
        let ending = scope.spawn(|| meter.ends());
        std::thread::sleep(Duration::from_millis(100));
        let early = ending.is_finished();
        releases.send(()).unwrap();
        ending.join().unwrap().unwrap();
        assert!(!early);
    });
    assert_eq!(*lock(&sink.taken), [3, 0]);
}

/// REQ-DAEMON-044: what is priced is each model's tokens as its driver counted them: those that
/// went to a one-hour cache and those a dearer price applies to, beside the rest.
#[test]
fn tokens_are_priced_as_their_driver_counted_them() {
    #[derive(Default)]
    struct Asked(Mutex<Vec<(String, Tokens)>>);
    impl Prices for Asked {
        fn quote(&self, model: &str, tokens: &Tokens) -> Result<Quote, Failure> {
            lock(&self.0).push((model.to_owned(), tokens.clone()));
            List.quote(model, tokens)
        }
        fn sheet(&self) -> serde_json::Value {
            List.sheet()
        }
    }
    let asked = Arc::new(Asked::default());
    let (meter, _) = metered(Some(asked.clone()));
    let mut one = charge(&(0, 6, 0, 0, 0, false));
    let written = Tokens {
        kinds: BTreeMap::from([("cache_write".to_owned(), 2.0)]),
        hour: Some(40.0),
        tiered: Some(BTreeMap::from([("cache_write>200".to_owned(), 2.0)])),
    };
    one.models.insert("n".to_owned(), written);
    let models = one.models.clone();
    meter.charged(one);
    let asked: BTreeMap<String, Tokens> = lock(&asked.0).iter().cloned().collect();
    assert_eq!(asked, models);
}

/// REQ-DAEMON-044: what has no price is no money, and is not said to be all that was spent.
#[test]
fn what_has_no_price_is_not_known() {
    let told = |model: &str| {
        let mut one = charge(&(0, 3, 0, 1, 0, false));
        let tokens = one.models.remove("m").unwrap();
        one.models = BTreeMap::from([(model.to_owned(), tokens)]);
        one
    };
    let (meter, sink) = metered(Some(Arc::new(List)));
    meter.charged(told("free"));
    let spent = *lock(&sink.0);
    assert_eq!((spent.cost, spent.counting), (0.0, Counting::Unknown));
    assert_eq!(meter.result("a".into(), Some("t0")).cost, None);

    let (meter, sink) = metered(None);
    meter.charged(told("m"));
    assert_eq!(lock(&sink.0).counting, Counting::Unknown);

    // A list that cannot be read, or says no number, is no reason to spend on.
    for model in ["broken", "odd"] {
        let (meter, sink) = metered(Some(Arc::new(List)));
        meter.charged(told(model));
        meter.charged(told(model));
        assert_eq!(lock(&sink.0).cost, f64::INFINITY);
    }
}

/// How a turn is told to have ended: what it spent by model and by kind, and what that came to.
#[test]
fn a_result_says_what_its_attempt_spent() {
    let (meter, _) = metered(Some(Arc::new(List)));
    meter.charged(charge(&(0, 3, 2, 5, 1, false)));
    let said = meter.result("done".into(), Some("t0"));
    assert_eq!((said.kind.as_str(), said.text.as_str()), ("result", "done"));
    assert_eq!(
        serde_json::Value::Object(said.tokens),
        json!({"m": 8, "n": 7})
    );
    assert_eq!(
        serde_json::Value::Object(said.spent),
        json!({"input": 10.0, "output": 5.0})
    );
    assert_eq!(said.cost, Some(7.0));
    assert!(meter.result("cut".into(), None).tokens.is_empty());
    meter.unknown("t0");
    assert_eq!(meter.result("lost".into(), Some("t0")).cost, None);
}

/// What an attempt came to is said as a person reads it: whole, with a `+` where some of it has no
/// price or was not counted, `$?` where the list cannot be read, and not at all where nothing of it
/// could be priced.
#[test]
fn a_result_says_what_was_paid_as_a_person_reads_it() {
    let told = |spent: &[(&str, f64)], counting| {
        let of = |some: f64| Tokens {
            kinds: BTreeMap::from([("output".to_owned(), some)]),
            ..Tokens::default()
        };
        let models = spent
            .iter()
            .map(|(model, some)| ((*model).to_owned(), of(*some)));
        let charge = Charge {
            models: models.collect(),
            counting,
            ..charge(&(0, 0, 0, 0, 0, false))
        };
        let (meter, _) = metered(Some(Arc::new(List)));
        meter.charged(charge);
        let said = meter.result("done".into(), Some("t0"));
        (said.cost, said.money)
    };
    // What the Python daemon says of the same dollars.
    let table = [
        (0.000_04, "$0.0000"),
        (0.0042, "$0.0042"),
        (0.00995, "$0.0100"),
        (0.01, "$0.01"),
        (0.12, "$0.12"),
        (0.125, "$0.12"),
        (0.375, "$0.38"),
        (99.994, "$99.99"),
        (99.999, "$100.00"),
        (100.0, "$100"),
        (100.5, "$100"),
        (101.5, "$102"),
        (1_234_567.4, "$1,234,567"),
    ];
    for (dollars, said) in table {
        let whole = told(&[("m", dollars)], Told::Exact);
        assert_eq!(whole, (Some(dollars), said.to_owned()));
        for (spent, counting) in [
            (&[("m", dollars), ("free", 3.0)][..], Told::Exact),
            (&[("m", dollars)], Told::Unknown),
        ] {
            assert_eq!(told(spent, counting), (None, format!("{said}+")));
        }
    }
    let none = (None, String::new());
    assert_eq!(told(&[("free", 3.0)], Told::Exact), none);
    assert_eq!(told(&[("m", 0.0)], Told::Exact), none);
    assert_eq!(told(&[], Told::Exact), none);
    for unread in ["broken", "odd"] {
        let said = told(&[("m", 3.0), (unread, 3.0)], Told::Exact);
        assert_eq!(said, (None, "$?".to_owned()));
    }
    let (meter, _) = metered(None);
    meter.charged(charge(&(0, 3, 0, 1, 0, false)));
    assert_eq!(meter.result("done".into(), Some("t0")).money, "");
}

/// A sink slow to take what costs anything.
struct Slow {
    entered: std::sync::mpsc::SyncSender<()>,
    leaves: Mutex<std::sync::mpsc::Receiver<()>>,
    took: Mutex<Vec<f64>>,
}

impl crate::seam::money::UsageSink for Slow {
    fn add(&self, more: Usage) {
        if more.cost > 0.0 {
            self.entered.send(()).unwrap();
            lock(&self.leaves).recv().unwrap();
        }
        lock(&self.took).push(more.cost);
    }
}

/// REQ-DAEMON-044: a turn is over only once what was charged to it has reached its books, so that
/// a run closes them with all it spent.
#[test]
fn a_turn_ends_after_the_charges_on_their_way_to_its_sink() {
    let (entered, enters) = std::sync::mpsc::sync_channel(1);
    let (leave, leaves) = std::sync::mpsc::sync_channel(1);
    let sink = Arc::new(Slow {
        entered,
        leaves: Mutex::new(leaves),
        took: Mutex::default(),
    });
    let meter = Meter::new(FakeClock::new(false), Some(Arc::new(List)));
    meter.begin(sink.clone(), Limits::default());
    meter.opens("t0");
    std::thread::scope(|all| {
        all.spawn(|| meter.charged(charge(&(0, 3, 0, 0, 0, false))));
        enters.recv().unwrap();
        let ends = all.spawn(|| meter.ends());
        // One that does not wait for the charge has long ended by then.
        std::thread::sleep(Duration::from_millis(200));
        let waited = !ends.is_finished();
        // Let go of before anything is asserted: the charge would be waited for for ever.
        leave.send(()).unwrap();
        ends.join().unwrap().unwrap();
        assert!(waited);
        // Its time, last of all.
        assert_eq!(*lock(&sink.took), [3.0, 0.0]);
    });
}
