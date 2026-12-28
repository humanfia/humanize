//! What macOS says of one process asked for by its number: of one that has ended and that nobody has
//! waited for too, which it lists no more.

/// What it says of one, or None for one that is gone, and for another user's.
fn said(pid: i32) -> Option<libc::proc_bsdinfo> {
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
    (wrote == long).then_some(said)
}

/// The name of one that has ended and is not waited for, and None for any other.
pub fn unreaped(pid: i32) -> Option<String> {
    let said = said(pid).filter(|one| one.pbi_status == libc::SZOMB)?;
    let name = said.pbi_comm.iter().map(|one| one.cast_unsigned());
    let name: Vec<u8> = name.take_while(|one| *one != 0).collect();
    Some(String::from_utf8_lossy(&name).into_owned())
}

/// When one started, in epoch seconds and to the microsecond.
pub fn began(pid: i32) -> Option<f64> {
    let said = said(pid)?;
    Some(said.pbi_start_tvsec as f64 + said.pbi_start_tvusec as f64 / 1e6)
}
