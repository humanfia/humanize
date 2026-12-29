//! What `hmz-connector stdio --route` makes of a route, by the grammar of
//! `protocol/daemon/asyncapi.yaml` and the refusals of `protocol/connector/`.

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::os::unix::net::UnixListener;
use std::process::{Command, Output, Stdio};

use hmz_connector::route::Route;
use tempfile::TempDir;

/// A `PATH` whose `ssh` and `wsl.exe` say what they were run with, an argument a line.
struct Doubles(TempDir);

impl Doubles {
    fn new() -> Self {
        let at = TempDir::new().unwrap();
        for name in ["ssh", "wsl.exe"] {
            let program = at.path().join(name);
            let script = format!(
                "#!/bin/sh\ncd '{}'\nprintf '%s\\n' \"$@\" > said\n[ ! -e ends ] || . ./ends\n",
                at.path().display()
            );
            fs::write(&program, script).unwrap();
            fs::set_permissions(&program, fs::Permissions::from_mode(0o755)).unwrap();
        }
        Self(at)
    }

    fn reaches(&self, route: &str) -> Output {
        let path = format!("{}:/usr/bin:/bin", self.0.path().display());
        Command::new(env!("CARGO_BIN_EXE_hmz-connector"))
            .args(["stdio", "--route", route])
            .env("PATH", path)
            .env("HOME", self.0.path())
            .env("XDG_RUNTIME_DIR", self.0.path())
            .stdin(Stdio::null())
            .output()
            .unwrap()
    }

    /// What was run for the route last reached, if anything was.
    fn run(&self) -> Option<Vec<String>> {
        let at = self.0.path().join("said");
        let said = fs::read_to_string(&at).ok()?;
        fs::remove_file(at).unwrap();
        Some(said.lines().map(str::to_owned).collect())
    }
}

fn refused(said: &Output, code: i32, why: &str) {
    let told = String::from_utf8_lossy(&said.stderr);
    assert_eq!(said.status.code(), Some(code), "{told}");
    assert!(told.contains(why), "{told:?} says no {why:?}");
    assert!(said.stdout.is_empty());
}

/// REQ-CON-002, INV-CON-001: ssh is never run for a destination it would read as an option, or as
/// more than one word, however the route spells it.
#[test]
fn req_con_002_a_destination_ssh_would_misread_is_refused_before_ssh_is_run() {
    let doubles = Doubles::new();
    for route in [
        "ssh://-oProxyCommand=x",
        "ssh://%2DoProxyCommand=x",
        "ssh://%2doProxyCommand%3Dx:22",
        "ssh://@-oProxyCommand=x",
        "ssh://-l@box",
        "ssh://%2Dl@box?identity=id",
        "ssh://a%20b",
        "ssh://a%09b",
        "ssh://me%0A@box",
        "ssh://me%0D@box",
        "ssh://box%00",
        "ssh://box%C2%A0",
    ] {
        let said = doubles.reaches(route);
        refused(&said, 1, &format!("{route} cannot be reached from here."));
        assert_eq!(doubles.run(), None, "{route}");
    }
    assert!(doubles.reaches("ssh://me@-box").status.success());
    assert_eq!(
        doubles.run().unwrap()[7..],
        ["me@-box", "hmz connector stdio"]
    );
}

/// REQ-CON-001: a route's parameters are the ssh options their keywords stand for, in order, and
/// each of its parts is what it says once decoded.
#[test]
fn req_con_001_an_ssh_route_is_read_decoded_and_its_parameters_by_their_keywords() {
    let doubles = Doubles::new();
    let route = "ssh://a%40b@[fe80::1]:2222?identity=~%2F.ssh%2Fid%20two&jump=gw\
                 &option=ProxyCommand%3Dnc%20%25h%20%25p&option=Compression=yes";
    let said = doubles.reaches(route);
    assert!(said.status.success(), "{said:?}");
    let run = doubles.run().unwrap();
    // ssh keeps the first value it is given of an option: what must hold comes before the route's.
    assert_eq!(run[..2], ["-o", "BatchMode=yes"]);
    let told = [
        "-o",
        "IdentityFile=\"~/.ssh/id two\"",
        "-o",
        "ProxyJump=gw",
        "-o",
        "ProxyCommand=nc %h %p",
        "-o",
        "Compression=yes",
        "-p",
        "2222",
        "a@b@fe80::1",
        "hmz connector stdio",
    ];
    assert_eq!(run[7..], told);
}

/// REQ-CON-001: each option means to ssh what the route says, a space in its value or none. What
/// the connector runs is handed to the real `ssh -G`, which says how it read it and reaches nobody.
#[test]
fn req_con_001_ssh_reads_an_option_whose_value_holds_a_space_as_the_route_says_it() {
    let doubles = Doubles::new();
    for (param, read) in [
        ("identity=%2Fa%2Fid%20two", "identityfile /a/id two"),
        (
            "option=identityfile%3D%2Fa%2Fid%20two",
            "identityfile /a/id two",
        ),
        (
            "option=CertificateFile%3D%2Fa%2Fid%20two",
            "certificatefile /a/id two",
        ),
        (
            "option=IdentityAgent%3D%2Fa%2Fan%20agent",
            "identityagent /a/an agent",
        ),
        (
            "option=ControlPath%3D%2Fa%2Fa%20socket",
            "controlpath /a/a socket",
        ),
        (
            "option=RevokedHostKeys%3D%2Fa%2Fno%20more",
            "revokedhostkeys /a/no more",
        ),
        (
            "option=XAuthLocation%3D%2Fan%20x%2Fxauth",
            "xauthlocation /an x/xauth",
        ),
        ("option=User%3Da%20b", "user a b"),
        (
            "option=ProxyCommand%3Dnc%20gw%2022",
            "proxycommand nc gw 22",
        ),
        ("option=SendEnv%3DONE%20TWO", "sendenv TWO"),
        ("option=SetEnv%3DONE%3D%27a%20b%27", "setenv ONE=a b"),
        (
            "option=LocalForward%3D8080%20there%3A80",
            "localforward 8080 [there]:80",
        ),
    ] {
        assert!(
            doubles
                .reaches(&format!("ssh://box?{param}"))
                .status
                .success()
        );
        let run = doubles.run().unwrap();
        let dump = Command::new("ssh")
            .args(["-F", "/dev/null", "-G"])
            .args(&run)
            .output()
            .unwrap();
        let why = String::from_utf8_lossy(&dump.stderr);
        assert!(dump.status.success(), "{param}: {why}");
        let dump = String::from_utf8(dump.stdout).unwrap();
        assert!(dump.lines().any(|line| line == read), "{param}: {dump}");
    }
}

/// REQ-CON-001: the distribution of a `wsl` route and the socket of a `unix` one are decoded.
#[test]
fn req_con_001_a_distribution_and_a_socket_are_named_decoded() {
    let doubles = Doubles::new();
    assert!(doubles.reaches("wsl:My%20Linux").status.success());
    assert_eq!(doubles.run().unwrap()[..2], ["-d", "My Linux"]);

    let above = doubles.0.path().join("a b");
    fs::create_dir(&above).unwrap();
    let listener = UnixListener::bind(above.join("d.sock")).unwrap();
    // Held until the client is done: macOS does not say whose the other end was once it is closed,
    // and one nobody can tell of is refused.
    let taken = std::thread::spawn(move || {
        let (mut one, _) = listener.accept().unwrap();
        std::io::copy(&mut one, &mut std::io::sink()).unwrap();
    });
    let route = format!("unix:{}/a%20b/d%2Esock", doubles.0.path().display());
    let said = doubles.reaches(&route);
    assert_eq!(said.stdout, b"{\"hmz\":\"stdio/1\"}\n", "{said:?}");
    taken.join().unwrap();

    let tcp = |host: &str| Route::Tcp {
        host: host.into(),
        port: 7443,
    };
    assert_eq!(Route::parse("tcp://box%2Elan:7443"), Ok(tcp("box.lan")));
    assert_eq!(Route::parse("tcp://[::1]:7443"), Ok(tcp("::1")));
}

/// REQ-CON-002, INV-CON-001: what the grammar does not match is no route, and nothing is run.
#[test]
fn req_con_002_what_the_grammar_does_not_match_is_no_route() {
    let doubles = Doubles::new();
    for route in [
        "",
        " p2p",
        "p2p\n",
        "http://box",
        "unix:relative",
        "unix:/a b",
        "unix:/a%2",
        "wsl:",
        "wsl:a b",
        "wsl:a/b",
        "wslx",
        "tcp://box",
        "tcp://box:",
        "tcp://box:0",
        "tcp://box:+80",
        "tcp://box:65536",
        "tcp://:80",
        "tcp://me@box:80",
        "tcp://[box]:80",
        "tcp://[fe80::1%25eth0]:80",
        "ssh://",
        "ssh://me@",
        "ssh://box/",
        "ssh://box:0",
        "ssh://box:ssh",
        "ssh://a b",
        "ssh://box%zz",
        "ssh://box%FF",
        "ssh://box?",
        "ssh://box?identity",
        "ssh://box?identity=",
        "ssh://box?IdentityFile=id",
        "ssh://box?port=22",
        "ssh://box?identity=id&other=x",
        "ssh://box?identity=id&",
        "ssh://box?identity=a%0AProxyCommand%20x",
        "ssh://box?identity=%22id",
        "ssh://box?option=Compression",
        "ssh://box?option=Compression=",
        "ssh://box?option==yes",
        "ssh://box?option=-x=yes",
        "ssh://box?option=Proxy%20Command=x",
    ] {
        let said = doubles.reaches(route);
        refused(&said, 2, &format!("{route} is not a route."));
        assert_eq!(doubles.run(), None, "{route}");
    }
}

/// REQ-CON-001: a socket may lie anywhere: as a client writes its path, encoded, it is always reached.
#[test]
fn req_con_001_every_path_can_be_written_as_a_route() {
    let path = "/tmp/a+b @:%/ü";
    let route: String = path
        .bytes()
        .map(|one| match one {
            b'/' => "/".to_owned(),
            _ => format!("%{one:02X}"),
        })
        .collect();
    let read = Route::parse(&format!("unix:{route}")).unwrap();
    assert_eq!(
        read,
        Route::Unix {
            path: Some(path.into())
        }
    );
}

/// REQ-CON-002, hmz-connector(1), EXIT STATUS: what carries a route ends with codes of its own,
/// which are none of the four there are: a daemon that was not reached is 1, and said.
#[test]
fn req_con_002_a_carrier_that_did_not_reach_the_daemon_exits_1() {
    let doubles = Doubles::new();
    for (ends, code, told) in [
        ("exit 255", 1, "ssh ended with exit status: 255"),
        ("exit 127", 1, "ssh ended with exit status: 127"),
        ("exit 4", 1, "ssh ended with exit status: 4"),
        ("kill -KILL $$", 1, "ssh ended with signal: 9"),
        ("exit 0", 0, ""),
        ("exit 1", 1, ""),
        ("exit 2", 2, ""),
        ("exit 130", 130, ""),
    ] {
        fs::write(doubles.0.path().join("ends"), ends).unwrap();
        let said = doubles.reaches("ssh://box");
        assert_eq!(said.status.code(), Some(code), "{ends}: {said:?}");
        let why = String::from_utf8_lossy(&said.stderr);
        match told {
            "" => assert_eq!(why, "", "{ends}"),
            told => {
                let line = format!("hmz: the daemon cannot be reached: {told}");
                assert!(why.starts_with(&line), "{ends}: {why}");
            }
        }
        assert!(said.stdout.is_empty());
    }
}
