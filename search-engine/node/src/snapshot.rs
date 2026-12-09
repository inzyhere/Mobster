use crate::{identity::NodeIdentity, snapshot_storage::SnapshotStorage};
use anyhow::{Context, Result, anyhow, bail};
use rusqlite::Connection;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    path::{Path, PathBuf},
    time::{SystemTime, UNIX_EPOCH},
};
use uuid::Uuid;

const SNAPSHOT_FORMAT: u32 = 1;
const MAX_MANIFEST_BYTES: u64 = 2 * 1024 * 1024;
const MAX_RESTORED_FILE_BYTES: u64 = 50 * 1024 * 1024 * 1024;
const SNAPSHOT_FILES: &[&str] = &[
    "node-ed25519.key",
    "crawl.warc.gz",
    "frontier.sqlite",
    "peers.sqlite",
    "common-crawl-import.sqlite",
];

#[derive(Debug, Clone, Serialize, Deserialize)]
struct SnapshotObject {
    path: String,
    key: String,
    size: u64,
    sha256: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct SnapshotManifest {
    format_version: u32,
    node_id: String,
    created_at: u64,
    objects: Vec<SnapshotObject>,
}

#[derive(Debug, Serialize, Deserialize)]
struct LatestPointer {
    manifest_key: String,
}

fn unix_now() -> Result<u64> {
    Ok(SystemTime::now().duration_since(UNIX_EPOCH)
        .context("system clock is before Unix epoch")?.as_secs())
}

fn sha256_file(path: &Path) -> Result<(u64, String)> {
    let mut file = File::open(path).with_context(|| format!("open {}", path.display()))?;
    let mut hasher = Sha256::new();
    let mut size = 0u64;
    let mut buffer = [0u8; 64 * 1024];
    loop {
        let count = file.read(&mut buffer)?;
        if count == 0 { break; }
        size = size.checked_add(count as u64).ok_or_else(|| anyhow!("file size overflow"))?;
        hasher.update(&buffer[..count]);
    }
    Ok((size, format!("{:x}", hasher.finalize())))
}

fn lock_warc_shared(data_dir: &Path) -> Result<Option<File>> {
    let archive = data_dir.join("crawl.warc.gz");
    if !archive.exists() { return Ok(None); }
    let mut lock_name = archive.as_os_str().to_os_string();
    lock_name.push(".lock");
    let lock_path = PathBuf::from(lock_name);
    let file = OpenOptions::new().create(true).read(true).write(true).open(&lock_path)
        .with_context(|| format!("open WARC lock {}", lock_path.display()))?;
    use fs2::FileExt;
    file.lock_shared().context("acquire shared WARC snapshot lock")?;
    Ok(Some(file))
}

fn sqlite_consistent_copy(source: &Path, destination: &Path) -> Result<()> {
    if !source.is_file() { return Ok(()); }
    if destination.exists() { fs::remove_file(destination)?; }
    let source_connection = Connection::open(source)
        .with_context(|| format!("open SQLite database {}", source.display()))?;
    source_connection.busy_timeout(std::time::Duration::from_secs(15))?;
    let destination_text = destination.to_str()
        .ok_or_else(|| anyhow!("snapshot path is not valid UTF-8"))?;
    source_connection.execute("VACUUM INTO ?1", [destination_text])
        .with_context(|| format!("create consistent SQLite snapshot {}", destination.display()))?;
    Ok(())
}

fn validate_relative_path(path: &str) -> Result<()> {
    if !SNAPSHOT_FILES.contains(&path) || path.contains('/') || path.contains(char::from(92)) {
        bail!("snapshot manifest contains an unsupported file path");
    }
    Ok(())
}

/// Upload an immutable, checksummed snapshot. The latest pointer is published
/// only after every object and the manifest have uploaded successfully.
pub async fn upload(data_dir: &Path) -> Result<()> {
    let storage = SnapshotStorage::from_env()?;
    fs::create_dir_all(data_dir)?;
    let identity = NodeIdentity::load_or_create(data_dir)?;
    let node_id = identity.node_id();
    let created_at = unix_now()?;
    let snapshot_id = format!("{}-{}", created_at, Uuid::new_v4());
    let prefix = format!("nodes/{}/snapshots/{}", node_id, snapshot_id);
    let staging = data_dir.join(format!(".snapshot-stage-{}", Uuid::new_v4()));
    fs::create_dir(&staging)?;

    let result = async {
        let _archive_lock = lock_warc_shared(data_dir)?;
        let mut staged_paths = Vec::new();
        for name in SNAPSHOT_FILES {
            let source = data_dir.join(name);
            if !source.is_file() { continue; }
            let staged = staging.join(name);
            if name.ends_with(".sqlite") {
                sqlite_consistent_copy(&source, &staged)?;
            } else {
                fs::copy(&source, &staged)
                    .with_context(|| format!("stage snapshot file {}", name))?;
            }
            if name == "node-ed25519.key" {
                #[cfg(unix)]
                {
                    use std::os::unix::fs::PermissionsExt;
                    fs::set_permissions(&staged, fs::Permissions::from_mode(0o600))?;
                }
            }
            staged_paths.push((name.to_string(), staged));
        }
        // Release the archive lock before any network transfer; crawling may resume
        // while the immutable staged copy is uploaded.
        drop(_archive_lock);

        if !staged_paths.iter().any(|(name, _)| name == "node-ed25519.key") {
            bail!("snapshot cannot be created without the node identity");
        }

        let mut objects = Vec::new();
        for (name, path) in &staged_paths {
            let (size, sha256) = sha256_file(path)?;
            if size > MAX_RESTORED_FILE_BYTES { bail!("snapshot file exceeds configured size limit"); }
            let key = format!("{}/{}", prefix, name);
            storage.upload_file(&key, path).await?;
            objects.push(SnapshotObject { path: name.clone(), key, size, sha256 });
        }

        let manifest = SnapshotManifest {
            format_version: SNAPSHOT_FORMAT,
            node_id: node_id.clone(),
            created_at,
            objects,
        };
        let manifest_bytes = serde_json::to_vec(&manifest)?;
        let manifest_path = staging.join("manifest.json");
        fs::write(&manifest_path, &manifest_bytes)?;
        let manifest_key = format!("{}/manifest.json", prefix);
        storage.upload_file(&manifest_key, &manifest_path).await?;

        let pointer = LatestPointer { manifest_key };
        let pointer_path = staging.join("latest.json");
        fs::write(&pointer_path, serde_json::to_vec(&pointer)?)?;
        storage.upload_file(&format!("nodes/{}/latest.json", node_id), &pointer_path).await?;
        Ok::<(), anyhow::Error>(())
    }.await;

    let _ = fs::remove_dir_all(&staging);
    result
}

/// Restore the latest snapshot for the node identity currently stored locally.
/// Restore is refused into a non-empty data directory to avoid mixing generations.
pub async fn restore_latest(data_dir: &Path, node_id: &str) -> Result<()> {
    let storage = SnapshotStorage::from_env()?;
    fs::create_dir_all(data_dir)?;
    if node_id.len() != 64 || !node_id.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase()) {
        bail!("node ID must be a lowercase 64-character SHA-256 fingerprint");
    }
    let local_identity_path = data_dir.join("node-ed25519.key");

    let staging = data_dir.join(format!(".snapshot-restore-{}", Uuid::new_v4()));
    fs::create_dir(&staging)?;
    let result = async {
        let pointer_path = staging.join("latest.json");
        storage.download_file(&format!("nodes/{}/latest.json", node_id), &pointer_path).await?;
        let pointer_bytes = fs::read(&pointer_path)?;
        if pointer_bytes.len() as u64 > MAX_MANIFEST_BYTES { bail!("latest pointer is oversized"); }
        let pointer: LatestPointer = serde_json::from_slice(&pointer_bytes)?;
        if !pointer.manifest_key.starts_with(&format!("nodes/{}/snapshots/", node_id))
            || !pointer.manifest_key.ends_with("/manifest.json")
            || pointer.manifest_key.contains("..")
            || pointer.manifest_key.contains(char::from(92))
        {
            bail!("latest pointer contains an invalid manifest key");
        }

        let manifest_path = staging.join("manifest.json");
        storage.download_file(&pointer.manifest_key, &manifest_path).await?;
        let manifest_bytes = fs::read(&manifest_path)?;
        if manifest_bytes.len() as u64 > MAX_MANIFEST_BYTES { bail!("snapshot manifest is oversized"); }
        let manifest: SnapshotManifest = serde_json::from_slice(&manifest_bytes)?;
        if manifest.format_version != SNAPSHOT_FORMAT || manifest.node_id != node_id {
            bail!("snapshot format or node identity does not match");
        }
        if manifest.objects.is_empty() || manifest.objects.len() > SNAPSHOT_FILES.len() {
            bail!("snapshot manifest object count is invalid");
        }

        let snapshot_prefix = pointer.manifest_key.strip_suffix("/manifest.json")
            .ok_or_else(|| anyhow!("snapshot manifest key is malformed"))?;
        let mut seen = std::collections::HashSet::new();
        for object in &manifest.objects {
            validate_relative_path(&object.path)?;
            let expected_key = format!("{}/{}", snapshot_prefix, object.path);
            if !seen.insert(object.path.clone())
                || object.key != expected_key
                || object.size > MAX_RESTORED_FILE_BYTES
            {
                bail!("snapshot manifest contains an invalid object");
            }
            let target = staging.join(&object.path);
            storage.download_file(&object.key, &target).await?;
            let (actual_size, actual_hash) = sha256_file(&target)?;
            if actual_size != object.size || actual_hash != object.sha256 {
                bail!("snapshot integrity check failed for {}", object.path);
            }
        }

        if !seen.contains("node-ed25519.key") {
            bail!("snapshot does not contain the node identity");
        }
        if fs::read_dir(data_dir)?.any(|entry| {
            entry.map(|entry| entry.file_name() != staging.file_name().unwrap_or_default())
                .unwrap_or(true)
        }) {
            bail!("restore target is not empty; refusing to mix snapshot data with existing files");
        }

        // Publish only after every object has downloaded and passed its hash check.
        // Track each move so ordinary filesystem/permission/identity errors roll
        // the target back to its original empty state instead of leaving a
        // half-restored node that could accidentally generate a new identity.
        let mut published = Vec::<PathBuf>::new();
        let publish_result = (|| -> Result<()> {
            for name in SNAPSHOT_FILES {
                let source = staging.join(name);
                if source.is_file() {
                    let destination = data_dir.join(name);
                    fs::rename(&source, &destination)
                        .with_context(|| format!("publish restored snapshot file {}", name))?;
                    published.push(destination);
                }
            }
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                fs::set_permissions(&local_identity_path, fs::Permissions::from_mode(0o600))?;
            }
            let restored_identity = NodeIdentity::load(&local_identity_path)?;
            if restored_identity.node_id() != node_id {
                bail!("restored private identity does not match snapshot node ID");
            }
            Ok(())
        })();
        if let Err(error) = publish_result {
            for path in published.iter().rev() {
                if let Err(cleanup_error) = fs::remove_file(path) {
                    return Err(anyhow!(
                        "snapshot restore failed ({error}); rollback also failed for {}: {cleanup_error}",
                        path.display()
                    ));
                }
            }
            return Err(error).context("restore publication rolled back");
        }
        Ok::<(), anyhow::Error>(())
    }.await;

    let _ = fs::remove_dir_all(&staging);
    result
}
