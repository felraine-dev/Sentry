//! Private desktop scan storage. Never infer ownership from a temp name alone.
use std::{
    fs::{self, File, OpenOptions},
    io::{self, Read, Write},
    mem::size_of_val,
    os::windows::{fs::OpenOptionsExt, io::AsRawHandle},
    path::{Component, Path, PathBuf, Prefix},
};
use windows_sys::Win32::{
    Storage::FileSystem::{
        FileDispositionInfo, GetDriveTypeW, GetFileInformationByHandle, SetFileInformationByHandle,
        BY_HANDLE_FILE_INFORMATION, DELETE, FILE_ATTRIBUTE_DIRECTORY, FILE_ATTRIBUTE_REPARSE_POINT,
        FILE_DISPOSITION_INFO, FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT,
        FILE_GENERIC_READ, FILE_GENERIC_WRITE, FILE_READ_ATTRIBUTES, FILE_SHARE_READ,
        FILE_SHARE_WRITE,
    },
    System::WindowsProgramming::{DRIVE_FIXED, DRIVE_RAMDISK, DRIVE_REMOVABLE},
};

const ROOT: &str = "dev.sentry.inspector-scans";
const PREFIX: &str = "sentry-scan-";
const RANDOM_LEN: usize = 16;
const MARKER: &str = "owner.v1";
const WORK: &str = "work";
const MAX_ITEMS: usize = 8192;
const MAX_DEPTH: usize = 24;
const MAX_SLOTS: usize = 512;

fn invalid() -> io::Error {
    io::ErrorKind::InvalidData.into()
}

fn info(file: &File) -> io::Result<BY_HANDLE_FILE_INFORMATION> {
    let mut data = BY_HANDLE_FILE_INFORMATION::default();
    // SAFETY: the handle is borrowed and data is a writable structure of the requested type.
    if unsafe { GetFileInformationByHandle(file.as_raw_handle(), &mut data) } == 0 {
        return Err(io::Error::last_os_error());
    }
    if data.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT != 0
        || (data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY == 0 && data.nNumberOfLinks != 1)
    {
        return Err(invalid());
    }
    Ok(data)
}

// Do not share DELETE access. Ancestors stay in place while we walk, and
// only one process can hold a deletion-capable handle to a scan directory.
fn pin(path: &Path, delete: bool) -> io::Result<File> {
    OpenOptions::new()
        .access_mode(FILE_READ_ATTRIBUTES | if delete { DELETE } else { 0 })
        .share_mode(FILE_SHARE_READ | FILE_SHARE_WRITE)
        .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT)
        .open(path)
}

fn pin_dir(path: &Path, delete: bool) -> io::Result<File> {
    let file = pin(path, delete)?;
    if info(&file)?.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY == 0 {
        return Err(invalid());
    }
    Ok(file)
}

fn delete_on_close(file: File) -> io::Result<()> {
    let disposition = FILE_DISPOSITION_INFO { DeleteFile: true };
    // SAFETY: mark the verified, still-open object itself, without re-resolving its name.
    let ok = unsafe {
        SetFileInformationByHandle(
            file.as_raw_handle(),
            FileDispositionInfo,
            (&raw const disposition).cast(),
            size_of_val(&disposition) as u32,
        )
    };
    if ok == 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

struct Root {
    path: PathBuf,
    _pins: Vec<File>,
}

impl Root {
    fn open(temp: &Path, create: bool) -> io::Result<Self> {
        let mut parts = temp.components();
        let Some(Component::Prefix(prefix)) = parts.next() else {
            return Err(invalid());
        };
        let Prefix::Disk(letter) = prefix.kind() else {
            return Err(invalid());
        };
        let drive = [letter as u16, b':' as u16, b'\\' as u16, 0];
        // SAFETY: drive is a null-terminated UTF-16 drive root.
        if parts.next() != Some(Component::RootDir)
            || !matches!(
                unsafe { GetDriveTypeW(drive.as_ptr()) },
                DRIVE_FIXED | DRIVE_RAMDISK | DRIVE_REMOVABLE
            )
        {
            return Err(invalid());
        }
        let mut path = PathBuf::from(prefix.as_os_str());
        path.push(r"\");
        let mut pins = Vec::new();
        for part in parts {
            let Component::Normal(name) = part else {
                return Err(invalid());
            };
            path.push(name);
            pins.push(pin_dir(&path, false)?);
        }
        path.push(ROOT);
        if create {
            match fs::create_dir(&path) {
                Ok(()) => (),
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => (),
                Err(e) => return Err(e),
            }
        }
        pins.push(pin_dir(&path, false)?);
        Ok(Self { path, _pins: pins })
    }
}

struct Lease {
    folder: File,
    work: File,
    marker: File,
}

fn identity(dir: &File) -> io::Result<String> {
    let id = info(dir)?;
    Ok(format!(
        "{:08x}:{:08x}{:08x}:{:08x}{:08x}",
        id.dwVolumeSerialNumber,
        id.nFileIndexHigh,
        id.nFileIndexLow,
        id.ftCreationTime.dwHighDateTime,
        id.ftCreationTime.dwLowDateTime
    ))
}

impl Lease {
    fn acquire(path: &Path, create: bool) -> io::Result<Self> {
        let folder = pin_dir(path, true)?;
        let work_path = path.join(WORK);
        if create {
            fs::create_dir(&work_path)?;
        }
        let work = pin_dir(&work_path, true)?;
        let name = path
            .file_name()
            .and_then(|n| n.to_str())
            .ok_or_else(invalid)?;
        // Bind both directories. A copied marker or replacement work folder
        // cannot authorize cleanup, even if its name is unchanged.
        let expected = format!(
            "Sentry scan v1\n{name}\n{}\n{}\n",
            identity(&folder)?,
            identity(&work)?
        );
        let mut marker = OpenOptions::new()
            .access_mode(FILE_GENERIC_READ | DELETE | if create { FILE_GENERIC_WRITE } else { 0 })
            .write(create)
            .create_new(create)
            .share_mode(0)
            .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
            .open(path.join(MARKER))?;
        info(&marker)?;
        if create {
            marker.write_all(expected.as_bytes())?;
            marker.sync_data()?;
        } else {
            let mut bytes = Vec::new();
            (&marker)
                .take(expected.len() as u64 + 1)
                .read_to_end(&mut bytes)?;
            if bytes != expected.as_bytes() {
                return Err(invalid());
            }
        }
        Ok(Self {
            folder,
            work,
            marker,
        })
    }

    fn remove(self, path: &Path, budget: &mut usize) -> io::Result<()> {
        // Leave the marker in place on any payload failure for a future retry.
        clear(&path.join(WORK), MAX_DEPTH, budget)?;
        delete_on_close(self.work)?;
        delete_on_close(self.marker)?;
        delete_on_close(self.folder)
    }
}

fn clear(path: &Path, depth: usize, budget: &mut usize) -> io::Result<()> {
    if depth == 0 {
        return Err(invalid());
    }
    for entry in fs::read_dir(path)? {
        *budget = budget.checked_sub(1).ok_or_else(invalid)?;
        let entry = entry?;
        let name = entry.file_name();
        let name = name.to_str().ok_or_else(invalid)?;
        if name.ends_with([' ', '.']) || name.contains([':', '/', '\\']) {
            return Err(invalid());
        }
        let path = entry.path();
        let file = pin(&path, true)?;
        if info(&file)?.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY != 0 {
            clear(&path, depth - 1, budget)?;
        }
        delete_on_close(file)?;
    }
    Ok(())
}

pub struct ScanDir {
    work: PathBuf,
    lease: Option<Lease>,
    _root: Root,
}

impl ScanDir {
    pub fn new() -> io::Result<Self> {
        Self::in_temp(&std::env::temp_dir())
    }

    fn in_temp(temp: &Path) -> io::Result<Self> {
        let root = Root::open(temp, true)?;
        // From here on, only the checked, handle-based cleanup may recurse.
        let folder = tempfile::Builder::new()
            .prefix(PREFIX)
            .rand_bytes(RANDOM_LEN)
            .tempdir_in(&root.path)?
            .keep();
        let lease = Lease::acquire(&folder, true)?;
        Ok(Self {
            work: folder.join(WORK),
            lease: Some(lease),
            _root: root,
        })
    }

    pub fn path(&self) -> &Path {
        &self.work
    }

    fn remove(&mut self) -> io::Result<()> {
        if let Some(lease) = self.lease.take() {
            let mut budget = MAX_ITEMS;
            lease.remove(self.work.parent().ok_or_else(invalid)?, &mut budget)?;
        }
        Ok(())
    }

    pub fn close(mut self) -> io::Result<()> {
        self.remove()
    }
}

impl Drop for ScanDir {
    fn drop(&mut self) {
        let _ = self.remove();
    }
}

// Best effort. A busy, invalid or inaccessible scan must not block another
// scan or prevent the application from opening. Never take paths from a marker.
pub fn recover() {
    let _ = sweep(&std::env::temp_dir());
}

fn sweep(temp: &Path) -> io::Result<usize> {
    let root = match Root::open(temp, false) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(0),
        other => other?,
    };
    let mut removed = 0;
    let mut budget = MAX_ITEMS;
    for entry in fs::read_dir(&root.path)?.take(MAX_SLOTS).flatten() {
        if budget == 0 {
            break;
        }
        let name = entry.file_name();
        let Some(id) = name.to_str().and_then(|n| n.strip_prefix(PREFIX)) else {
            continue;
        };
        if id.len() != RANDOM_LEN || !id.bytes().all(|b| b.is_ascii_alphanumeric()) {
            continue;
        }
        let path = entry.path();
        if let Ok(lease) = Lease::acquire(&path, false) {
            if lease.remove(&path, &mut budget).is_ok() {
                removed += 1;
            }
        }
    }
    Ok(removed)
}

#[cfg(test)]
mod tests {
    use super::*;

    // Simulate the OS releasing the handles on process death, without Drop cleanup.
    fn abandon(mut scan: ScanDir) -> PathBuf {
        drop(scan.lease.take());
        scan.path().parent().unwrap().to_owned()
    }

    #[test]
    fn recovery_preserves_active_and_unrelated_folders_and_is_repeatable() {
        let temp = tempfile::tempdir().unwrap();
        let base = temp.path();
        assert_eq!(sweep(base).unwrap(), 0);
        assert!(!base.join(ROOT).exists());
        let live = ScanDir::in_temp(base).unwrap();
        fs::write(live.path().join("live"), b"live").unwrap();
        let fake_name = "sentry-scan-1234567890abcdef";
        let legacy = base.join(fake_name);
        let unrelated = base.join(ROOT).join(fake_name);
        for path in [&legacy, &unrelated] {
            fs::create_dir(path).unwrap();
            fs::write(path.join("user.txt"), b"keep").unwrap();
        }
        let stale = abandon(ScanDir::in_temp(base).unwrap());
        let nested = stale.join(WORK).join("private");
        fs::create_dir(&nested).unwrap();
        fs::write(nested.join("snapshot.zip"), b"fixture").unwrap();
        assert_eq!(sweep(base).unwrap(), 1);
        assert_eq!(sweep(base).unwrap(), 0);
        assert!(!stale.exists());
        assert_eq!(fs::read(live.path().join("live")).unwrap(), b"live");
        for path in [&legacy, &unrelated] {
            assert_eq!(fs::read(path.join("user.txt")).unwrap(), b"keep");
        }
        live.close().unwrap();
    }

    #[test]
    fn duplicate_replaced_and_malformed_markers_cannot_authorize_removal() {
        let temp = tempfile::tempdir().unwrap();
        let base = temp.path();
        let old = abandon(ScanDir::in_temp(base).unwrap());
        let renamed = base.join(ROOT).join("sentry-scan-0000000000000000");
        fs::rename(&old, &renamed).unwrap();
        fs::create_dir_all(old.join(WORK)).unwrap();
        fs::copy(renamed.join(MARKER), old.join(MARKER)).unwrap();
        let bad = abandon(ScanDir::in_temp(base).unwrap());
        fs::write(bad.join(MARKER), b"../untrusted").unwrap();
        assert_eq!(sweep(base).unwrap(), 0);
        for folder in [old, renamed, bad] {
            assert!(folder.join(WORK).exists());
        }
    }

    #[test]
    fn replacing_the_work_directory_invalidates_the_marker() {
        let temp = tempfile::tempdir().unwrap();
        let base = temp.path();
        let scan = ScanDir::in_temp(base).unwrap();
        let work = scan.path().to_owned();
        let original = base.join("original");
        assert!(fs::rename(&work, &original).is_err());
        abandon(scan);
        fs::rename(&work, &original).unwrap();
        fs::create_dir(&work).unwrap();
        let sentinel = work.join("keep");
        fs::write(&sentinel, b"unrelated").unwrap();
        assert_eq!(sweep(base).unwrap(), 0);
        assert_eq!(fs::read(sentinel).unwrap(), b"unrelated");
    }

    #[test]
    fn recovery_is_bounded_and_retries_without_losing_ownership() {
        let temp = tempfile::tempdir().unwrap();
        let base = temp.path();
        let stale = abandon(ScanDir::in_temp(base).unwrap());
        let file = stale.join(WORK).join("snapshot");
        fs::write(&file, b"fixture").unwrap();
        let lease = Lease::acquire(&stale, false).unwrap();
        let mut exhausted = 0;
        assert!(lease.remove(&stale, &mut exhausted).is_err());
        assert!(file.exists());
        assert_eq!(sweep(base).unwrap(), 1);
        assert!(!stale.exists());
    }

    #[test]
    fn failed_cleanup_retries_after_a_lock_is_released() {
        let temp = tempfile::tempdir().unwrap();
        let scan = ScanDir::in_temp(temp.path()).unwrap();
        let folder = scan.path().parent().unwrap().to_owned();
        let held = OpenOptions::new()
            .create_new(true)
            .write(true)
            .share_mode(0)
            .open(scan.path().join("busy"))
            .unwrap();
        assert!(scan.close().is_err());
        assert!(folder.join(MARKER).exists());
        assert_eq!(sweep(temp.path()).unwrap(), 0);
        drop(held);
        assert_eq!(sweep(temp.path()).unwrap(), 1);
        assert!(!folder.exists());
    }

    #[test]
    fn hard_links_are_left_alone_and_do_not_block_other_scans() {
        let temp = tempfile::tempdir().unwrap();
        let base = temp.path();
        let outside = base.join("outside");
        fs::write(&outside, b"keep").unwrap();
        let blocked = abandon(ScanDir::in_temp(base).unwrap());
        let link = blocked.join(WORK).join("linked");
        fs::hard_link(&outside, &link).unwrap();
        let stale = abandon(ScanDir::in_temp(base).unwrap());
        assert_eq!(sweep(base).unwrap(), 1);
        assert!(link.exists() && !stale.exists());
        assert_eq!(fs::read(outside).unwrap(), b"keep");
    }

    #[test]
    fn normal_return_and_early_exit_release_the_whole_scan() {
        let temp = tempfile::tempdir().unwrap();
        for explicit in [true, false] {
            let scan = ScanDir::in_temp(temp.path()).unwrap();
            let folder = scan.path().parent().unwrap().to_owned();
            let nested = scan.path().join("runtime");
            fs::create_dir(&nested).unwrap();
            fs::write(nested.join("sample"), b"fixture").unwrap();
            assert!(Lease::acquire(&folder, false).is_err());
            if explicit {
                scan.close().unwrap();
            } else {
                drop(scan);
            }
            assert!(!folder.exists());
        }
    }
}
