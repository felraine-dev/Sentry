//! An unnamed, non-inheritable Windows job owned only by the desktop.
use std::{
    io,
    mem::size_of_val,
    os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle},
    process::Child,
    ptr::{null, null_mut},
};
use windows_sys::Win32::System::JobObjects::*;

pub struct Job(OwnedHandle);

fn checked(success: i32) -> io::Result<()> {
    if success == 0 {
        Err(io::Error::last_os_error())
    } else {
        Ok(())
    }
}

impl Job {
    pub fn new() -> io::Result<Self> {
        // SAFETY: null arguments request default security and an unnamed job.
        let raw = unsafe { CreateJobObjectW(null(), null()) };
        if raw.is_null() {
            return Err(io::Error::last_os_error());
        }
        // SAFETY: the successful creation transferred a unique handle to us.
        let job = Self(unsafe { OwnedHandle::from_raw_handle(raw) });
        let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        limits.BasicLimitInformation.LimitFlags =
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_JOB_MEMORY;
        // Combined commit limit for the scanner, packaging runtime and parser.
        limits.JobMemoryLimit = 1536 * 1024 * 1024;
        // SAFETY: matching information class, size and live input buffer.
        checked(unsafe {
            SetInformationJobObject(
                job.0.as_raw_handle(),
                JobObjectExtendedLimitInformation,
                (&raw const limits).cast(),
                size_of_val(&limits) as u32,
            )
        })?;
        Ok(job)
    }

    pub fn attach(&self, child: &Child) -> io::Result<()> {
        // SAFETY: both handles are borrowed for the duration of the call.
        checked(unsafe { AssignProcessToJobObject(self.0.as_raw_handle(), child.as_raw_handle()) })
    }

    pub fn terminate(&self) -> io::Result<()> {
        // SAFETY: the handle is live and refers only to this scan's private job.
        checked(unsafe { TerminateJobObject(self.0.as_raw_handle(), 130) })
    }

    #[cfg(all(test, feature = "packaged-benchmark"))]
    pub fn peak_commit_bytes(&self) -> io::Result<usize> {
        let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        // SAFETY: the handle and matching output structure live through the query.
        checked(unsafe {
            QueryInformationJobObject(
                self.0.as_raw_handle(),
                JobObjectExtendedLimitInformation,
                (&raw mut limits).cast(),
                size_of_val(&limits) as u32,
                null_mut(),
            )
        })?;
        Ok(limits.PeakJobMemoryUsed)
    }

    pub fn active(&self) -> io::Result<u32> {
        let mut counters = JOBOBJECT_BASIC_ACCOUNTING_INFORMATION::default();
        // SAFETY: matching information class and exclusively borrowed output buffer.
        checked(unsafe {
            QueryInformationJobObject(
                self.0.as_raw_handle(),
                JobObjectBasicAccountingInformation,
                (&raw mut counters).cast(),
                size_of_val(&counters) as u32,
                null_mut(),
            )
        })?;
        Ok(counters.ActiveProcesses)
    }
}
