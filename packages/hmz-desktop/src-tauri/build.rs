/// The app's commands, each granted to its window by capabilities/default.json: the splash's,
/// and the page's.
const COMMANDS: &[&str] = &[
    "status",
    "retry",
    "keep",
    "notify",
    "file_read",
    "pipe_open",
    "pipe_send",
    "pipe_close",
    "pipe_answer",
];

/// What tauri.conf.json's `frontendDist` builds into the app: the page, and the splash beside it.
const CARRIED: &[&str] = &["../../hmz-web/src/hmz/web/static", "../ui"];

/// What the SDK of a release is given, and this app with it: its version, and the SHA-256 of the
/// archive of its programs for each machine. A checkout has none.
const STATED: &str = "../../hmz-sdk-python/src/hmz/sdk/programs.json";

fn main() {
    println!("cargo:rerun-if-changed={STATED}");
    let stated = std::fs::read_to_string(STATED).unwrap_or_default();
    println!(
        "cargo:rustc-env=PROGRAMS_JSON={}",
        stated.replace(['\r', '\n'], " ")
    );
    // Built in again once the page or the splash changes.
    for dir in CARRIED {
        println!("cargo:rerun-if-changed={dir}");
    }
    let manifest = tauri_build::AppManifest::new().commands(COMMANDS);
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(manifest))
        .expect("failed to run the Tauri build script");
}
