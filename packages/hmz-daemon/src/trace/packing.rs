//! How slices that overlap are laid out in rows, for every document a trace is drawn as.

/// Packs slices into lanes in which each nests inside the one under it, and answers each one's
/// lane and how deep in it it is, both from 0.
///
/// The spans are sorted by start and then by end, latest first, which puts a slice before those
/// inside it. One that overlaps without nesting goes into the next lane that takes it, so two
/// slices of one lane at one depth never overlap.
pub fn stacked(spans: impl IntoIterator<Item = (f64, f64)>) -> Vec<(usize, usize)> {
    let mut lanes: Vec<Vec<f64>> = Vec::new();
    let mut placed = Vec::new();
    for (start, end) in spans {
        let fits = |stack: &mut Vec<f64>| {
            while stack.last().is_some_and(|last| *last <= start) {
                stack.pop();
            }
            stack.last().is_none_or(|last| *last >= end)
        };
        let lane = lanes.iter_mut().position(fits).unwrap_or(lanes.len());
        if lane == lanes.len() {
            lanes.push(Vec::new());
        }
        placed.push((lane, lanes[lane].len()));
        lanes[lane].push(end);
    }
    placed
}

#[cfg(test)]
mod tests {
    use proptest::prelude::*;

    use super::*;

    #[test]
    fn a_slice_nests_in_the_one_open_and_spills_where_it_only_overlaps() {
        let spans = [
            (0.0, 10.0),
            (1.0, 5.0),
            (2.0, 3.0),
            (4.0, 6.0),
            (10.0, 11.0),
        ];
        assert_eq!(stacked(spans), [(0, 0), (0, 1), (0, 2), (1, 0), (0, 0)]);
        assert!(stacked([]).is_empty());
    }

    proptest! {
        #![proptest_config(ProptestConfig::with_cases(256))]

        #[test]
        fn no_two_slices_of_a_lane_at_a_depth_overlap(
            mut spans in proptest::collection::vec((0_u32..50, 0_u32..20), 0..40),
        ) {
            spans.sort_by_key(|(start, long)| (*start, std::cmp::Reverse(start + long)));
            let spans: Vec<_> = spans
                .into_iter()
                .map(|(start, long)| (f64::from(start), f64::from(start + long)))
                .collect();
            let placed = stacked(spans.iter().copied());
            for (at, (span, place)) in spans.iter().zip(&placed).enumerate() {
                for (other, beside) in spans.iter().zip(&placed).skip(at + 1) {
                    prop_assert!(place != beside || other.0 >= span.1, "{span:?} {other:?}");
                }
            }
        }
    }
}
