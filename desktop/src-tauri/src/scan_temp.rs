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
    marker: File,
}

impl Lease {
    fn acquire(path: &Path, create: bool) -> io::Result<Self> {
        let folder = pin_dir(path, true)?;
        let id = info(&folder)?;
        let name = path
            .file_name()
            .and_then(|n| n.to_str())
            .ok_or_else(invalid)?;
        // A marker copied to a different directory cannot authorize cleanup.
        let expected = format!(
            "Sentry scan v1\n{name}\n{:08x}:{:08x}{:08x}:{:08x}{:08x}\n",
            id.dwVolumeSerialNumber,
            id.nFileIndexHigh,
            id.nFileIndexLow,
            id.ftCreationTime.dwHighDateTime,
            id.ftCreationTime.dwLowDateTime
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
        Ok(Self { folder, marker })
    }

    fn remove(self, path: &Path) -> io::Result<()> {
        // Leave the marker in place on any payload failure for a future retry.
        let work = path.join(WORK);
        match pin_dir(&work, true) {
            Ok(handle) => {
                let mut budget = MAX_ITEMS;
                clear(&work, MAX_DEPTH, &mut budget)?;
                delete_on_close(handle)?;
            }
            Err(e) if e.kind() == io::ErrorKind::NotFound => (),
            Err(e) => return Err(e),
        }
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
        let folder = tempfile::Builder::new()
            .prefix(PREFIX)
            .rand_bytes(RANDOM_LEN)
            .tempdir_in(&root.path)?;
        let lease = Lease::acquire(folder.path(), true)?;
        let scan = Self {
            work: folder.keep().join(WORK),
            lease: Some(lease),
            _root: root,
        };
        fs::create_dir(&scan.work)?;
        Ok(scan)
    }

    pub fn path(&self) -> &Path {
        &self.work
    }

    fn remove(&mut self) -> io::Result<()> {
        if let Some(lease) = self.lease.take() {
            lease.remove(self.work.parent().ok_or_else(invalid)?)?;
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

#[cfg(test)]
mod tests {
    use super::*;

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
