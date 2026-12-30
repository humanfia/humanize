//! The way to a place the fence holds -- one of Humanize's stores, or a carve-out: every entry a
//! lookup of its name passes through, each link and each directory a link leads into included,
//! and the first name that is not there. A program that could change one could move the place,
//! or make it where it chose: so the stores' protection holds the way to each store on every
//! backend, wherever it lies and whether or not a grant reaches the store
//! ([`crate::fence::Fence::protection`]), and Seatbelt holds the way to every carve-out at its
//! names ([`crate::fence::seatbelt::rules`]).

use crate::fence::policy::LINKS;

/// One entry on the way to a place: where a lookup reaches it, every link before it followed, and
/// whether it is a symbolic link itself.
#[derive(Clone, Debug)]
pub(crate) struct Step {
    pub(crate) at: String,
    pub(crate) link: bool,
}

/// Every entry on the way to `path`, `path` itself included, each where a lookup of `path` meets
/// it: a name beneath the directory the names before it lead to, a link's target walked name by
/// name, as the kernel walks it, so that the links and directories a link leads through are on
/// the way too. The way ends at the first name that is not there, which is on it as the place a
/// program would make it, or at one that cannot be looked at, or at a link past the most a lookup
/// follows ([`LINKS`]); each entry is listed once, in the order it is met.
pub(crate) fn walk(path: &str) -> Vec<Step> {
    // The names still to walk, the next one last.
    fn names(path: &str) -> impl Iterator<Item = String> + '_ {
        path.split('/')
            .filter(|one| !one.is_empty() && *one != ".")
            .rev()
            .map(str::to_owned)
    }
    let mut todo: Vec<String> = names(path).collect();
    let mut at = String::new();
    let mut way: Vec<Step> = Vec::new();
    let mut followed = 0;
    while let Some(name) = todo.pop() {
        if name == ".." {
            at.truncate(at.rfind('/').unwrap_or(0));
            continue;
        }
        let next = format!("{at}/{name}");
        let link = match std::fs::symlink_metadata(&next) {
            Ok(held) => held.file_type().is_symlink(),
            Err(why) => {
                if why.kind() == std::io::ErrorKind::NotFound
                    && !way.iter().any(|one| one.at == next)
                {
                    way.push(Step {
                        at: next,
                        link: false,
                    });
                }
                break;
            }
        };
        if link {
            followed += 1;
            if followed > LINKS {
                break;
            }
        }
        if !way.iter().any(|one| one.at == next) {
            way.push(Step {
                at: next.clone(),
                link,
            });
        }
        if !link {
            at = next;
            continue;
        }
        let Ok(led) = std::fs::read_link(&next) else {
            break;
        };
        let led = led.to_string_lossy();
        if led.starts_with('/') {
            at.clear();
        }
        todo.extend(names(&led));
    }
    way
}
