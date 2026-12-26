//! An epic admitted ahead of its start, while whoever is to start it still checks it.

use std::sync::{Arc, Mutex};

use serde_json::{Map, Value};
use tokio::sync::oneshot;

use super::admission::Admission;
use super::grounds::Grounds;
use super::setting::Settings;
use crate::flow::{Printed, Tree};
use crate::seam::Failure;
use crate::seam::run::EpicSpec;
use crate::session::lock;

/// What an epic was admitted by that may change before its start: the files of its flow, and the
/// settings.
pub struct Stands {
    tree: Tree,
    settings: Value,
}

impl Stands {
    /// As they are now: None where that cannot be told.
    pub async fn of(grounds: &Grounds, spec: &EpicSpec) -> Option<Self> {
        let flow = spec.said.get("flow")?.as_str()?;
        let found = grounds.flows.find(&spec.workspace, flow, None).await.ok()?;
        Some(Self {
            tree: Tree::of(&found.at).await?,
            settings: Settings::read(&grounds.places).held,
        })
    }

    /// Whether they still are so.
    pub async fn stands(&self, grounds: &Grounds) -> bool {
        Settings::read(&grounds.places).held == self.settings && self.tree.stands().await
    }
}

/// What came of admitting it, by what, and what its flow printed meanwhile.
type Admitted = (Option<Stands>, Arc<Printed>, Result<Admission, Failure>);

struct One {
    said: Map<String, Value>,
    admitted: oneshot::Receiver<Admitted>,
    /// Whoever admits it goes on until this is let go of.
    _wanted: oneshot::Sender<()>,
}

/// The one epic that may be, by what its start is to say.
#[derive(Default)]
pub struct Readied(Mutex<Option<(Arc<()>, One)>>);

/// Lets go of what is kept, where no start took it.
struct Keeping<'a, F: Fn()>(&'a Readied, Arc<()>, F);

impl<F: Fn()> Drop for Keeping<'_, F> {
    fn drop(&mut self) {
        let own = lock(&self.0.0).take_if(|one| Arc::ptr_eq(&one.0, &self.1));
        if own.is_some() {
            drop(own);
            self.2();
        }
    }
}

impl Readied {
    /// Admits an epic, and keeps it until a start takes it. Dropped before that, this lets go of
    /// all that was started for it, and calls `given_up`. Where another is kept already, that one
    /// stays, and nothing is done.
    pub async fn keeps(
        &self,
        said: Map<String, Value>,
        admits: impl Future<Output = Admitted> + Send,
        given_up: impl Fn() + Send,
    ) {
        let (gives, admitted) = oneshot::channel();
        let (wanted, left) = oneshot::channel::<()>();
        let own = Arc::new(());
        {
            let mut kept = lock(&self.0);
            if kept.is_some() {
                return;
            }
            let one = One {
                said,
                admitted,
                _wanted: wanted,
            };
            *kept = Some((own.clone(), one));
        }
        let _keeping = Keeping(self, own, given_up);
        let _ = gives.send(admits.await);
        let _ = left.await;
    }

    /// What came of admitting the epic a start is of, waited for: None where none was, or that was
    /// given up.
    pub async fn takes(&self, said: &Map<String, Value>) -> Option<Admitted> {
        let (_, one) = lock(&self.0).take_if(|one| one.1.said == *said)?;
        one.admitted.await.ok()
    }
}

#[cfg(test)]
mod tests {
    use std::future::poll_fn;
    use std::pin::Pin;
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::task::Poll;

    use serde_json::json;

    use super::*;

    fn said(task: &str) -> Map<String, Value> {
        Map::from_iter([("task".to_owned(), json!(task))])
    }

    /// Goes on with something once, and says whether it is not over by that.
    async fn waits(mut one: Pin<&mut impl Future>) -> bool {
        poll_fn(|cx| Poll::Ready(one.as_mut().poll(cx).is_pending())).await
    }

    async fn refuses(why: &str) -> Admitted {
        tokio::task::yield_now().await;
        (None, Arc::default(), Err(Failure::new("Refused", why)))
    }

    /// What a start took, by the message of its refusal.
    async fn taken(readied: &Readied, task: &str) -> Option<String> {
        let admitted = readied.takes(&said(task)).await?;
        Some(admitted.2.err().unwrap().message)
    }

    /// One admitted ahead is for the start that says the same, and for that alone.
    #[tokio::test]
    async fn what_was_readied_is_taken_once_by_its_own_start() {
        let readied = Readied::default();
        let ((), ()) = tokio::join!(
            readied.keeps(said("a"), refuses("why"), || panic!("taken")),
            async {
                assert_eq!(taken(&readied, "b").await, None);
                assert_eq!(taken(&readied, "a").await.unwrap(), "why");
                assert_eq!(taken(&readied, "a").await, None);
            }
        );
    }

    /// One is kept at a time: given up, it is gone, and whoever waits for it is told that there is
    /// none.
    #[tokio::test]
    async fn what_is_given_up_is_let_go_of() {
        let (readied, gone) = (Readied::default(), AtomicBool::new(false));
        let given_up = || gone.store(true, Ordering::SeqCst);
        let mut first = Box::pin(readied.keeps(said("a"), refuses("first"), given_up));
        assert!(waits(first.as_mut()).await);
        readied.keeps(said("b"), refuses("other"), given_up).await;
        assert!(!gone.load(Ordering::SeqCst), "it does nothing");
        assert_eq!(taken(&readied, "b").await, None);
        drop(first);
        assert!(gone.load(Ordering::SeqCst));
        let mut second = Box::pin(readied.keeps(said("a"), refuses("second"), given_up));
        assert!(waits(second.as_mut()).await);
        let mut takes = Box::pin(taken(&readied, "a"));
        assert!(waits(takes.as_mut()).await);
        drop(second);
        assert_eq!(takes.await, None);
    }
}
