mod catalog;
mod imports;
mod resume;
use super::transfer::pack;
use super::*;
use md5::{Digest, Md5};
use std::{
    fs,
    path::Path,
    process::{Command, Stdio},
    time::{Duration, Instant},
};

#[derive(PartialEq, Eq, Default)]
struct Expected {
    bytes: Option<u64>,
    md5: Option<String>,
}
fn public_path(token: &str) -> Result<&str> {
    let t = token.trim();
    // The canonical path determines both endpoints, never a user-supplied host.
    let (p, root) = if let Some(rest) = t
        .strip_prefix("fasp.sra.ebi.ac.uk:")
        .or_else(|| t.strip_prefix("era-fasp@fasp.sra.ebi.ac.uk:"))
    {
        (rest.strip_prefix('/').unwrap_or(rest), "vol1/")
    } else if let Some(rest) = t
        .strip_prefix("fasp.ebi.ac.uk:")
        .or_else(|| t.strip_prefix("fasp-ebi@fasp.ebi.ac.uk:"))
    {
        (rest.strip_prefix('/').unwrap_or(rest), "databases/ena/")
    } else {
        let addr = t
            .strip_prefix("https://")
            .or_else(|| t.strip_prefix("ftp://"))
            .unwrap_or(t);
        if let Some(rest) = addr.strip_prefix("ftp.sra.ebi.ac.uk/") {
            (rest, "vol1/")
        } else if let Some(rest) = addr.strip_prefix("ftp.ebi.ac.uk/pub/") {
            (rest, "databases/ena/")
        } else if addr != t {
            return Err("Unrecognized public ENA URL".into());
        } else {
            let raw = t.strip_prefix('/').unwrap_or(t);
            if raw.starts_with("vol1/") {
                (raw, "vol1/")
            } else {
                (raw.strip_prefix("pub/").unwrap_or(raw), "databases/ena/")
            }
        }
    };
    if !p.starts_with(root)
        || p.split('/').any(|s| {
            matches!(s, "" | "." | "..")
                || !s
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b))
        })
    {
        return Err("Expected a public ENA vol1 or databases/ena path".into());
    }
    Ok(p)
}

fn ftp_location(p: &str) -> String {
    if p.starts_with("databases/ena/") {
        format!("ftp.ebi.ac.uk/pub/{p}")
    } else {
        format!("ftp.sra.ebi.ac.uk/{p}")
    }
}
fn aspera_endpoint(p: &str) -> (&'static str, &'static str) {
    if p.starts_with("databases/ena/") {
        ("fasp-ebi", "fasp.ebi.ac.uk")
    } else {
        ("era-fasp", "fasp.sra.ebi.ac.uk")
    }
}
fn parse(input: &str, group: &str) -> Result<BTreeMap<String, Expected>> {
    parse_data(&text(input)?, group)
}
fn parse_data(data: &str, group: &str) -> Result<BTreeMap<String, Expected>> {
    let mut lines = data.lines().filter(|s| !s.trim().is_empty()).peekable();
    let headers = lines
        .peek()
        .ok_or("Empty ENA report")?
        .split('\t')
        .collect::<Vec<_>>();
    let column = |k: &str| headers.iter().position(|&h| h == k);
    if !matches!(group, "fastq" | "sra" | "submitted" | "public") {
        return Err("Invalid ENA file group".into());
    }
    let aspera = column(&format!("{group}_aspera"));
    let ftp = column(&format!("{group}_ftp"));
    let remote = aspera.or(ftp);
    if remote.is_none()
        && (!matches!(group, "fastq" | "public") || headers.len() != 1 || !headers[0].contains('/'))
    {
        return Err(format!("Missing {group}_aspera or {group}_ftp column").into());
    }
    if remote.is_some() {
        if headers.iter().collect::<BTreeSet<_>>().len() != headers.len() {
            return Err("Duplicate ENA header".into());
        }
        lines.next();
    }
    let mut paths = BTreeMap::new();
    for row in lines {
        let cells = row.split('\t').collect::<Vec<_>>();
        if cells.len() != if remote.is_some() { headers.len() } else { 1 } {
            return Err("Unexpected ENA column count".into());
        }
        let nonempty = |idx: &usize| !cells[*idx].trim().is_empty();
        let first = aspera.filter(nonempty);
        let second = ftp.filter(nonempty);
        if remote.is_some() && first.or(second).is_none() {
            return Err(format!("Missing {group} path in ENA report").into());
        }
        let tokens = cells[first.or(second).unwrap_or(0)]
            .split(';')
            .collect::<Vec<_>>();
        if let (Some(_), Some(idx)) = (first, second) {
            let other = cells[idx].split(';').collect::<Vec<_>>();
            if tokens.len() != other.len() {
                return Err("Inconsistent ENA path counts".into());
            }
            for (a, b) in tokens.iter().zip(other) {
                if public_path(a)? != public_path(b)? {
                    return Err("Conflicting ENA paths or file order".into());
                }
            }
        }
        let list = |key: &str| -> Result<Vec<&str>> {
            let Some(index) = column(key) else {
                return Ok(vec![]);
            };
            let values = cells[index].split(';').map(str::trim).collect::<Vec<_>>();
            if values.len() != tokens.len() || values.contains(&"") {
                return Err(format!("Missing or misaligned {key}").into());
            }
            Ok(values)
        };
        let sizes = list(&format!("{group}_bytes"))?;
        let hashes = list(&format!("{group}_md5"))?;
        for (i, token) in tokens.iter().enumerate() {
            let p = public_path(token)?;
            if group != "public" && !p.starts_with("vol1/") {
                return Err("Use --file-group public for databases/ena files".into());
            }
            let bytes = sizes.get(i).map(|v| v.parse::<u64>()).transpose()?;
            let md5 = hashes.get(i).map(|v| v.to_ascii_lowercase());
            if bytes == Some(0)
                || md5
                    .as_ref()
                    .is_some_and(|s| s.len() != 32 || !s.bytes().all(|b| b.is_ascii_hexdigit()))
            {
                return Err("Invalid ENA size or MD5".into());
            }
            let expected = Expected { bytes, md5 };
            if let Some(old) = paths.get(p) {
                if old != &expected {
                    return Err("Conflicting ENA metadata for repeated path".into());
                }
            } else {
                paths.insert(p.to_string(), expected);
            }
        }
    }
    if paths.is_empty() {
        return Err("No public paths".into());
    }
    Ok(paths)
}

// A separate checksum file may supplement the selected paths, never add a
// transfer or override an existing expectation. Resolve names before fetching.
fn attach_checksums(paths: &mut BTreeMap<String, Expected>, file: &str) -> Result<()> {
    let mut names = BTreeMap::new();
    for path in paths.keys() {
        names
            .entry(path.rsplit('/').next().unwrap().to_owned())
            .and_modify(|v| *v = None)
            .or_insert(Some(path.clone()));
    }
    let mut seen = BTreeSet::new();
    let mut input = crate::input(file)?.take((32 << 20) + 1);
    let mut body = String::new();
    input.read_to_string(&mut body)?;
    if body.len() > 32 << 20 {
        return Err("ENA checksum list exceeds 32 MiB".into());
    }
    for line in body
        .trim_start_matches('\u{feff}')
        .lines()
        .map(str::trim)
        .filter(|s| !s.is_empty())
    {
        let (name, hash) = if let Some(rest) = line.strip_prefix("MD5 (") {
            rest.split_once(") = ").ok_or("Invalid BSD MD5 row")?
        } else {
            let (hash, rest) = line
                .split_once([' ', '\t'])
                .ok_or("Expected MD5 and filename")?;
            (
                rest.trim_start()
                    .strip_prefix('*')
                    .unwrap_or(rest.trim_start()),
                hash,
            )
        };
        if hash.len() != 32 || !hash.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err("Invalid checksum list MD5".into());
        }
        let name = name.strip_prefix("./").unwrap_or(name);
        let key = if name.contains('/') || name.contains(':') {
            public_path(name)?
        } else {
            names
                .get(name)
                .and_then(Option::as_deref)
                .ok_or("Unknown or ambiguous ENA checksum filename")?
        };
        let expected = paths
            .get_mut(key)
            .ok_or("Checksum path outside selected ENA files")?;
        if !seen.insert(key.to_owned()) {
            return Err("Duplicate ENA checksum path".into());
        }
        if expected
            .md5
            .as_ref()
            .is_some_and(|h| !h.eq_ignore_ascii_case(hash))
        {
            return Err("Checksum conflicts with ENA source MD5".into());
        }
        expected.md5 = Some(hash.to_ascii_lowercase());
    }
    if seen.len() != paths.len() {
        return Err("Missing ENA file in checksum list".into());
    }
    Ok(())
}

fn verify(path: &Path, expected: &Expected) -> Result<(u64, String)> {
    let meta = fs::symlink_metadata(path)?;
    if !meta.is_file() || meta.len() == 0 || expected.bytes.is_some_and(|n| n != meta.len()) {
        return Err("Missing or incorrect ENA file size".into());
    }
    // ENA publishes MD5 for transfer error detection. This does not authenticate a source.
    let mut hash = Md5::new();
    let mut file = File::open(path)?;
    let mut buf = [0u8; 65536];
    loop {
        let n = file.read(&mut buf)?;
        if n == 0 {
            break;
        }
        hash.update(&buf[..n]);
    }
    let digest = format!("{:x}", hash.finalize());
    if expected.md5.as_ref().is_some_and(|v| v != &digest) {
        return Err("ENA MD5 mismatch".into());
    }
    Ok((meta.len(), digest))
}

#[derive(Clone, Copy, Debug)]
enum Blocked {
    MissingClient,
    MissingAuth,
    Rejected,
    SessionAborted { authenticated: bool },
    SessionTimeout { authenticated: bool },
}
impl Blocked {
    fn ssh_auth(self) -> &'static str {
        match self {
            Self::MissingClient | Self::MissingAuth => "not_attempted",
            Self::Rejected => "rejected",
            Self::SessionAborted { authenticated } | Self::SessionTimeout { authenticated } => {
                if authenticated {
                    "succeeded"
                } else {
                    "unknown"
                }
            }
        }
    }
    fn code(self) -> &'static str {
        match self {
            Self::MissingClient => "client_unavailable",
            Self::MissingAuth => "auth_unconfigured",
            Self::Rejected => "auth_failed",
            Self::SessionAborted { .. } => "fasp_session_aborted",
            Self::SessionTimeout { .. } => "fasp_timeout",
        }
    }
}
impl std::fmt::Display for Blocked {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        if self.ssh_auth() == "succeeded" {
            f.write_str("Aspera SSH authentication succeeded. ")?;
        }
        f.write_str(match self {
            Self::MissingClient => "ENA transfer requires the selected local transfer client",
            Self::MissingAuth => {
                "Select the ENA public download key in OGGI or set OGGI_ENA_AUTH"
            }
            Self::SessionAborted { .. } => "Aspera peer aborted FASP session initialization (management socket, error 74). Check the remote sender service.",
            Self::SessionTimeout { authenticated: true } => "FASP transfer timed out.",
            Self::SessionTimeout { authenticated: false } => "Aspera transfer timed out. Authentication status unknown",
            Self::Rejected => {
                "Aspera SSH authentication failed. Check the selected ENA file or OGGI_ENA_AUTH. Remaining transfers stopped"
            }
        })
    }
}
impl std::error::Error for Blocked {}

// Keep the client's raw diagnostics (which may identify local paths) out of
// OGGI logs and ZIPs. Read bounded sections for the SSH handshake and final session error.
fn aspera(cmd: &mut Command, dir: &Path, seconds: u64) -> Result<Option<u64>> {
    use std::io::{Seek, SeekFrom};
    let path = dir.join(".ascp-diagnostic");
    let mut log = fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create_new(true)
        .open(&path)?;
    cmd.stdout(log.try_clone()?).stderr(log.try_clone()?);
    let result = wait_transfer(cmd, dir, seconds);
    let diagnostic = {
        let len = log.metadata()?.len();
        log.rewind()?;
        let mut buf = Vec::new();
        (&mut log).take(65536).read_to_end(&mut buf)?;
        if len > 65536 {
            let offset = (len - 65536).max(65536);
            if offset > 65536 {
                buf.extend_from_slice(b" ...\n");
            }
            log.seek(SeekFrom::Start(offset))?;
            log.take(65536).read_to_end(&mut buf)?;
        }
        String::from_utf8_lossy(&buf).to_ascii_lowercase()
    };
    fs::remove_file(path)?;
    if result.is_ok() {
        return Ok(diagnostic.lines().rev().find_map(|line| {
            let (key, value) = line.split_once(':')?;
            if key.trim() != "log source bytes transferred" {
                return None;
            }
            value.trim().parse().ok()
        }));
    }
    if diagnostic.contains("ssh authentication failed") {
        return Err(Blocked::Rejected.into());
    }
    let authenticated = diagnostic
        .lines()
        .any(|line| line.trim() == "log [asssh] authentication succeeded, proceeding.");
    if diagnostic.contains("server aborted session: failed to connect to management socket")
        || diagnostic.contains("peer fasp sender had error, errcode 74")
            && diagnostic.contains("failed to connect to management socket")
    {
        return Err(Blocked::SessionAborted { authenticated }.into());
    }
    if diagnostic.contains("required management connection to port localhost:") {
        return Err(
            "Local Aspera management connection failed. Check the local client launcher".into(),
        );
    }
    if result
        .as_ref()
        .is_err_and(|e| e.to_string().starts_with("ENA transfer timed out after "))
    {
        return Err(Blocked::SessionTimeout { authenticated }.into());
    }
    result.map(|_| None)
}

fn transfer(cmd: &mut Command, dir: &Path, seconds: u64) -> Result<()> {
    wait_transfer(cmd.stdout(Stdio::null()), dir, seconds)
}
fn wait_transfer(cmd: &mut Command, dir: &Path, seconds: u64) -> Result<()> {
    // Public transfers and lookups must not pick up private Aspera session settings.
    for key in [
        "OGGI_ENA_AUTH",
        "ASPERA_SCP_PASS",
        "ASPERA_SCP_KEY",
        "ASPERA_SCP_TOKEN",
        "ASPERA_SCP_FILEPASS",
        "ASPERA_PASS",
    ] {
        cmd.env_remove(key);
    }
    let mut child = cmd.current_dir(dir).stdin(Stdio::null()).spawn()?;
    let start = Instant::now();
    let status = if seconds == 0 {
        child.wait()?
    } else {
        loop {
            if let Some(status) = child.try_wait()? {
                break status;
            }
            if start.elapsed() >= Duration::from_secs(seconds) {
                let _ = child.kill();
                child.wait()?;
                return Err(format!("ENA transfer timed out after {seconds} seconds").into());
            }
            std::thread::sleep(Duration::from_millis(100));
        }
    };
    if !status.success() {
        return Err(format!("ENA transfer failed: {status}").into());
    }
    Ok(())
}

// Only a current ENA report can authorize reuse. Do not trust the old ZIP's
// self-reported hash or extract any entry under its original name.
struct Previous {
    zip: zip::ZipArchive<File>,
    names: BTreeMap<String, String>,
}
impl Previous {
    fn open(path: &str, count: &Value) -> Result<Self> {
        let mut zip = zip::ZipArchive::new(File::open(path)?)?;
        if count.as_u64() != Some(zip.len() as u64) {
            return Err("Ambiguous ENA ZIP".into());
        }
        let text = super::archive_text(&mut zip, "manifest.tsv", &mut (32u64 << 20))?;
        let mut reader = csv::ReaderBuilder::new()
            .delimiter(b'\t')
            .from_reader(text.as_bytes());
        let h = reader.headers()?;
        let [remote, local, status] =
            ["remote", "local", "status"].map(|key| crate::columns(h, key));
        let (remote, local, status) = (remote?, local?, status?);
        let mut names = BTreeMap::new();
        let mut seen = BTreeSet::new();
        let mut entries = BTreeSet::new();
        for row in reader.records() {
            let row = row?;
            let p = public_path(&row[remote])?;
            if !seen.insert(p.to_owned()) {
                return Err("Repeated ENA path in previous manifest".into());
            }
            match &row[status] {
                "planned" | "failed" => continue,
                "retrieved" | "reused" => {}
                _ => return Err("Unknown previous ENA status".into()),
            }
            let name = &row[local];
            let (prefix, base) = name
                .split_once('-')
                .ok_or("Invalid previous ENA filename")?;
            if prefix.is_empty()
                || !prefix.bytes().all(|b| b.is_ascii_digit())
                || base != p.rsplit('/').next().unwrap()
                || !entries.insert(name.to_string())
            {
                return Err("Invalid or repeated previous ENA filename".into());
            }
            names.insert(p.to_string(), name.to_string());
        }
        Ok(Self { zip, names })
    }
    // A repeated path must be identical to the already verified file, byte for byte.
    fn compare(&mut self, remote: &str, dest: &Path) -> Result<()> {
        let mut file = self.zip.by_name(&self.names[remote])?;
        let mut verified = File::open(dest)?;
        if file.is_symlink() || file.is_dir() || file.size() != verified.metadata()?.len() {
            return Err("Invalid duplicate ENA member".into());
        }
        let mut a = [0u8; 65536];
        let mut b = [0u8; 65536];
        loop {
            let n = verified.read(&mut a)?;
            if n == 0 {
                break;
            }
            file.read_exact(&mut b[..n])?;
            if a[..n] != b[..n] {
                return Err("Conflicting ENA cache contents".into());
            }
        }
        if file.read(&mut b[..1])? != 0 {
            return Err("Unexpected trailing ENA bytes".into());
        }
        Ok(())
    }
    fn restore(
        &mut self,
        p: &str,
        dest: &Path,
        expected: &Expected,
    ) -> Result<Option<(u64, String)>> {
        let Some(name) = self.names.get(p) else {
            return Ok(None);
        };
        let (Some(bytes), Some(_)) = (expected.bytes, &expected.md5) else {
            return Err("Reuse requires both bytes and MD5 in current ENA report".into());
        };
        let file = self.zip.by_name(name)?;
        if file.is_symlink() || file.is_dir() || file.size() != bytes {
            return Err("Invalid cached ENA file size or type".into());
        }
        let mut output = File::create_new(dest)?;
        let copied = std::io::copy(&mut file.take(bytes.saturating_add(1)), &mut output)?;
        output.flush()?;
        drop(output);
        if copied != bytes {
            return Err("Wrong cached ENA length".into());
        }
        Ok(Some(verify(dest, expected)?))
    }
}
// Only the ENA transport resolves this local preference. Never accept an
// authentication path in a project, workflow, CLI flag or generated manifest.
fn public_auth() -> Option<std::path::PathBuf> {
    let base = std::env::var_os("XDG_CONFIG_HOME")
        .filter(|s| !s.is_empty())
        .map(std::path::PathBuf::from)
        .or_else(|| {
            std::env::var_os(if cfg!(windows) { "USERPROFILE" } else { "HOME" })
                .map(|h| Path::new(&h).join(".config"))
        });
    let prefs_file = base
        .filter(|p| p.is_absolute())
        .map(|p| p.join("oggi/ena-public.json"));
    let usable = |path: &Path, follow: bool| {
        if !path.is_absolute() {
            return None;
        }
        let key = if follow {
            fs::metadata(path)
        } else {
            fs::symlink_metadata(path)
        }
        .ok()?;
        if !key.is_file() || key.len() == 0 {
            return None;
        }
        let resolved = path.canonicalize().ok()?;
        if prefs_file
            .as_ref()
            .and_then(|p| p.canonicalize().ok())
            .as_ref()
            == Some(&resolved)
        {
            return None;
        }
        Some(path.to_owned())
    };
    if let Some(configured) = std::env::var_os("OGGI_ENA_AUTH") {
        return usable(Path::new(&configured), true);
    }
    let file = prefs_file.as_ref()?;
    let meta = fs::symlink_metadata(file).ok()?;
    if !meta.is_file() || meta.len() > 16384 {
        return None;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if meta.permissions().mode() & 0o077 != 0 {
            return None;
        }
    }
    let mut bytes = Vec::new();
    File::open(file)
        .ok()?
        .take(16385)
        .read_to_end(&mut bytes)
        .ok()?;
    if bytes.len() > 16384 {
        return None;
    }
    let prefs: Value = serde_json::from_slice(&bytes).ok()?;
    if prefs["version"] != 1 {
        return None;
    }
    usable(Path::new(prefs["path"].as_str()?), false)
}

fn remove_partial(path: &Path) -> Result<()> {
    match fs::remove_file(path) {
        Ok(()) => Ok(()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(e) => Err(e.into()),
    }
}

#[allow(clippy::too_many_arguments)]
fn download(
    v: &Value,
    method: &str,
    p: &str,
    name: &str,
    dir: &Path,
    expected: &Expected,
    timeout: u64,
    checkpoint: Option<&resume::Checkpoint>,
) -> Result<(u64, String)> {
    let rate = v["rate-mbps"].as_u64().unwrap_or(0);
    match method {
        "aspera" => {
            let auth = public_auth().ok_or(Blocked::MissingAuth)?;
            let mut cmd = Command::new(v["ascp"].as_str().ok_or(Blocked::MissingClient)?);
            cmd.args(["-P", "33001", "-i"]).arg(auth).arg("-L-");
            if rate > 0 {
                cmd.arg("-l").arg(format!("{rate}m"));
            }
            if checkpoint.is_some() {
                // The initial download also needs -k to create restart metadata.
                cmd.args(["-k", "2"]);
            }
            let (user, host) = aspera_endpoint(p);
            if v["fasp-recv"] == true {
                cmd.arg("--mode=recv")
                    .arg(format!("--host={host}"))
                    .arg(format!("--user={user}"))
                    .args(["-O", "33001", "-y", "0", p]);
            } else {
                cmd.arg(format!("{user}@{host}:{p}"));
            }
            if let Some(cp) = checkpoint {
                cp.transferred.set(aspera(cmd.arg(&cp.path), dir, timeout)?);
                let verified = verify(&cp.path, expected);
                if verified.is_err() {
                    cp.clear()?;
                }
                verified?;
                let dest = dir.join(name);
                fs::copy(&cp.path, &dest)?;
                return verify(&dest, expected);
            }
            aspera(cmd.arg(name), dir, timeout)?;
        }
        "https" => transfer(
            Command::new(v["curl"].as_str().ok_or(Blocked::MissingClient)?).args([
                "-q",
                "--fail",
                "--silent",
                "--show-error",
                "--proto",
                "=https",
                "--connect-timeout",
                "20",
                "--retry-all-errors",
                "--retry",
                "2",
                "--output",
                name,
                &format!("https://{}", ftp_location(p)),
            ]),
            dir,
            timeout,
        )?,
        _ => return Err("Unknown ENA transport".into()),
    }

    verify(&dir.join(name), expected)
}
pub fn run(v: &Value, input: &str, out: &mut impl Write) -> Result<()> {
    let dir = Path::new(field(v, "scratch")?);
    let method = field(v, "protocol")?;

    let mut files = vec!["manifest.tsv".to_string()];
    let mut w = writer();
    w.write_record([
        "remote",
        "local",
        "status",
        "protocol",
        "expected_bytes",
        "expected_md5",
        "actual_bytes",
        "actual_md5",
        "verification",
    ])?;

    let fetch = v["fetch"] == true;
    let keep = v["keep-completed"] == true;
    let timeout = v["timeout-seconds"].as_u64().unwrap_or(0);
    let retry_peer = v["retry-fasp-74"] == true;
    if (retry_peer || v["fasp-recv"] == true) && (!fetch || method != "aspera") {
        return Err("FASP options require Aspera fetch".into());
    }
    let mut retries = writer();
    retries.write_record(["local", "first_error", "first_ssh_auth", "retry_result"])?;
    let mut retried = false;
    let fallback = v["https-fallback"] == true;
    let session_fallback = v["session-fallback"] == true;
    if session_fallback && !fallback {
        return Err("Session fallback requires HTTPS fallback".into());
    }
    let rate = v["rate-mbps"].as_u64().unwrap_or(0);
    if fallback && (!fetch || method != "aspera" || rate != 0) {
        return Err("HTTPS fallback requires Aspera fetch without rate target".into());
    }
    if (keep && !fetch) || rate > 100000 || (rate > 0 && (!fetch || method != "aspera")) {
        return Err("Invalid ENA transfer options".into());
    }
    let group = v["file-group"].as_str().unwrap_or("fastq");
    let catalog =
        v["resolve-runs"] == true || v["run-catalog"].as_str().is_some_and(|s| !s.is_empty());
    let audit = v["audit-downloads"] == true;
    if audit
        && (fetch
            || v["resolve-runs"] == true
            || v["timeout-seconds"].as_u64().unwrap_or(0) != 0
            || ["reuse", "reuse-retry"]
                .iter()
                .any(|k| v[*k].as_str().is_some_and(|s| !s.is_empty())))
    {
        return Err("Download audit is offline and cannot merge previous results".into());
    }
    if catalog && group == "public" {
        return Err("Public files require a direct list".into());
    }
    let mut paths = if catalog {
        catalog::resolve(v, input, group, dir)?
    } else {
        parse(input, group)?
    };
    if let Some(file) = v["md5-list"].as_str().filter(|s| !s.is_empty()) {
        attach_checksums(&mut paths, file)?;
    }
    if audit {
        let path = field(v, "import-downloads")?;
        let downloads = imports::open(path, &v["entry-count"], &paths, true)?;
        return imports::audit(downloads, &paths, group, out);
    }
    if fallback && paths.values().any(|e| e.bytes.is_none() || e.md5.is_none()) {
        return Err("HTTPS fallback requires original size and MD5 for every file".into());
    }
    let resume = v["fasp-resume"] == true;
    let stats = v["transfer-stats"] == true || resume;
    if stats && !fetch {
        return Err("Transfer stats require fetch".into());
    }
    if resume
        && (v["fasp-recv"] != true
            || fallback
            || paths
                .values()
                .any(|e| e.bytes.unwrap_or(0) == 0 || e.md5.is_none()))
    {
        return Err("FASP resume requires explicit receive, size and MD5 without fallback".into());
    }
    let mut timings = writer();
    timings.write_record([
        "local",
        "protocol",
        "status",
        "elapsed_ms",
        "verified_bytes",
        "goodput_mbps",
        "prior_logical_bytes",
        "ascp_source_bytes",
        "retried",
        "resume_evidence",
        "verified_minus_source_bytes",
    ])?;
    let mut switched: Option<Blocked> = None;
    let mut switches = writer();
    switches.write_record([
        "local",
        "switch_reason",
        "aspera",
        "protocol",
        "status",
        "verification",
        "ssh_auth",
    ])?;
    let mut previous = v["reuse"]
        .as_str()
        .filter(|s| !s.is_empty())
        .map(|s| Previous::open(s, &v["entry-count"]))
        .transpose()?;
    let mut imported = writer();
    imported.write_record(["remote", "local", "match", "verification"])?;
    let external = v["import-downloads"].as_str().filter(|s| !s.is_empty());
    if let Some(path) = external {
        if previous.is_some() {
            return Err("Cannot combine downloaded files and previous ZIP".into());
        }
        previous = Some(imports::open(path, &v["entry-count"], &paths, false)?);
    }
    let mut supplement = v["reuse-retry"]
        .as_str()
        .filter(|s| !s.is_empty())
        .map(|s| Previous::open(s, &v["retry-entries"]))
        .transpose()?;
    if let Some(extra) = &supplement {
        if previous.is_none() || paths.values().any(|e| e.bytes.is_none() || e.md5.is_none()) {
            return Err(
                "Merging requires the original cache and size and MD5 for every source".into(),
            );
        }
        if !extra.names.keys().any(|name| paths.contains_key(name)) {
            return Err("No completed retry files match the original report".into());
        }
    }
    let mut sources = writer();
    sources.write_record([
        "remote",
        "local",
        "previous",
        "retry",
        "source",
        "status",
        "verification",
    ])?;
    let mut totals = [0usize; 6];
    let mut completed = Vec::new();
    let mut retry = writer();
    let mut missing = Vec::new();
    let mut failed = 0;
    // On total failure the atomic output is discarded. Keep only controlled
    // error classes and counts, never file names or raw client diagnostics.
    let mut failures = BTreeMap::<&'static str, usize>::new();
    let mut retried_files = 0usize;
    let mut blocked: Option<Blocked> = None;
    let mut session_failure = None;
    let mut restored = BTreeMap::new();
    // Check the entire reusable subset before downloading any files.
    if let Some(old) = previous.as_mut() {
        for (i, (p, expected)) in paths.iter().enumerate() {
            let name = local_name(i, p);
            let dest = dir.join(name);
            if let Some(found) = old.restore(p, &dest, expected)? {
                if let Some(extra) = supplement.as_mut().filter(|z| z.names.contains_key(p)) {
                    extra.compare(p, &dest)?;
                }
                if external.is_some() {
                    let original = &old.names[p];
                    let kind = if original == p || original.ends_with(&format!("/{p}")) {
                        "path"
                    } else {
                        "unique_name"
                    };
                    imported.write_record([p.as_str(), &local_name(i, p), kind, "size+md5"])?;
                }
                restored.insert(p.clone(), found);
            } else if let Some(extra) = &mut supplement {
                if let Some(found) = extra.restore(p, &dest, expected)? {
                    restored.insert(p.clone(), found);
                }
            }
        }
    }
    for (i, (p, expected)) in paths.iter().enumerate() {
        let name = local_name(i, p);
        let mut status = "planned";
        let mut check = "pending";
        let continued = switched.is_some();
        let mut protocol = if continued { "https" } else { method };
        let clock = Instant::now();
        let checkpoint = (resume && !restored.contains_key(p))
            .then(|| resume::Checkpoint::open(p, expected))
            .transpose()?;
        let prior = checkpoint.as_ref().map_or(0, |c| c.initial);
        // A failed client may have finished writing before it exited.
        // Preallocated length alone never establishes completeness.
        let cached = checkpoint
            .as_ref()
            .and_then(|cp| cp.verified_file(expected));
        let mut source_bytes = None;
        let mut did_retry = false;
        let result = if let Some(found) = restored.remove(p) {
            status = "reused";
            protocol = "local";
            Some(found)
        } else if let Some(source) = &cached {
            let dest = dir.join(&name);
            fs::copy(source, &dest)?;
            status = "reused";
            protocol = "local";
            Some(verify(&dest, expected)?)
        } else if blocked.is_some() {
            status = "planned";
            check = "not_attempted";
            None
        } else if fetch {
            // Session errors require a separate opt-in.
            // Never re-fetch a file that failed its integrity check.
            let attempt = if continued {
                download(v, protocol, p, &name, dir, expected, timeout, None)
            } else {
                let started = Instant::now();
                let fetch_once = |seconds| {
                    download(
                        v,
                        method,
                        p,
                        &name,
                        dir,
                        expected,
                        seconds,
                        checkpoint.as_ref(),
                    )
                };
                let primary = fetch_once(timeout).or_else(|error| {
                    let Some(reason @ Blocked::SessionAborted { .. }) =
                        error.downcast_ref::<Blocked>()
                    else {
                        return Err(error);
                    };
                    // A zero timeout is unlimited. Do not turn a spent deadline into zero.
                    let remaining = || {
                        Duration::from_secs(timeout)
                            .saturating_sub(started.elapsed())
                            .as_secs()
                    };
                    if !retry_peer || (timeout != 0 && remaining() < 3) {
                        return Err(error);
                    }
                    remove_partial(&dir.join(&name))?;
                    std::thread::sleep(Duration::from_secs(2));
                    let budget = remaining();
                    if timeout != 0 && budget == 0 {
                        return Err(error);
                    }
                    did_retry = true;
                    retried_files += 1;
                    retried = true;
                    let result = fetch_once(budget);
                    let outcome = match &result {
                        Ok(_) => "retrieved",
                        Err(e) => e.downcast_ref::<Blocked>().map_or("failed", |b| b.code()),
                    };
                    retries.write_record([
                        name.as_str(),
                        "peer_management_74",
                        reason.ssh_auth(),
                        outcome,
                    ])?;
                    result
                });
                source_bytes = checkpoint.as_ref().and_then(|cp| cp.transferred.get());
                primary.or_else(|error| {
                    let Some(reason) = error.downcast_ref::<Blocked>().copied().filter(|reason| {
                        fallback
                            && (session_fallback
                                || !matches!(
                                    reason,
                                    Blocked::SessionAborted { .. } | Blocked::SessionTimeout { .. }
                                ))
                    }) else {
                        if did_retry && !keep {
                            return Err(
                                format!("After one FASP retry for peer error 74: {error}").into()
                            );
                        }
                        return Err(error);
                    };
                    // Remove a partial output (including symlinks) before curl opens the path.
                    remove_partial(&dir.join(&name))?;
                    switched = Some(reason);
                    protocol = "https";
                    download(v, protocol, p, &name, dir, expected, timeout, None)
                })
            };
            match attempt {
                Ok(found) => {
                    status = "retrieved";
                    Some(found)
                }
                Err(e) if keep => {
                    status = "failed";
                    failed += 1;
                    blocked = e.downcast_ref::<Blocked>().copied();
                    // Network failures can be specific to one file or endpoint.
                    if matches!(
                        blocked,
                        Some(Blocked::SessionAborted { .. } | Blocked::SessionTimeout { .. })
                    ) {
                        session_failure = blocked.take();
                    }
                    check = if let Some(reason) = e.downcast_ref::<Blocked>() {
                        reason.code()
                    } else {
                        match e.to_string().as_str() {
                            "ENA MD5 mismatch" => "md5_mismatch",
                            "Missing or incorrect ENA file size" => "size_mismatch",
                            msg if msg.contains("timed out") => "timeout",
                            _ => "transfer_error",
                        }
                    };
                    *failures.entry(check).or_default() += 1;
                    None
                }
                Err(e) => return Err(e),
            }
        } else {
            None
        };
        let (actual, hash) = if let Some((size, digest)) = result {
            check = match (expected.bytes, expected.md5.as_ref()) {
                (Some(_), Some(_)) => "size+md5",
                (None, Some(_)) => "md5",
                (Some(_), None) => "size",
                _ => "no_reference",
            };
            if checkpoint.is_some() {
                completed.push((p, expected));
            }
            files.push(name.clone());
            (size.to_string(), digest)
        } else {
            missing.push((p, expected));
            (String::new(), String::new())
        };
        if stats {
            let elapsed = clock.elapsed();
            let attempted = matches!(status, "retrieved" | "failed");
            let ms = if attempted {
                format!("{:.3}", elapsed.as_secs_f64() * 1000.)
            } else {
                String::new()
            };
            let speed =
                if status == "retrieved" && prior == 0 && !elapsed.is_zero() && check == "size+md5"
                {
                    format!(
                        "{:.6}",
                        actual.parse::<f64>()? * 8. / elapsed.as_secs_f64() / 1e6
                    )
                } else {
                    String::new()
                };
            // Source bytes come from the last successful client, not the wire.
            // Never estimate savings from a preallocated file or across attempts.
            let (evidence, difference) = match (status, check, prior, did_retry, source_bytes) {
                ("reused", "size+md5", ..) => ("verified_local", None),
                ("retrieved", "size+md5", 0, ..) => ("fresh", None),
                ("retrieved", "size+md5", _, true, _) => ("multiple_attempts", None),
                ("retrieved", "size+md5", _, _, None) => ("unreported", None),
                ("retrieved", "size+md5", _, _, Some(0)) => ("zero_source", None),
                ("retrieved", "size+md5", _, _, Some(n)) => {
                    match actual.parse::<u64>()?.checked_sub(n) {
                        Some(0) => ("full_source", Some(0)),
                        Some(delta) => ("partial_source", Some(delta)),
                        None => ("excess_source", None),
                    }
                }
                _ => ("unverified", None),
            };
            timings.write_record([
                name.as_str(),
                protocol,
                status,
                &ms,
                if check == "size+md5" { &actual } else { "" },
                &speed,
                &prior.to_string(),
                &source_bytes.map(|n| n.to_string()).unwrap_or_default(),
                if did_retry { "yes" } else { "no" },
                evidence,
                &difference.map(|n| n.to_string()).unwrap_or_default(),
            ])?;
        }
        if protocol == "https" {
            if let Some(reason) = switched {
                switches.write_record([
                    name.as_str(),
                    reason.code(),
                    if continued {
                        "not_attempted"
                    } else {
                        reason.code()
                    },
                    protocol,
                    status,
                    check,
                    if continued {
                        "not_attempted"
                    } else {
                        reason.ssh_auth()
                    },
                ])?;
            }
        }
        if let Some(extra) = &supplement {
            let old = previous.as_ref().and_then(|z| z.names.get(p));
            let new = extra.names.get(p);
            let (idx, source) = match (old, new) {
                (Some(_), Some(_)) => (0, "both"),
                (Some(_), None) => (1, "previous"),
                (None, Some(_)) => (2, "retry"),
                _ if cached.is_some() => (5, "checkpoint"),
                _ if status == "retrieved" => (3, protocol),
                _ => (4, "missing"),
            };
            totals[idx] += 1;
            sources.write_record([
                p.as_str(),
                &name,
                // External archive paths can disclose private directory names.
                if external.is_some() && old.is_some() {
                    &name
                } else {
                    old.map_or("", String::as_str)
                },
                new.map_or("", String::as_str),
                source,
                status,
                check,
            ])?;
        }
        w.write_record([
            p.as_str(),
            &name,
            status,
            protocol,
            &expected.bytes.map(|n| n.to_string()).unwrap_or_default(),
            expected.md5.as_deref().unwrap_or(""),
            &actual,
            &hash,
            check,
        ])?;
    }
    if failed > 0 && files.len() == 1 {
        let reason = blocked.or(session_failure).map_or_else(
            || "All ENA transfers failed, no completed files".to_owned(),
            |cause| cause.to_string(),
        );
        let breakdown = failures
            .iter()
            .map(|(code, count)| format!("{code}={count}"))
            .collect::<Vec<_>>()
            .join(", ");
        let total = paths.len();
        let skipped = total - failed;
        return Err(format!("{reason} Batch: attempted={failed}/{total}, not_attempted={skipped}, retried_files={retried_files}, {breakdown}").into());
    }
    if (keep || previous.is_some()) && !missing.is_empty() {
        let mut header = vec![format!("{group}_ftp")];
        if missing[0].1.bytes.is_some() {
            header.push(format!("{group}_bytes"))
        }
        if missing[0].1.md5.is_some() {
            header.push(format!("{group}_md5"))
        }
        retry.write_record(header)?;
        for (p, e) in missing {
            let mut row = vec![ftp_location(p)];
            if let Some(n) = e.bytes {
                row.push(n.to_string())
            }
            if let Some(md) = &e.md5 {
                row.push(md.clone())
            }
            retry.write_record(row)?;
        }
        fs::write(dir.join("retry.tsv"), retry.into_inner()?)?;
        files.push("retry.tsv".into());
    }
    if external.is_some() {
        fs::write(dir.join("import.tsv"), imported.into_inner()?)?;
        files.push("import.tsv".into());
    }
    if stats {
        fs::write(dir.join("transfer-stats.tsv"), timings.into_inner()?)?;
        files.push("transfer-stats.tsv".into());
    }
    if retried {
        fs::write(dir.join("fasp-retry.tsv"), retries.into_inner()?)?;
        files.push("fasp-retry.tsv".into());
    }
    if switched.is_some() {
        fs::write(dir.join("fallback.tsv"), switches.into_inner()?)?;
        files.push("fallback.tsv".into());
    }
    fs::write(dir.join("manifest.tsv"), w.into_inner()?)?;
    if catalog {
        files.extend([
            "catalog.tsv".into(),
            "runs.tsv".into(),
            "run-files.tsv".into(),
        ]);
    }
    if v["expand-accessions"] == true {
        files.extend([
            "accessions.tsv".into(),
            "accession-runs.tsv".into(),
            "metadata.tsv".into(),
            "run-ids.txt".into(),
        ]);
    }
    if supplement.is_some() {
        fs::write(dir.join("sources.tsv"), sources.into_inner()?)?;
        files.push("sources.tsv".into());
        let mut summary = writer();
        let mut header = vec![
            "both",
            "previous_only",
            "retry_only",
            "downloaded",
            "missing",
            "total",
        ];
        let mut counts = totals[..5].to_vec();
        counts.push(paths.len());
        if resume {
            header.push("checkpoint");
            counts.push(totals[5]);
        }
        summary.write_record(header)?;
        summary.serialize(counts)?;
        fs::write(dir.join("merge.tsv"), summary.into_inner()?)?;
        files.push("merge.tsv".into());
    }
    pack(dir, &files, out)?;
    // Do not hold one descriptor per item for long batches. Re-lock and
    // recheck before clearing, leaving busy or newly partial files intact.
    for (p, expected) in completed {
        if let Ok(cp) = resume::Checkpoint::open(p, expected) {
            if cp.verified_file(expected).is_some() {
                let _ = cp.clear();
            }
        }
    }
    Ok(())
}
fn local_name(i: usize, p: &str) -> String {
    format!("{:05}-{}", i + 1, p.rsplit('/').next().unwrap())
}
