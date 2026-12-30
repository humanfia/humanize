//! What a run that picks an epic up may still spend, over what the line of it spent.

use std::path::Path;

use crate::wire::harness::Strictness;

use super::{Spent, name_of};
use crate::run::figures::general;
use crate::seam::Failure;
use crate::seam::money::{Budget, Cap, Counting, spelled};

impl Cap {
    /// What a run going on from an epic may spend: its cost cap is its line's, so what the line
    /// spent before it counts against it, once. Its other limits are its own.
    pub fn over(
        &self,
        spent: Option<Spent>,
        certified: bool,
        found: &Path,
    ) -> Result<Budget, Failure> {
        let mut left = self.budget;
        let Some(cost) = left.cost.as_mut().filter(|one| one.most.is_finite()) else {
            return Ok(left);
        };
        let (own, most) = (name_of(found), general(cost.most));
        let because = |why: String| {
            Err(Failure::refused(
                409,
                format!("{own} cannot be resumed: {why}"),
            ))
        };
        let Some(spent) = spent else {
            return because(format!(
                "what its line spent cannot be counted, so cost={most} cannot hold what it goes \
                 on to spend; resume it with budget.cost=inf"
            ));
        };
        if self.level != Strictness::Off && !certified {
            return because(format!(
                "its line was counted under an older rule than Humanize counts spend by now, so \
                 cost={most} cannot hold it; resume it with budget.cost=inf"
            ));
        }
        if self.level == Strictness::Exact && spent.counting != Counting::Exact {
            return because(format!(
                "some of what its line spent is accounted rather than exact, which strict cost \
                 caps that take only what is exact cannot hold under cost={most}; resume it with \
                 budget.cost=inf, or with strict_cost_caps = \"accounted\""
            ));
        }
        if spent.cost >= cost.most {
            return because(format!(
                "its line has spent {} of cost={most} already; raise budget.cost to go on",
                spelled(spent.cost, true)
            ));
        }
        cost.most -= spent.cost;
        Ok(left)
    }
}
