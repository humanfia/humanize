//! An epic admitted ahead of its start, while whoever is to start it still checks it.

use std::sync::{Arc, Mutex};

use serde_json::{Map, Value};
use tokio::sync::oneshot;

use super::admission::Admission;
use crate::seam::Failure;
use crate::session::lock;

type Admitted = Result<Admission, Failure>;

struct One {
    said: Map<String, Value>,
    admitted: oneshot::Receiver<Admitted>,
    /// Whoever admits it goes on until this is let go of.
    _wanted: oneshot::Sender<()>,
    own: Arc<()>,
}

/// The one epic that may be, by what its start is to say.
#[derive(Default)]
pub struct Readied(Mutex<Option<One>>);

/// Lets go of what is kept, where that is still what this kept.
struct Keeping<'a>(&'a Readied, Arc<()>);

impl Drop for Keeping<'_> {
    fn drop(&mut self) {
        let mut kept = lock(&self.0.0);
        let own = kept.take_if(|one| Arc::ptr_eq(&one.own, &self.1));
        drop(kept);
        drop(own);
    }
}

impl Readied {
    /// Admits an epic, and keeps it until a start takes it. Dropped before that, this lets go of
    /// all that was started for it.
    pub async fn keeps(
        &self,
        said: Map<String, Value>,
        admits: impl Future<Output = Admitted> + Send,
    ) {
        let (gives, admitted) = oneshot::channel();
        let (wanted, left) = oneshot::channel::<()>();
        let keeping = Keeping(self, Arc::default());
        let one = One {
            said,
            admitted,
            _wanted: wanted,
            own: keeping.1.clone(),
        };
        let before = lock(&self.0).replace(one);
        drop(before);
        let _ = gives.send(admits.await);
        let _ = left.await;
    }

    /// What came of admitting the epic a start is of, waited for: None where none was, or that was
    /// given up.
    pub async fn takes(&self, said: &Map<String, Value>) -> Option<Admitted> {
        let one = lock(&self.0).take_if(|one| one.said == *said)?;
        one.admitted.await.ok()
    }
}

#[cfg(test)]
mod tests {
    use std::future::poll_fn;
    use std::pin::Pin;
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
        Err(Failure::new("Refused", why))
    }

    /// What a start took, by the message of its refusal.
    async fn taken(readied: &Readied, task: &str) -> Option<String> {
        let admitted = readied.takes(&said(task)).await?;
        Some(admitted.err().unwrap().message)
    }

    /// One admitted ahead is for the start that says the same, and for that alone.
    #[tokio::test]
    async fn what_was_readied_is_taken_once_by_its_own_start() {
        let readied = Readied::default();
        let ((), ()) = tokio::join!(readied.keeps(said("a"), refuses("why")), async {
            assert_eq!(taken(&readied, "b").await, None);
            assert_eq!(taken(&readied, "a").await.unwrap(), "why");
            assert_eq!(taken(&readied, "a").await, None);
        });
    }

    /// Given up, it is gone, and a later one is left as it is; and whoever waits for one given up
    /// is told that there is none.
    #[tokio::test]
    async fn what_is_given_up_is_let_go_of() {
        let readied = Readied::default();
        let mut first = Box::pin(readied.keeps(said("a"), refuses("first")));
        assert!(waits(first.as_mut()).await);
        let mut second = Box::pin(readied.keeps(said("a"), refuses("second")));
        assert!(waits(second.as_mut()).await);
        drop(first);
        let took = {
            let mut takes = Box::pin(taken(&readied, "a"));
            assert!(waits(takes.as_mut()).await);
            drop(second);
            takes.await
        };
        assert_eq!(took, None);
    }
}
