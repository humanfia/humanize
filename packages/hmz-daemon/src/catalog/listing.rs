//! What a catalogue lists: a directory whose `hmz.toml` is of the type `flowverse`, and under the
//! directory it names, one ref to a flow for each flow it lists, by its id. It is read to be looked
//! at: nothing it names is fetched or run here.

use std::path::{Path, PathBuf};

use super::manifest::{Manifest, read as manifest};
use super::scan::{Skipped, scan};

/// One flow a catalogue lists.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Listed {
    pub id: String,
    pub description: String,
}

/// What a catalogue at a directory lists, in the order of their directories, and what of it cannot
/// be read, by its path within the catalogue; or why it is no catalogue.
pub fn read(
    at: &Path,
) -> impl FnOnce() -> Result<(Vec<Listed>, Vec<Skipped>), String> + Send + 'static {
    let at = at.to_owned();
    move || listed(&at)
}

fn listed(at: &Path) -> Result<(Vec<Listed>, Vec<Skipped>), String> {
    let flows = match manifest(at)? {
        Manifest::Flowverse(one) => one.flows,
        other => {
            return Err(format!(
                "its hmz.toml is a {}, not a catalogue",
                other.kind()
            ));
        }
    };
    let under: PathBuf = at.join(&flows);
    let root = at.canonicalize().map_err(|why| why.to_string())?;
    let within = under
        .canonicalize()
        .ok()
        .filter(|one| one.starts_with(&root));
    let Some(under) = within else {
        return Err(format!("the directory {flows} it names is not in it"));
    };
    let (found, skipped) = scan(&under, &["ref"], &["flow"]);
    let shown = |one: &Path| {
        let within = one.strip_prefix(&root).unwrap_or(one);
        within.to_path_buf()
    };
    let mut skipped: Vec<Skipped> = skipped
        .into_iter()
        .map(|one| Skipped::new(&shown(&one.at), one.why))
        .collect();
    let mut flows = Vec::new();
    for one in found {
        match one.manifest {
            Manifest::Ref(to) if to.of == "flow" && !to.id.is_empty() => flows.push(Listed {
                id: to.id,
                description: to.description,
            }),
            other => skipped.push(Skipped::new(
                &shown(&one.at),
                format!("a {} is no flow a catalogue lists", other.kind()),
            )),
        }
    }
    Ok((flows, skipped))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn a_catalogue_lists_its_refs_to_flows_and_passes_over_the_rest() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path();
        fs::write(
            at.join("hmz.toml"),
            "format = \"0\"\ntype = \"flowverse\"\nname = \"c\"\nflows = \"verse\"\n",
        )
        .unwrap();
        let entry = |name: &str, text: &str| {
            fs::create_dir_all(at.join("verse").join(name)).unwrap();
            fs::write(at.join("verse").join(name).join("hmz.toml"), text).unwrap();
        };
        entry(
            "goal",
            "format = \"0\"\ntype = \"ref\"\n[ref]\nof = \"flow\"\n\
             id = \"github.com/humanfia/basic-flows/goal\"\ndescription = \"Works to a goal\"\n",
        );
        entry(
            "broken",
            "format = \"0\"\ntype = \"ref\"\n[ref]\nof = \"flow\"\nid = \"goal\"\n",
        );
        let (flows, skipped) = read(at)().unwrap();
        assert_eq!(
            flows,
            [Listed {
                id: "github.com/humanfia/basic-flows/goal".to_owned(),
                description: "Works to a goal".to_owned(),
            }]
        );
        assert_eq!(skipped.len(), 1, "{skipped:?}");
        assert_eq!(skipped[0].at, Path::new("verse/broken"));
        fs::write(at.join("hmz.toml"), "format = \"0\"\ntype = \"ref\"\n").unwrap();
        assert!(read(at)().is_err());
    }
}
