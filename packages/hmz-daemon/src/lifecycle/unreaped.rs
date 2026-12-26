//! What macOS says of a process that has ended and that nobody has waited for: it is listed no
//! more, and is told only to who asks for it by its number, those that ended too.

/// The name of one, and when it started, in epoch seconds. None for one that runs, or is gone.
pub fn unreaped(pid: i32) -> Option<(String, u64)> {
    const ENDED_TOO: u64 = 1;
    let long = i32::try_from(size_of::<libc::proc_bsdinfo>()).ok()?;
    // SAFETY: numbers and arrays of them, for which zeros are values; the system writes no more
    // than the size it is given.
    let (said, wrote) = unsafe {
        let mut said: libc::proc_bsdinfo = std::mem::zeroed();
        let to = (&raw mut said).cast();
        let wrote = libc::proc_pidinfo(pid, libc::PROC_PIDTBSDINFO, ENDED_TOO, to, long);
        (said, wrote)
    };
    if wrote != long || said.pbi_status != libc::SZOMB {
        return None;
    }
    let name = said.pbi_comm.iter().map(|one| one.cast_unsigned());
    let name: Vec<u8> = name.take_while(|one| *one != 0).collect();
    let name = String::from_utf8_lossy(&name).into_owned();
    Some((name, said.pbi_start_tvsec))
}
