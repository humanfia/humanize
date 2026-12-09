//! `coganchor`: the command line, routed to the part of a session it names.

use clap::Parser;
use coganchor::cli::{Attach, Cli, Internal, Mode};

fn main() {
    let cli = Cli::parse();
    if cli.no_ssh_reuse {
        coganchor::transport::road::unshared();
    }
    let status = match cli.mode {
        Mode::Cog(args) => coganchor::cog::main(args),
        Mode::Anchor(args) => coganchor::anchor::main(args),
        Mode::Controller(args) => coganchor::controller::main(args),
        Mode::Attach(Attach::Anchor(args)) => {
            coganchor::node::attach::main(coganchor::node::attach::Kind::Anchor, args)
        }
        Mode::Attach(Attach::Cog(args)) => {
            coganchor::node::attach::main(coganchor::node::attach::Kind::Cog, args)
        }
        Mode::Internal(Internal::Fence(args)) => coganchor::fence::main(args),
        Mode::Internal(Internal::Able(args)) => {
            let asked = coganchor::fence::Sandbox::of(args.sandbox.as_deref());
            println!("{}", coganchor::fence::said(args.policy.as_deref(), asked));
            0
        }
        Mode::Internal(Internal::Tools) => coganchor::callbacks::tools(),
        Mode::Internal(Internal::Hook) => coganchor::callbacks::hook(),
        Mode::Internal(Internal::Cli(args)) => coganchor::callbacks::cli(args),
        Mode::Internal(Internal::Relay(args)) => coganchor::callbacks::relay(&args),
    };
    std::process::exit(status);
}
