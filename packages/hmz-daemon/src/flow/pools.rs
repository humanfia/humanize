//! The pools of an epic: environments brought up as a flow acquires them, as many at once as
//! their caps let there be.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, Weak};

use crate::wire::flow::{Amounts, EnvHandle, EnvRole, ErrorKind, PoolHandle, PoolRole};
use crate::wire::pyjson::quoted;
use async_trait::async_trait;
use tokio::sync::{Notify, oneshot};

use super::epic::Epic;
use super::failing::failure;
use super::held::{Place, View};
use super::letting::Handed;
use super::mixins;
use super::opening::is_of_the_machine;
use super::roles::{meets, serves};
use super::tree::{Call, Releasable};
use crate::seam::Failure;
use crate::seam::env::EnvDriver;
use crate::session::lock;

/// One pool of the epic, whichever calls draw on it.
pub struct Pool {
    /// The role it was given for: its totals hold every call.
    pub role: PoolRole,
    /// The machine it is on, as `-e` spells it: where nobody gave it one, those there are, in the
    /// order each acquire tries them.
    on: Vec<String>,
    held: Mutex<Amounts>,
    roomier: Notify,
}

/// A pool as one call has it.
pub struct PoolView {
    pub pool: Arc<Pool>,
    pub role: PoolRole,
    pub call: Arc<Call>,
}

/// What was counted against a pool's caps, until let go of.
struct Share {
    pool: Arc<Pool>,
    asked: Amounts,
}

fn sums(held: &mut Amounts, asked: &Amounts, takes: bool) {
    for (held, asked) in [
        (&mut held.cpu_count, asked.cpu_count),
        (&mut held.memory, asked.memory),
        (&mut held.gpu_count, asked.gpu_count),
    ] {
        let (had, asked) = (held.unwrap_or(0), asked.unwrap_or(0));
        *held = Some(if takes {
            had.saturating_add(asked)
        } else {
            had.saturating_sub(asked)
        });
    }
}

impl Drop for Share {
    fn drop(&mut self) {
        sums(&mut lock(&self.pool.held), &self.asked, false);
        self.pool.roomier.notify_waiters();
    }
}

impl Pool {
    pub fn new(role: PoolRole, on: Vec<String>) -> Arc<Self> {
        Arc::new(Self {
            role,
            on,
            held: Mutex::default(),
            roomier: Notify::new(),
        })
    }

    fn has_room(&self, held: &Amounts, asked: &Amounts) -> bool {
        let total = self.role.total.clone().unwrap_or_default();
        let holds = |held: Option<u64>, asked: Option<u64>, total: Option<u64>| {
            let after = held.unwrap_or(0).saturating_add(asked.unwrap_or(0));
            total.is_none_or(|total| after <= total)
        };
        holds(held.cpu_count, asked.cpu_count, total.cpu_count)
            && holds(held.memory, asked.memory, total.memory)
            && holds(held.gpu_count, asked.gpu_count, total.gpu_count)
    }

    /// Waits until the caps hold with what is asked for, and counts it.
    async fn takes(self: &Arc<Self>, asked: Amounts) -> Share {
        loop {
            let roomier = self.roomier.notified();
            tokio::pin!(roomier);
            roomier.as_mut().enable();
            {
                let mut held = lock(&self.held);
                if self.has_room(&held, &asked) {
                    sums(&mut held, &asked, true);
                    drop(held);
                    let pool = self.clone();
                    return Share { pool, asked };
                }
            }
            roomier.await;
        }
    }
}

fn least(one: Option<u64>, other: Option<u64>) -> Option<u64> {
    match (one, other) {
        (Some(one), Some(other)) => Some(one.min(other)),
        (one, other) => one.or(other),
    }
}

impl PoolView {
    pub fn new(pool: Arc<Pool>, role: PoolRole, call: &Arc<Call>) -> Self {
        let call = call.clone();
        Self { pool, role, call }
    }

    /// The caps on everything held at once: the role's, held to the pool's own.
    fn total(&self) -> Amounts {
        let own = self.role.total.clone().unwrap_or_default();
        let whole = self.pool.role.total.clone().unwrap_or_default();
        Amounts {
            cpu_count: least(own.cpu_count, whole.cpu_count),
            memory: least(own.memory, whole.memory),
            gpu_count: least(own.gpu_count, whole.gpu_count),
            gpu_memory: None,
        }
    }

    pub fn handle(&self, id: String) -> PoolHandle {
        PoolHandle {
            pool: id,
            role: self.role.name.clone(),
            capabilities: mixins::declared(&self.role.env.capabilities)
                .into_iter()
                .collect(),
            max: self.role.max.clone().unwrap_or_default(),
            total: self.total(),
        }
    }

    /// What one acquire asks for, each amount left out being the least the role has.
    fn asks(&self, asked: &Amounts) -> Result<Amounts, Failure> {
        let role = &self.role.name;
        let floor = self.role.env.amounts.clone().unwrap_or_default();
        let most = self.role.max.clone().unwrap_or_default();
        let total = self.total();
        let amount = |asked: Option<u64>, floor, most, total, what| {
            let floor: u64 = Option::unwrap_or(floor, 0);
            let amount = asked.unwrap_or(floor);
            let refused = |why| Err(failure(ErrorKind::ValueError, why));
            if amount < floor {
                return refused(format!(
                    "{role}: {amount} {what} asked for, and each of its environments needs \
                     {floor}"
                ));
            }
            if let Some(most) = Option::filter(most, |most: &u64| amount > *most) {
                return refused(format!(
                    "{role}: {amount} {what} asked for, and one acquire may ask for {most} at \
                     most"
                ));
            }
            if let Some(total) = Option::filter(total, |total: &u64| amount > *total) {
                return refused(format!(
                    "{role}: {amount} {what} asked for, and every environment held at once may \
                     ask for {total} together"
                ));
            }
            Ok(Some(amount))
        };
        Ok(Amounts {
            cpu_count: amount(
                asked.cpu_count,
                floor.cpu_count,
                most.cpu_count,
                total.cpu_count,
                "CPUs",
            )?,
            memory: amount(
                asked.memory,
                floor.memory,
                most.memory,
                total.memory,
                "bytes of memory",
            )?,
            gpu_count: amount(
                asked.gpu_count,
                floor.gpu_count,
                most.gpu_count,
                total.gpu_count,
                "GPUs",
            )?,
            gpu_memory: amount(
                asked.gpu_memory,
                floor.gpu_memory,
                most.gpu_memory,
                None,
                "bytes of memory per GPU",
            )?,
        })
    }
}

/// One environment acquired: its scratch directory, the machine brought up for it, and its share
/// of the pool.
struct Lease {
    me: Weak<Self>,
    epic: Weak<Epic>,
    call: Arc<Call>,
    root: Arc<dyn EnvDriver>,
    scratch: String,
    place: Arc<Place>,
    released: AtomicBool,
    share: Mutex<Option<Share>>,
}

#[async_trait]
impl Releasable for Lease {
    async fn release(&self) -> Result<(), Failure> {
        if self.released.swap(true, Ordering::SeqCst) {
            return Ok(());
        }
        self.place.gone();
        if let Some(epic) = self.epic.upgrade() {
            lock(&epic.held).drops(&self.place);
            epic.changed();
        }
        if let Some(me) = self.me.upgrade() {
            let me: Arc<dyn Releasable> = me;
            self.call.drops(&me);
        }
        let destroyed = self.root.destroy_scratch(&self.scratch).await;
        self.root.close().await;
        lock(&self.share).take();
        destroyed
    }
}

/// A machine, and the scratch directory on it.
type Made = (Arc<dyn EnvDriver>, Arc<dyn EnvDriver>);

/// Refuses to go on for an acquire that was given up, or whose call has ended.
type Wanted<'a> = &'a (dyn Fn() -> Result<(), Failure> + Send + Sync);

/// Why there is no scratch directory on a machine, and whether there may be one on another.
struct Unmade {
    why: Box<Failure>,
    elsewhere: bool,
}

impl Epic {
    /// Brings an environment up once the caps hold with it.
    pub async fn acquires(&self, view: &PoolView, asked: &Amounts) -> Result<EnvHandle, Failure> {
        view.call.goes_on()?;
        let asked = view.asks(asked)?;
        let share = view.pool.takes(asked.clone()).await;
        view.call.goes_on()?;
        let role = EnvRole {
            amounts: Some(asked),
            ..view.role.env.clone()
        };
        let (tells, told) = oneshot::channel();
        let me = self.own();
        let (name, call) = (view.role.name.clone(), view.call.clone());
        // Given up, what is coming up is brought up all the same: only then is there something to
        // let go of. Nothing more is begun for it.
        self.reaps(async move {
            let wanted = || {
                if tells.is_closed() {
                    return Err(failure(ErrorKind::Cancelled, "Nobody waits for it."));
                }
                call.goes_on()
            };
            let made = me.brings_up(&name, role, &call, share, &wanted).await;
            let _ = tells.send(made.map(|lease| {
                let by: Arc<dyn Releasable> = lease.clone();
                Handed::new(me.clone(), lease, Some(by))
            }));
        });
        let lease = told.await.map_err(|_| {
            failure(
                ErrorKind::InternalError,
                "The environment was not brought up.",
            )
        })??;
        let lease = lease.takes();
        let held: Arc<dyn Releasable> = lease.clone();
        if let Err(why) = view.call.goes_on() {
            self.gives_back(held).await;
            return Err(why);
        }
        if !view.call.holds(held.clone()) {
            self.gives_back(held.clone()).await;
            view.call.goes_on()?;
        }
        lease.place.is_let_go_by(held);
        let (root, at) = (&lease.root, lease.place.driver.workdir());
        let env = View {
            place: lease.place.clone(),
            granted: Arc::new(mixins::declared(&view.role.env.capabilities)),
            role: view.role.name.clone(),
            chain: format!("{}@{}{at}", root.driver(), root.provider()),
        };
        self.lists(&[(env.clone(), true)]);
        Ok(self.hands_env(&env, &view.call))
    }

    async fn brings_up(
        &self,
        name: &str,
        role: EnvRole,
        call: &Arc<Call>,
        share: Share,
        wanted: Wanted<'_>,
    ) -> Result<Arc<Lease>, Failure> {
        // Its machine may be drawn on by another epic, or by another pool of this one.
        let epic = self.record.get().and_then(|one| one.path().file_name());
        let epic = epic.map(|one| one.to_string_lossy()).unwrap_or_default();
        let scratch = format!("hmz-pool-{name}-{epic}-{}", self.number());
        let asked = (name, call.canonical(), &role, scratch.as_str());
        let (root, driver) = self.made_on(&share.pool.on, asked, wanted).await?;
        Ok(Arc::new_cyclic(|me| Lease {
            me: me.clone(),
            epic: self.me.clone(),
            place: Place::new(self.number(), driver),
            call: call.clone(),
            root,
            scratch,
            released: AtomicBool::new(false),
            share: Mutex::new(Some(share)),
        }))
    }

    /// A machine, and a scratch directory on it: the first of those a pool may be on that holds
    /// what is acquired. Each acquire asks them all itself, and waits for no other.
    async fn made_on(
        &self,
        on: &[String],
        (name, canonical, role, scratch): (&str, &str, &EnvRole, &str),
        wanted: Wanted<'_>,
    ) -> Result<Made, Failure> {
        let mut left = on.iter();
        let mut at = left.next().expect("a pool is on one machine at least");
        let mut refused = Vec::new();
        loop {
            wanted()?;
            let Unmade { mut why, elsewhere } =
                match self.made_at(at, canonical, role, scratch).await {
                    Ok(made) => {
                        if !refused.is_empty() {
                            self.notices(&format!("{}; using {at}", refused.join("; ")));
                        }
                        return Ok(made);
                    }
                    Err(unmade) => unmade,
                };
            if !elsewhere {
                return Err(*why);
            }
            let next = left.next();
            if next.is_some() || !refused.is_empty() {
                refused.push(format!("{at} cannot hold {}: {why}", quoted(name)));
            }
            let Some(next) = next else {
                // Of the last refusal's kind, and naming each that was tried and why.
                if !refused.is_empty() {
                    why.message = refused.join("; ");
                }
                return Err(*why);
            };
            at = next;
        }
    }

    async fn made_at(
        &self,
        at: &str,
        canonical: &str,
        role: &EnvRole,
        scratch: &str,
    ) -> Result<Made, Unmade> {
        let of = |why: Failure| Unmade {
            elsewhere: is_of_the_machine(&why),
            why: Box::new(why),
        };
        let (root, _) = self.opens_for(canonical, at, role).await.map_err(of)?;
        let serves = serves(canonical, role, &*root).and_then(|()| meets(canonical, role, &*root));
        let made = match serves {
            Ok(()) => root.scratch(scratch).await.map_err(of),
            // It lacks what the role needs, which another may have.
            Err(why) => Err(Unmade {
                why: Box::new(why),
                elsewhere: true,
            }),
        };
        match made {
            Ok(driver) => Ok((root, driver)),
            Err(why) => {
                root.close().await;
                Err(why)
            }
        }
    }
}
