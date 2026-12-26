//! The writes a device made with an `idem`, each carried out once.

use std::collections::HashMap;
use std::sync::Mutex;
use std::time::Duration;

use tokio::sync::watch;
use tokio::time::Instant;
use tokio_util::sync::CancellationToken;

use super::lock;
use crate::rpc::{RpcError, RpcResult};

/// How long an answer is kept, and how many of one device's are.
const KEPT: Duration = Duration::from_secs(600);
const KEPT_MOST: usize = 1024;

type Outcome = watch::Receiver<Option<RpcResult>>;

/// The answers of the writes that carried `idem`, by device.
#[derive(Default)]
pub struct Idems(Mutex<HashMap<String, Vec<Kept>>>);

struct Kept {
    key: String,
    method: String,
    at: Instant,
    outcome: Outcome,
}

fn is_given_up(said: &RpcResult) -> bool {
    said.as_ref()
        .is_err_and(|why| why.code == RpcError::cancelled().code)
}

impl Kept {
    /// Whether it is past being asked for again: never while the write still goes.
    fn is_over(&self) -> bool {
        self.at.elapsed() > KEPT && self.outcome.borrow().is_some()
    }
}

impl Idems {
    /// Carries a write out once per device and key; each repeat is answered as the first was,
    /// waiting for it where it is still going. `cancelled` gives a repeat up, never the write. One
    /// that was given up itself was not carried out: a repeat of it is what does.
    pub async fn once(
        &self,
        device: &str,
        key: &str,
        method: &str,
        cancelled: &CancellationToken,
        doing: impl Future<Output = RpcResult>,
    ) -> RpcResult {
        loop {
            let (settles, mut outcome) = {
                let mut kept = lock(&self.0);
                let kept = kept.entry(device.to_owned()).or_default();
                kept.retain(|one| !one.is_over());
                if let Some(one) = kept.iter().find(|one| one.key == key) {
                    if one.method != method {
                        let why = "That idem key was used for another method.";
                        return Err(RpcError::conflict(why));
                    }
                    (None, one.outcome.clone())
                } else {
                    let (settles, outcome) = watch::channel(None);
                    kept.push(Kept {
                        key: key.to_owned(),
                        method: method.to_owned(),
                        at: Instant::now(),
                        outcome: outcome.clone(),
                    });
                    if kept.len() > KEPT_MOST {
                        // The oldest one answered: a write still going is kept to its answer.
                        let oldest = kept.iter().position(|one| one.outcome.borrow().is_some());
                        if let Some(oldest) = oldest {
                            kept.remove(oldest);
                        }
                    }
                    (Some(settles), outcome)
                }
            };
            if let Some(settles) = settles {
                let said = doing.await;
                if is_given_up(&said)
                    && let Some(kept) = lock(&self.0).get_mut(device)
                {
                    kept.retain(|one| one.key != key);
                }
                let _ = settles.send(Some(said.clone()));
                return said;
            }
            tokio::select! {
                biased;
                said = outcome.wait_for(Option::is_some) => match said {
                    Ok(said) if said.as_ref().is_some_and(is_given_up) => {}
                    Ok(said) => return said.clone().expect("waited for"),
                    Err(_) => return Err(RpcError::internal("the first call of it was given up")),
                },
                () = cancelled.cancelled() => return Err(RpcError::cancelled()),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use std::cell::Cell;

    use proptest::prelude::*;
    use serde_json::json;

    use super::*;

    async fn after(seconds: u64) {
        tokio::time::advance(Duration::from_secs(seconds)).await;
    }

    /// REQ-DAEMON-003: an answer is kept 600 seconds and no longer, and a write that takes
    /// longer than that is not carried out beside itself.
    #[tokio::test(start_paused = true)]
    async fn an_answer_is_kept_for_ten_minutes() {
        let (idems, count) = (Idems::default(), Cell::new(0));
        let never = CancellationToken::new();
        let writes = |lasting: u64| {
            let (idems, count, never) = (&idems, &count, &never);
            async move {
                let doing = async {
                    count.set(count.get() + 1);
                    let count = count.get();
                    tokio::time::sleep(Duration::from_secs(lasting)).await;
                    Ok(json!(count))
                };
                idems
                    .once("phone", "k", "secrets.rotate", never, doing)
                    .await
            }
        };
        assert_eq!(writes(0).await, Ok(json!(1)));
        after(600).await;
        assert_eq!(writes(0).await, Ok(json!(1)));
        after(1).await;
        assert_eq!(writes(1000).await, Ok(json!(2)));
        after(1).await;
        let (first, second) = tokio::join!(writes(1000), async {
            tokio::time::sleep(Duration::from_secs(700)).await;
            writes(0).await
        });
        assert_eq!((first, second), (Ok(json!(3)), Ok(json!(3))));
    }

    /// REQ-DAEMON-003, REQ-DAEMON-022: a write given up was not carried out, so that whoever asks
    /// for it again, or waited for it, has it carried out; and that answer is kept.
    #[tokio::test(start_paused = true)]
    async fn one_given_up_is_carried_out_when_asked_for_again() {
        let (idems, never) = (Idems::default(), CancellationToken::new());
        let writes = |lasting: u64, said: RpcResult| {
            let doing = async move {
                tokio::time::sleep(Duration::from_secs(lasting)).await;
                said
            };
            idems.once("phone", "k", "m", &never, doing)
        };
        let (first, waited) = tokio::join!(writes(9, Err(RpcError::cancelled())), async {
            tokio::time::sleep(Duration::from_secs(1)).await;
            tokio::join!(writes(1, Ok(json!(1))), writes(1, Ok(json!(1))))
        });
        assert_eq!(first, Err(RpcError::cancelled()));
        assert_eq!(waited, (Ok(json!(1)), Ok(json!(1))));
        assert_eq!(writes(0, Ok(json!(2))).await, Ok(json!(1)));
    }

    /// REQ-DAEMON-003: a refusal is answered again with all it said, its data too.
    #[tokio::test(start_paused = true)]
    async fn a_refusal_is_answered_again_with_its_data() {
        let (idems, never) = (Idems::default(), CancellationToken::new());
        let refused = Err(RpcError::with_data(409, "It is held.", json!({"by": 1})));
        for said in [refused.clone(), Ok(json!("carried out again"))] {
            let doing = async { said };
            assert_eq!(idems.once("a", "k", "m", &never, doing).await, refused);
        }
    }

    /// REQ-DAEMON-003: a write cut short may have been carried out: a repeat of it, whether it
    /// waited already or comes later, is answered -32603, and does not wait for ever.
    #[tokio::test(start_paused = true)]
    async fn a_write_cut_short_is_not_waited_for() {
        let (idems, never) = (Idems::default(), CancellationToken::new());
        let quick = Duration::from_secs(1);
        let first = idems.once("a", "k", "m", &never, std::future::pending());
        let again = || {
            let doing = async { Ok(json!("carried out again")) };
            tokio::time::timeout(
                Duration::from_secs(9),
                idems.once("a", "k", "m", &never, doing),
            )
        };
        let (first, waited) = tokio::join!(tokio::time::timeout(quick, first), again());
        assert!(first.is_err(), "it was not cut short");
        for said in [waited, again().await] {
            assert_eq!(said.expect("it waits").unwrap_err().code, -32603);
        }
    }

    #[tokio::test(start_paused = true)]
    async fn no_more_than_so_many_answers_are_kept() {
        let (idems, never) = (Idems::default(), CancellationToken::new());
        for key in 0..=KEPT_MOST {
            let doing = async { Ok(json!(key)) };
            let key = key.to_string();
            idems.once("a", &key, "m", &never, doing).await.unwrap();
        }
        let again = async |key: &str| {
            idems
                .once("a", key, "m", &never, async { Ok(json!("new")) })
                .await
        };
        assert_eq!(again("1").await, Ok(json!(1)));
        assert_eq!(again("0").await, Ok(json!("new")));
    }

    proptest! {
        #![proptest_config(ProptestConfig { cases: 256, failure_persistence: None, ..Default::default() })]

        /// INV-DAEMON-003: of the writes one device makes of one method under one key, at most
        /// one within the window is carried out, and each is answered as that one was, refusals
        /// alike; what other devices, methods and keys do is their own.
        #[test]
        fn inv_daemon_003_a_write_is_carried_out_once(
            calls in prop::collection::vec((0..2_u8, 0..3_u8, 0..2_u8, 0..400_u64, any::<bool>()), 1..40),
        ) {
            let threads = tokio::runtime::Builder::new_current_thread()
                .enable_all().start_paused(true).build().unwrap();
            threads.block_on(async {
                let (idems, never) = (Idems::default(), CancellationToken::new());
                // By device and key: the method, the answer and when it was carried out.
                let mut model: HashMap<(u8, u8), (u8, RpcResult, u64)> = HashMap::new();
                let mut now = 0;
                for (nth, (device, key, method, gap, refused)) in calls.into_iter().enumerate() {
                    after(gap).await;
                    now += gap;
                    let mine = if refused {
                        Err(RpcError::conflict(nth.to_string()))
                    } else {
                        Ok(json!({"nth": nth}))
                    };
                    let mut did = false;
                    let doing = async { did = true; mine.clone() };
                    let said = idems.once(
                        &device.to_string(), &key.to_string(), &method.to_string(), &never, doing,
                    ).await;
                    let kept = model.get(&(device, key)).filter(|one| now - one.2 <= 600);
                    let (first, wanted) = match kept {
                        Some(one) if one.0 == method => (false, one.1.clone()),
                        Some(_) => {
                            let why = "That idem key was used for another method.";
                            (false, Err(RpcError::conflict(why)))
                        }
                        None => {
                            model.insert((device, key), (method, mine.clone(), now));
                            (true, mine)
                        }
                    };
                    prop_assert_eq!(did, first);
                    prop_assert_eq!(said, wanted);
                }
                Ok(())
            })?;
        }
    }
}
