// Checkpoints are local, opt-in and never included in exports.
use super::*;
use std::path::PathBuf;

pub(super) struct Checkpoint {
    _lock: File,
    folder: PathBuf,
    pub path: PathBuf,
    pub initial: u64,
    pub transferred: std::cell::Cell<Option<u64>>,
}

fn private_dir(path: &Path) -> Result<()> {
    let mut builder = fs::DirBuilder::new();
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;
        builder.mode(0o700);
    }
    if let Err(e) = builder.create(path) {
        if e.kind() != std::io::ErrorKind::AlreadyExists {
            return Err(e.into());
        }
    }
    let m = fs::symlink_metadata(path)?;
    if !m.is_dir() {
        return Err("Unsafe ENA checkpoint directory".into());
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if m.permissions().mode() & 0o077 != 0 {
            return Err("ENA checkpoint directory must be private".into());
        }
    }
    Ok(())
}
impl Checkpoint {
    pub fn open(remote: &str, expected: &Expected) -> Result<Self> {
        let base = std::env::var_os("XDG_CACHE_HOME")
            .filter(|p| Path::new(p).is_absolute())
            .map(PathBuf::from)
            .or_else(|| {
                std::env::var_os(if cfg!(windows) { "USERPROFILE" } else { "HOME" })
                    .map(|p| Path::new(&p).join(".cache"))
            })
            .filter(|p| p.is_absolute())
            .ok_or("Missing local cache directory")?;
        fs::create_dir_all(&base)?;
        let root = base.join("oggi-ena-resume");
        private_dir(&root)?;
        let key = format!(
            "{:x}",
            sha2::Sha256::digest(format!(
                "{}:{}:{}",
                remote,
                expected.bytes.unwrap(),
                expected.md5.as_deref().unwrap()
            ))
        );
        let folder = root.join(key);
        private_dir(&folder)?;
        let lockpath = folder.join(".lock");
        if lockpath.is_symlink() {
            return Err("Unsafe ENA checkpoint lock".into());
        }
        let lock = fs::OpenOptions::new()
            .create(true)
            .truncate(false)
            .read(true)
            .write(true)
            .open(lockpath)?;
        lock.try_lock().map_err(|_| "ENA checkpoint is busy")?;
        let path = folder.join("payload");
        // The SDK may write to payload.partial while older clients use payload.
        // These are alternate versions, never two disjoint ranges to add up.
        let partial = folder.join("payload.partial");
        let mut initial = 0;
        for entry in fs::read_dir(&folder)? {
            let file = entry?.path();
            let meta = fs::symlink_metadata(&file)?;
            if !meta.is_file() {
                return Err("Unsafe ENA checkpoint file".into());
            }
            #[cfg(unix)]
            {
                use std::os::unix::fs::MetadataExt;
                if meta.nlink() != 1 {
                    return Err("Unsafe linked ENA checkpoint".into());
                }
            }
            if file == path || file == partial {
                initial = initial.max(meta.len());
            }
        }
        Ok(Self {
            _lock: lock,
            folder,
            path,
            initial,
            transferred: std::cell::Cell::new(None),
        })
    }
    pub fn verified_file(&self, expected: &Expected) -> Option<PathBuf> {
        [self.path.clone(), self.folder.join("payload.partial")]
            .into_iter()
            .find(|path| verify(path, expected).is_ok())
    }
    pub fn clear(&self) -> Result<()> {
        for entry in fs::read_dir(&self.folder)? {
            let f = entry?;
            if matches!(
                f.file_name().to_str(),
                Some("payload" | "payload.partial" | "payload.aspera-ckpt" | "payload.aspx")
            ) {
                fs::remove_file(f.path())?;
            }
        }
        Ok(())
    }
}
