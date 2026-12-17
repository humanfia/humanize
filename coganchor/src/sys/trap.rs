//! The trap filter: which syscalls stop for the tracer, and which fail because the tracer could
//! not follow them. Port of `build_program` and `install` of `hmz.coganchor.linux.seccomp`.
//! [Unit 6]
//!
//! `SECCOMP_RET_TRACE` for the cold syscalls named, `SECCOMP_RET_ALLOW` for the rest, so hot
//! syscalls never pay a ptrace stop. What the filter cannot judge fails instead of running
//! unseen ([`build`]).
//!
//! Hand-assembled rather than built with `seccompiler`, whose actions stop short of
//! `RET_TRACE` with no data; the program is a flat run of compares, each jumping over no more
//! than the few instructions after it.

use std::io;

use super::syscalls::nr;

const LD_W_ABS: u16 = (libc::BPF_LD | libc::BPF_W | libc::BPF_ABS) as u16;
const JMP_JEQ_K: u16 = (libc::BPF_JMP | libc::BPF_JEQ | libc::BPF_K) as u16;
const JMP_JSET_K: u16 = (libc::BPF_JMP | libc::BPF_JSET | libc::BPF_K) as u16;
const RET_K: u16 = (libc::BPF_RET | libc::BPF_K) as u16;
#[cfg(target_arch = "x86_64")]
const JMP_JGE_K: u16 = (libc::BPF_JMP | libc::BPF_JGE | libc::BPF_K) as u16;
/// x32's syscalls on x86-64: the same numbers with this bit set, under the same audit arch.
#[cfg(target_arch = "x86_64")]
const X32_SYSCALL_BIT: u32 = 0x4000_0000;

/// Offsets into `struct seccomp_data`; the first argument's low half is at its start, both
/// architectures being little-endian.
const OFFSET_NR: u32 = 0;
const OFFSET_ARCH: u32 = 4;
const OFFSET_ARG0_LOW: u32 = 16;

const RET_ALLOW: u32 = libc::SECCOMP_RET_ALLOW;
const RET_TRACE: u32 = libc::SECCOMP_RET_TRACE;
const RET_ENOSYS: u32 = libc::SECCOMP_RET_ERRNO | libc::ENOSYS as u32;
const RET_EPERM: u32 = libc::SECCOMP_RET_ERRNO | libc::EPERM as u32;

fn insn(code: u16, jt: u8, jf: u8, k: u32) -> libc::sock_filter {
    libc::sock_filter { code, jt, jf, k }
}

/// Assembles the program that traps `numbers` (`build_program`), behind refusals that hold
/// whatever `numbers` says:
///
/// * A call through another ABI -- the 32-bit one, or x32 on x86-64 -- fails with `ENOSYS`, as
///   on a kernel built without that ABI. The numbers here are the native ABI's; under another,
///   the same number names another call.
/// * `clone3` fails with `ENOSYS`: its flags are in memory, out of the filter's sight. The C
///   library falls back to `clone` for ordinary threads and processes; what only `clone3` can
///   do, such as starting a child in another cgroup, fails.
/// * `clone` with `CLONE_UNTRACED` fails with `EPERM`: that flag keeps the tracer from
///   following the child, and the supervisor ends a turn's processes with the turn by tracing
///   them.
/// * `io_uring_setup` fails with `ENOSYS`: what a ring submits never passes this filter.
///
/// A number below zero, which no process can make, is dropped, and the rest are sorted and
/// deduplicated.
pub fn build(numbers: &[i64]) -> Vec<libc::sock_filter> {
    let mut ordered: Vec<u32> = numbers
        .iter()
        .filter_map(|&n| u32::try_from(n).ok())
        .collect();
    ordered.sort_unstable();
    ordered.dedup();
    let mut program = vec![
        insn(LD_W_ABS, 0, 0, OFFSET_ARCH),
        insn(JMP_JEQ_K, 1, 0, super::ARCH.audit),
        insn(RET_K, 0, 0, RET_ENOSYS),
        insn(LD_W_ABS, 0, 0, OFFSET_NR),
    ];
    // An x32 call is the x86-64 one with a bit set, under the same audit arch, and none of
    // them would match a number below: let through, it would name a path nobody answered.
    // Refused instead, as `ENOSYS`, which is what a kernel without x32 says of them anyway.
    #[cfg(target_arch = "x86_64")]
    program.extend([
        insn(JMP_JGE_K, 0, 1, X32_SYSCALL_BIT),
        insn(RET_K, 0, 0, RET_ENOSYS),
    ]);
    for refused in ["clone3", "io_uring_setup"] {
        program.extend([
            insn(JMP_JEQ_K, 0, 1, nr(refused) as u32),
            insn(RET_K, 0, 0, RET_ENOSYS),
        ]);
    }
    // `clone` takes its flags from its first argument's low half, the kernel ignoring the
    // rest: refused with `CLONE_UNTRACED`, let through without it, and never trapped.
    program.extend([
        insn(JMP_JEQ_K, 0, 4, nr("clone") as u32),
        insn(LD_W_ABS, 0, 0, OFFSET_ARG0_LOW),
        insn(JMP_JSET_K, 0, 1, libc::CLONE_UNTRACED as u32),
        insn(RET_K, 0, 0, RET_EPERM),
        insn(RET_K, 0, 0, RET_ALLOW),
    ]);
    for number in ordered {
        program.push(insn(JMP_JEQ_K, 0, 1, number));
        program.push(insn(RET_K, 0, 0, RET_TRACE));
    }
    program.push(insn(RET_K, 0, 0, RET_ALLOW));
    program
}

/// Installs an assembled `program` on the calling thread after setting `no_new_privs`, which
/// a filter needs without `CAP_SYS_ADMIN` (and which keeps set-uid programs below the agent
/// from gaining privileges, the right posture for a redirected session). Allocates nothing,
/// so it is safe between `fork` and `execve` in a threaded parent.
pub fn load(program: &[libc::sock_filter]) -> io::Result<()> {
    // SAFETY: plain prctl with integer arguments.
    if unsafe { libc::prctl(libc::PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) } != 0 {
        return Err(io::Error::last_os_error());
    }
    // The kernel's own ceiling, checked here so that a longer program is refused rather than
    // installed cut down to what a `c_ushort` length holds.
    if program.is_empty() || program.len() > libc::BPF_MAXINSNS as usize {
        return Err(io::Error::from_raw_os_error(libc::EINVAL));
    }
    let fprog = libc::sock_fprog {
        len: program.len() as libc::c_ushort,
        filter: program.as_ptr().cast_mut(),
    };
    // SAFETY: `fprog` points at `program`, which outlives the call; the kernel copies it.
    let done = unsafe {
        libc::syscall(
            libc::SYS_seccomp,
            libc::SECCOMP_SET_MODE_FILTER,
            0 as libc::c_uint,
            &raw const fprog,
        )
    };
    if done < 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

/// Installs, on the calling thread, the filter [`build`] assembles for `numbers`, after
/// setting `no_new_privs`. Call in a freshly forked child just before `execve`; a parent with
/// other threads should [`build`] before forking and [`load`] in the child instead.
pub fn install(numbers: &[i64]) -> io::Result<()> {
    load(&build(numbers))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The instructions every program has besides the two per number: the architecture check
    /// and its refusal, the load of the number, two for each call refused outright, five for
    /// `clone`, the final allow, and on x86-64 the x32 refusal.
    const AROUND: usize = if cfg!(target_arch = "x86_64") { 16 } else { 14 };

    /// The answers expected, spelled from the kernel's constants rather than taken from the
    /// module, so that a wrong one there fails here.
    const ALLOW: u32 = libc::SECCOMP_RET_ALLOW;
    const TRACE: u32 = libc::SECCOMP_RET_TRACE;
    const FAIL_ENOSYS: u32 = libc::SECCOMP_RET_ERRNO | libc::ENOSYS as u32;
    const FAIL_EPERM: u32 = libc::SECCOMP_RET_ERRNO | libc::EPERM as u32;

    /// Runs `program` as the kernel runs a classic BPF filter, over the `seccomp_data` of
    /// syscall `nr` under `arch` with first argument `arg0`, laid out as the kernel lays it out
    /// (`nr`, `arch`, `instruction_pointer`, `args[6]`, in native byte order), for the
    /// instructions such a filter may hold here.
    fn run(program: &[libc::sock_filter], nr: u32, arch: u32, arg0: u64) -> u32 {
        const LOAD: u32 = libc::BPF_LD | libc::BPF_W | libc::BPF_ABS;
        const JEQ: u32 = libc::BPF_JMP | libc::BPF_JEQ | libc::BPF_K;
        const JGE: u32 = libc::BPF_JMP | libc::BPF_JGE | libc::BPF_K;
        const JSET: u32 = libc::BPF_JMP | libc::BPF_JSET | libc::BPF_K;
        const RET: u32 = libc::BPF_RET | libc::BPF_K;
        let mut data = [0u8; 64];
        data[0..4].copy_from_slice(&nr.to_ne_bytes());
        data[4..8].copy_from_slice(&arch.to_ne_bytes());
        data[16..24].copy_from_slice(&arg0.to_ne_bytes());
        let mut acc = 0u32;
        let mut pc = 0usize;
        loop {
            let i = program[pc];
            pc += 1;
            let jump = |taken: bool| usize::from(if taken { i.jt } else { i.jf });
            match u32::from(i.code) {
                LOAD => {
                    let at = i.k as usize;
                    acc = u32::from_ne_bytes(data[at..at + 4].try_into().unwrap());
                }
                JEQ => pc += jump(acc == i.k),
                JGE => pc += jump(acc >= i.k),
                JSET => pc += jump(acc & i.k != 0),
                RET => return i.k,
                code => panic!("unexpected instruction {code:#x}"),
            }
        }
    }

    #[test]
    fn the_trap_filter_traps_what_it_is_given_and_nothing_else() {
        let program = build(&[59, 257, 2, 257]);
        let audit = super::super::ARCH.audit;
        for nr in [2, 59, 257] {
            assert_eq!(run(&program, nr, audit, 0), TRACE);
        }
        for nr in [0, 1, 3, 58, 60, 256, 258, 1000] {
            assert_eq!(run(&program, nr, audit, 0), ALLOW);
        }
    }

    #[test]
    fn what_the_tracer_could_not_follow_is_refused_whatever_is_trapped() {
        let audit = super::super::ARCH.audit;
        let trapped = crate::sys::syscalls::trapped();
        let calls = ["clone", "clone3", "io_uring_setup"].map(nr);
        let [clone, clone3, io_uring_setup] = calls.map(|n| n as u32);
        let openat = nr("openat") as u32;
        let untraced = libc::CLONE_UNTRACED as u64;
        let child = libc::SIGCHLD as u64;
        for program in [build(&trapped), build(&[&trapped[..], &calls[..]].concat())] {
            // `AUDIT_ARCH_I386` and `AUDIT_ARCH_ARM`, the 32-bit ABIs.
            for arch in [0x4000_0003, 0x4000_0028] {
                assert_eq!(run(&program, openat, arch, 0), FAIL_ENOSYS);
            }
            // `__X32_SYSCALL_BIT`.
            #[cfg(target_arch = "x86_64")]
            assert_eq!(run(&program, 0x4000_0000 | openat, audit, 0), FAIL_ENOSYS);
            assert_eq!(run(&program, clone3, audit, 0), FAIL_ENOSYS);
            assert_eq!(run(&program, io_uring_setup, audit, 0), FAIL_ENOSYS);
            assert_eq!(run(&program, clone, audit, untraced | child), FAIL_EPERM);
            assert_eq!(run(&program, clone, audit, child), ALLOW);
            assert_eq!(run(&program, openat, audit, untraced), TRACE);
        }
    }

    #[test]
    fn an_empty_trap_set_traps_nothing_and_negatives_are_dropped() {
        let program = build(&[-1, -1000]);
        assert_eq!(program.len(), AROUND);
        assert_eq!(run(&program, 1000, super::super::ARCH.audit, 0), ALLOW);
    }
}
