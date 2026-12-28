//! Turns balanced over a day whose accounts are limited for hours, held to the Python daemon's.

use super::*;

/// A day of turns over three accounts, each out of its limit for hours of it, picked by every
/// strategy as the Python daemon picks them, whatever is meanwhile done to the time of day: the
/// clock set back and forward, summer time begun and ended, the machine asleep over a reset.
#[test]
fn a_day_of_limits_is_balanced_by_no_time_of_day() {
    const HOUR: u64 = 3600;
    let days: Value =
        serde_json::from_str(include_str!("../../../tests/tables/nous_day.json")).unwrap();
    // 2027-03-28 at 01:59:59 UTC and an hour on, a year on, the evening before, and 1970.
    let times = [
        1_806_199_199,
        1_806_202_800,
        1_837_735_200,
        1_806_174_000,
        0,
    ];
    for row in days.as_array().unwrap() {
        let clock = FakeClock::new(true);
        let reading = reading(row, &clock);
        let mut conversations: [Picked; 3] = Default::default();
        for (at, turn) in row["turns"].as_array().unwrap().iter().enumerate() {
            let whole = |at: usize| turn[at].as_u64().unwrap();
            clock.passes(Duration::from_secs(whole(0)));
            clock.sets(std::time::UNIX_EPOCH + Duration::from_secs(times[at % times.len()]));
            let picked = &mut conversations[whole(1) as usize];
            if turn[2] == true {
                *picked = Picked::default();
            }
            let said = format!(
                "{} turn {at} in hour {}",
                row["how"],
                clock.passed().as_secs() / HOUR
            );
            let mut walk = reading.carries("day", picked, None).unwrap();
            let goes = turn[3].as_array().unwrap();
            let mut step = walk.next(None, false);
            for go in goes {
                if let Step::Wait(lasting) = step {
                    assert_eq!(lasting, Duration::from_secs(30), "{said}");
                    clock.passes(lasting);
                    step = walk.next(None, false);
                }
                let Step::Take(route) = &step else {
                    panic!("{said}: {step:?} for {go}")
                };
                assert_eq!(route.nous, go[0], "{said}");
                clock.passes(Duration::from_secs(go[1].as_u64().unwrap()));
                walk.spent(go[2].as_u64().unwrap());
                if go[3] == true {
                    walk.landed();
                    break;
                }
                step = walk.next(Some("throttled"), false);
            }
            if goes.last().unwrap()[3] == false {
                assert!(matches!(step, Step::Spent), "{said}: {step:?}");
            }
        }
    }
}
