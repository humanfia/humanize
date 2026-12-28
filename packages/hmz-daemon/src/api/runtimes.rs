//! `runtimes.*`: `machines.*` under its earlier name.

methods! {
    "runtimes.list" => super::machines::list,
    "runtimes.drivers" => super::machines::drivers,
    "runtimes.set" => super::machines::set,
    "runtimes.remove" => super::machines::remove,
    "runtimes.check" => super::machines::check,
    "runtimes.discover" => super::machines::discover,
}
