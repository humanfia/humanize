//! What is brought where it is not there: by one of this process at a time, for all who wait for it.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Condvar, Mutex, PoisonError};
use std::time::{Duration, Instant};

use crate::catalog::program::wanted;
use crate::session::lock;

/// How long until one that waits looks whether its call was given up.
const LOOKING: Duration = Duration::from_millis(50);

/// How far what goes to a place is on its way.
enum Way<S, E> {
    /// Somebody brings it.
    Under,
    /// Why it was not brought, since when, and what stood then that it is brought by.
    Failed(E, Instant, S),
}

/// What is on its way to each place. `S` is what it is brought by, as it stands: where another is
/// there since, it is brought again at once.
pub struct Joined<S: 'static, E: 'static = String> {
    ways: Mutex<Option<HashMap<PathBuf, Way<S, E>>>>,
    moved: Condvar,
    /// How long why it could not be brought is kept. A call asks several times over.
    again: Duration,
}

impl<S: Clone + PartialEq + Send, E: Clone + From<String> + Send> Joined<S, E> {
    pub const fn new(again: Duration) -> Self {
        Self {
            ways: Mutex::new(None),
            moved: Condvar::new(),
            again,
        }
    }

    /// Answers what `there` finds, once it finds it: brought by `brings`, for as long as that takes,
    /// where it does not. Whoever asked first may give up, and it is brought for the others.
    pub fn on<T>(
        &'static self,
        at: &Path,
        by: &S,
        there: impl Fn() -> Option<T>,
        brings: impl FnOnce() -> Result<(), E> + Send + 'static,
    ) -> Result<T, E> {
        let (mut waited, mut brings) = (false, Some(brings));
        loop {
            if let Some(found) = there() {
                return Ok(found);
            }
            let mut ways = lock(&self.ways);
            let of = ways.get_or_insert_default();
            match of.get(at) {
                Some(Way::Under) => {
                    waited = true;
                    drop(self.moved.wait_timeout(ways, LOOKING));
                    wanted()?;
                }
                Some(Way::Failed(why, since, was))
                    if waited || (since.elapsed() < self.again && was == by) =>
                {
                    return Err(why.clone());
                }
                _ => {
                    let Some(brings) = brings.take() else {
                        return Err(format!("{} is gone again", at.display()).into());
                    };
                    of.insert(at.to_owned(), Way::Under);
                    drop(ways);
                    self.starts(at.to_owned(), by.clone(), brings);
                }
            }
        }
    }

    /// Waits until nobody brings anything to a place any more: whoever does goes on once it is
    /// there, with what follows on it.
    pub fn over(&self, at: &Path) {
        let mut ways = lock(&self.ways);
        while matches!(ways.get_or_insert_default().get(at), Some(Way::Under)) {
            ways = self
                .moved
                .wait(ways)
                .unwrap_or_else(PoisonError::into_inner);
        }
    }

    fn starts(
        &'static self,
        at: PathBuf,
        by: S,
        brings: impl FnOnce() -> Result<(), E> + Send + 'static,
    ) {
        let mut ends = Ends {
            of: self,
            at,
            // Where it goes no further than that.
            how: Some((Err("it was not brought".to_owned().into()), by)),
        };
        std::thread::spawn(move || {
            let how = brings();
            if let Some(ends) = &mut ends.how {
                ends.0 = how;
            }
        });
    }
}

/// Says how it went, once it is over.
struct Ends<S: 'static, E: 'static> {
    of: &'static Joined<S, E>,
    at: PathBuf,
    how: Option<(Result<(), E>, S)>,
}

impl<S, E> Drop for Ends<S, E> {
    fn drop(&mut self) {
        let mut ways = lock(&self.of.ways);
        let all = ways.get_or_insert_default();
        match self.how.take() {
            Some((Err(why), by)) => {
                all.insert(self.at.clone(), Way::Failed(why, Instant::now(), by))
            }
            _ => all.remove(&self.at),
        };
        self.of.moved.notify_all();
    }
}
