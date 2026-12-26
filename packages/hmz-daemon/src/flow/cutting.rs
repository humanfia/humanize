//! Turns under way, stopped once a budget over them is spent, or can no longer be counted, by
//! whichever turn.

use std::sync::{Arc, Mutex};

use hmz_wire::flow::ErrorKind;
use tokio_util::sync::CancellationToken;

use super::budget::{Least, finite, general, out_of};
use super::failing::failure;
use super::tree::Call;
use crate::seam::Failure;
use crate::seam::agent::Limits;
use crate::seam::money::{Budget, Counting, Usage};
use crate::session::lock;

/// Why a turn is stopped.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Why {
    /// What was spent under a finite cost over it cannot be counted, and whether it is the one
    /// that spent that.
    Uncounted { itself: bool },
    /// A hard cost of a call around it is spent.
    Cost,
    /// Hard output tokens of one are.
    OutputTokens,
}

/// One turn, held by every budget over it.
pub struct Bound {
    role: String,
    call: Arc<Call>,
    own: Option<Budget>,
    /// What its driver holds it to.
    limits: Limits,
    /// The least finite cost over it, where that is to stop what cannot be counted.
    cap: Option<f64>,
    cut: CancellationToken,
    state: Mutex<State>,
}

#[derive(Default)]
struct State {
    why: Option<Why>,
    /// What the turn itself spent, and the most dollars that ever were.
    cost: f64,
    peak: f64,
    output_tokens: u64,
}

impl Bound {
    /// `strict` is how well spending is to be known for a finite cost to hold it.
    pub fn new(
        call: &Arc<Call>,
        own: Option<&Budget>,
        role: &str,
        limits: Limits,
        strict: Counting,
    ) -> Arc<Self> {
        let costs = call.around().filter_map(finite);
        let costs = costs.chain(own.and_then(|one| one.cost).map(|one| one.most));
        let cap = costs.fold(f64::INFINITY, f64::min);
        Arc::new(Self {
            role: role.to_owned(),
            call: call.clone(),
            own: own.copied(),
            limits,
            cap: (strict > Counting::Unknown && cap.is_finite()).then_some(cap),
            cut: CancellationToken::new(),
            state: Mutex::default(),
        })
    }

    /// Waits until the turn is to stop.
    pub async fn is_cut(&self) {
        self.cut.cancelled().await;
    }

    /// What the turn fails with, stopped so or never sent.
    pub fn failure(&self) -> Option<Failure> {
        let why = lock(&self.state).why?;
        Some(match why {
            Why::Uncounted { itself: true } => {
                let cost = general(self.cap.unwrap_or(f64::INFINITY));
                let role = &self.role;
                let why = format!(
                    "{role}: what its turn spent cannot be counted, so cost={cost} cannot hold it"
                );
                failure(ErrorKind::CostUnknown, why)
            }
            Why::Uncounted { itself: false } => {
                let why = format!(
                    "{}: stopped, since what was spent under a cost limit over it cannot be \
                     counted",
                    self.role
                );
                failure(ErrorKind::CostUnknown, why)
            }
            Why::Cost => out_of(self.call.canonical(), ErrorKind::CostExceeded),
            Why::OutputTokens => out_of(self.call.canonical(), ErrorKind::OutputTokensExceeded),
        })
    }

    /// Stops it, for the first reason there is.
    fn stops(&self, why: Why) {
        lock(&self.state).why.get_or_insert(why);
        self.cut.cancel();
    }

    /// Which limits of the calls around it that are not graceful are spent, unless a graceful one
    /// has less left: that is the one the turn follows, to its end. What its own driver stops it
    /// for is left to that.
    fn reached(&self) -> Option<Why> {
        let (mut cost, mut tokens) = (Least::none(), Least::none());
        let left = |most: u64, spent: u64| i128::from(most) - i128::from(spent);
        {
            let state = lock(&self.state);
            let (is, limits) = (&*state, &self.limits);
            if !limits.cost_graceful && limits.cost.is_some_and(|most| is.cost >= most)
                || !limits.output_tokens_graceful
                    && limits
                        .output_tokens
                        .is_some_and(|most| is.output_tokens >= most)
            {
                return None;
            }
            let own = self.own.as_ref();
            if let Some(most) = own.and_then(|one| one.cost).filter(|one| one.graceful) {
                cost.meets(most.most - is.peak, false);
            }
            if let Some(most) = own
                .and_then(|one| one.output_tokens)
                .filter(|one| one.graceful)
            {
                tokens.meets(left(most.most, is.output_tokens), false);
            }
        }
        for one in self.call.around() {
            let Some(own) = &one.own else { continue };
            let (peak, wrote) = {
                let live = lock(&one.live);
                (live.peak, live.spent.output_tokens)
            };
            if let Some(most) = own.cost.filter(|one| one.most.is_finite()) {
                cost.meets(most.most - peak, !most.graceful);
            }
            if let Some(most) = own.output_tokens {
                tokens.meets(left(most.most, wrote), !most.graceful);
            }
        }
        if cost.hard && cost.left.is_some_and(|left| left <= 0.0) {
            Some(Why::Cost)
        } else if tokens.hard && tokens.left.is_some_and(|left| left <= 0) {
            Some(Why::OutputTokens)
        } else {
            None
        }
    }

    /// Whether a finite cost is over both.
    fn shares(&self, other: &Self) -> bool {
        let mut all = self.call.around().filter(|one| finite(one).is_some());
        all.any(|one| other.call.around().any(|two| std::ptr::eq(one, two)))
    }
}

/// The turns under way.
///
/// Its lock is held while spending is counted, and while a turn is looked at and held to what may
/// be: a spend landing between the two would stop no turn.
#[derive(Default)]
pub struct Turns(Vec<Arc<Bound>>);

impl Turns {
    /// Holds a turn from here on, or stops it before it is sent where a budget over it is spent,
    /// or what was spent under one cannot be counted, already.
    pub fn holds(&mut self, turn: &Arc<Bound>, strict: Counting) {
        if turn.cap.is_some() && turn.call.uncounted(strict).is_some() {
            turn.stops(Why::Uncounted { itself: false });
        } else if let Some(why) = turn.reached() {
            turn.stops(why);
        } else {
            self.0.push(turn.clone());
        }
    }

    pub fn drops(&mut self, turn: &Arc<Bound>) {
        self.0.retain(|one| !Arc::ptr_eq(one, turn));
    }

    /// Counts what a turn spent, under way or over, in its call and every one around it, and
    /// stops every turn under way that this leaves nothing. Answers why where it cannot be
    /// counted and had to be.
    pub fn spends(&self, turn: &Arc<Bound>, more: Usage, strict: Counting) -> Option<Failure> {
        let worst = turn.call.spends(more);
        {
            let mut state = lock(&turn.state);
            state.cost += more.cost;
            state.peak = state.peak.max(state.cost);
            state.output_tokens += more.output_tokens;
        }
        let mut uncounted = None;
        if turn.cap.is_some() && worst < strict {
            let itself = Why::Uncounted { itself: true };
            lock(&turn.state).why = Some(itself);
            uncounted = turn.failure();
            for one in &self.0 {
                if Arc::ptr_eq(one, turn) {
                    one.stops(itself);
                } else if one.shares(turn) {
                    one.stops(Why::Uncounted { itself: false });
                }
            }
        }
        for one in &self.0 {
            if let Some(why) = one.reached() {
                one.stops(why);
            }
        }
        uncounted
    }
}
