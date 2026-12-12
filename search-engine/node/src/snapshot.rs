use crate::{identity::NodeIdentity, snapshot_storage::SnapshotStorage};
use anyhow::{Context, Result, anyhow, bail};
use aes_gcm::{Aes256Gcm, KeyInit, Nonce, aead::{Aead, Payload}};
use rand_core::{OsRng, RngCore};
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

const SNAPSHOT_FORMAT: u32 = 4;
const PREVIOUS_SNAPSHOT_FORMAT: u32 = 3;
const MAX_MANIFEST_BYTES: u64 = 2 * 1024 * 1024;
const MAX_RESTORED_FILE_BYTES: u64 = 10 * 1024 * 1024 * 1024;
const MAX_ENCRYPTED_FILE_BYTES: u64 = MAX_RESTORED_FILE_BYTES + 1024 * 1024;
const ENCRYPTION_CHUNK_BYTES: usize = 1024 * 1024;
const ENCRYPTION_MAGIC: &[u8; 8] = b"MOBENC01";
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
    #[serde(default)]
    encryption_key_id: Option<String>,
    signature: String,
}

#[derive(Serialize)]
struct SnapshotManifestSigningPayload<'a> {
    format_version: u32,
    node_id: &'a str,
    created_at: u64,
    objects: &'a [SnapshotObject],
    #[serde(skip_serializing_if = "Option::is_none")]
    encryption_key_id: Option<&'a str>,
}

fn manifest_signing_bytes(
    format_version: u32,
    node_id: &str,
    created_at: u64,
    objects: &[SnapshotObject],
    encryption_key_id: Option<&str>,
) -> Result<Vec<u8>> {
    Ok(serde_json::to_vec(&SnapshotManifestSigningPayload {
        format_version,
        node_id,
        created_at,
        objects,
        encryption_key_id,
    })?)
}

fn encode_signature(signature: &[u8; 64]) -> String {
    let mut encoded = String::with_capacity(128);
    for byte in signature {
        use std::fmt::Write as _;
        let _ = write!(&mut encoded, "{byte:02x}");
    }
    encoded
}

fn decode_signature(value: &str) -> Result<[u8; 64]> {
    if value.len() != 128 || !value.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase()) {
        bail!("snapshot manifest signature encoding is invalid");
    }
    let mut signature = [0u8; 64];
    for (index, pair) in value.as_bytes().chunks_exact(2).enumerate() {
        let high = (pair[0] as char).to_digit(16).ok_or_else(|| anyhow!("invalid signature hex"))? as u8;
        let low = (pair[1] as char).to_digit(16).ok_or_else(|| anyhow!("invalid signature hex"))? as u8;
        signature[index] = (high << 4) | low;
    }
    Ok(signature)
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

fn key_id(key: &[u8; 32]) -> String {
    format!("{:x}", Sha256::digest(key))
}

fn parse_key_hex(value: &str) -> Result<[u8; 32]> {
    if value.len() != 64 || !value.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase()) {
        bail!("snapshot encryption keys must be 64 lowercase hexadecimal characters");
    }
    let mut key = [0u8; 32];
    for (index, pair) in value.as_bytes().chunks_exact(2).enumerate() {
        let high = (pair[0] as char).to_digit(16).ok_or_else(|| anyhow!("invalid encryption key hex"))? as u8;
        let low = (pair[1] as char).to_digit(16).ok_or_else(|| anyhow!("invalid encryption key hex"))? as u8;
        key[index] = (high << 4) | low;
    }
    Ok(key)
}

fn snapshot_encryption_key() -> Result<[u8; 32]> {
    let value = std::env::var("MOBSTER_SNAPSHOT_ENCRYPTION_KEY")
        .context("MOBSTER_SNAPSHOT_ENCRYPTION_KEY must be configured for snapshot encryption")?;
    parse_key_hex(&value)
}

fn resolve_snapshot_decryption_key(
    expected_id: &str,
    active: &[u8; 32],
    keyring_json: Option<&str>,
) -> Result<[u8; 32]> {
    if expected_id.len() != 64 || !expected_id.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase()) {
        bail!("snapshot manifest encryption key ID is invalid");
    }
    if key_id(active) == expected_id { return Ok(*active); }
    let raw = keyring_json.ok_or_else(|| anyhow!(
        "snapshot requires an older key; configure MOBSTER_SNAPSHOT_DECRYPTION_KEYS with the retained keyring"
    ))?;
    let entries: std::collections::HashMap<String, String> = serde_json::from_str(raw)
        .context("MOBSTER_SNAPSHOT_DECRYPTION_KEYS must be a JSON object mapping SHA-256 key IDs to lowercase hex keys")?;
    let encoded = entries.get(expected_id)
        .ok_or_else(|| anyhow!("no configured snapshot decryption key matches manifest key ID {}", expected_id))?;
    let key = parse_key_hex(encoded)?;
    if key_id(&key) != expected_id { bail!("snapshot keyring entry does not match its key ID"); }
    Ok(key)
}

fn snapshot_decryption_key(expected_id: &str) -> Result<[u8; 32]> {
    let active = snapshot_encryption_key()?;
    let raw = std::env::var("MOBSTER_SNAPSHOT_DECRYPTION_KEYS").ok();
    resolve_snapshot_decryption_key(expected_id, &active, raw.as_deref())
}

fn chunk_aad(path: &str, counter: u32, length: u32) -> Vec<u8> {
    let mut aad = Vec::with_capacity(path.len() + 8);
    aad.extend_from_slice(path.as_bytes());
    aad.extend_from_slice(&counter.to_be_bytes());
    aad.extend_from_slice(&length.to_be_bytes());
    aad
}

/// Encrypts in bounded 1 MiB chunks; each chunk has an independent GCM tag.
/// The authenticated zero-length final record detects truncation.
fn encrypt_snapshot_file(source: &Path, destination: &Path, logical_path: &str, key: &[u8; 32]) -> Result<()> {
    let cipher = Aes256Gcm::new_from_slice(key).map_err(|_| anyhow!("invalid AES-256-GCM key"))?;
    let mut input = File::open(source)?;
    let mut output = File::create(destination)?;
    output.write_all(ENCRYPTION_MAGIC)?;
    let mut counter = 0u32;
    let mut buffer = vec![0u8; ENCRYPTION_CHUNK_BYTES];

    loop {
        let count = input.read(&mut buffer)?;
        let length = u32::try_from(count).context("snapshot encryption chunk length overflow")?;
        let mut nonce_bytes = [0u8; 12];
        OsRng.fill_bytes(&mut nonce_bytes);
        let aad = chunk_aad(logical_path, counter, length);
        let encrypted = cipher.encrypt(
            Nonce::from_slice(&nonce_bytes),
            Payload { msg: &buffer[..count], aad: &aad },
        ).map_err(|_| anyhow!("snapshot encryption failed"))?;
        output.write_all(&length.to_be_bytes())?;
        output.write_all(&nonce_bytes)?;
        output.write_all(&encrypted)?;
        counter = counter.checked_add(1).ok_or_else(|| anyhow!("snapshot encryption chunk counter overflow"))?;
        if count == 0 { break; }
    }
    output.sync_all()?;
    Ok(())
}

fn decrypt_snapshot_file(source: &Path, destination: &Path, logical_path: &str, key: &[u8; 32]) -> Result<()> {
    let cipher = Aes256Gcm::new_from_slice(key).map_err(|_| anyhow!("invalid AES-256-GCM key"))?;
    let mut input = File::open(source)?;
    let mut magic = [0u8; 8];
    input.read_exact(&mut magic).context("read encrypted snapshot header")?;
    if &magic != ENCRYPTION_MAGIC {
        bail!("snapshot object is not in the encrypted format");
    }
    let mut output = File::create(destination)?;
    let mut counter = 0u32;
    let mut total_plaintext = 0u64;

    loop {
        let mut length_bytes = [0u8; 4];
        input.read_exact(&mut length_bytes).context("encrypted snapshot is truncated before final record")?;
        let length = u32::from_be_bytes(length_bytes);
        if length as usize > ENCRYPTION_CHUNK_BYTES {
            bail!("encrypted snapshot chunk exceeds configured limit");
        }
        let mut nonce_bytes = [0u8; 12];
        input.read_exact(&mut nonce_bytes).context("encrypted snapshot nonce is truncated")?;
        let encrypted_length = length as usize + 16;
        let mut encrypted = vec![0u8; encrypted_length];
        input.read_exact(&mut encrypted).context("encrypted snapshot chunk is truncated")?;
        let aad = chunk_aad(logical_path, counter, length);
        let plaintext = cipher.decrypt(
            Nonce::from_slice(&nonce_bytes),
            Payload { msg: &encrypted, aad: &aad },
        ).map_err(|_| anyhow!("snapshot authentication failed for {}", logical_path))?;

        if length == 0 {
            if !plaintext.is_empty() {
                bail!("encrypted snapshot final record is invalid");
            }
            let mut trailing = [0u8; 1];
            if input.read(&mut trailing)? != 0 {
                bail!("encrypted snapshot contains trailing data");
            }
            break;
        }
        if plaintext.len() != length as usize {
            bail!("decrypted snapshot chunk length is invalid");
        }
        total_plaintext = total_plaintext.checked_add(plaintext.len() as u64)
            .ok_or_else(|| anyhow!("decrypted snapshot size overflow"))?;
        if total_plaintext > MAX_RESTORED_FILE_BYTES {
            bail!("decrypted snapshot file exceeds configured size limit");
        }
        output.write_all(&plaintext)?;
        counter = counter.checked_add(1).ok_or_else(|| anyhow!("snapshot decryption chunk counter overflow"))?;
    }
    output.sync_all()?;
    Ok(())
}

fn lock_warc_shared(data_dir: &Path) -> Result<File> {
    let archive = data_dir.join("crawl.warc.gz");
    // Always lock the stable sidecar, even before the archive exists. The
    // first append creates the archive while holding this same sidecar lock.
    let mut lock_name = archive.as_os_str().to_os_string();
    lock_name.push(".lock");
    let lock_path = PathBuf::from(lock_name);
    let file = OpenOptions::new().create(true).read(true).write(true).open(&lock_path)
        .with_context(|| format!("open WARC lock {}", lock_path.display()))?;
    use fs2::FileExt;
    file.lock_shared().context("acquire shared WARC snapshot lock")?;
    Ok(file)
}

fn lock_snapshot_upload(data_dir: &Path) -> Result<File> {
    let parent = data_dir.parent()
        .filter(|path| !path.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    let directory_name = data_dir.file_name()
        .ok_or_else(|| anyhow!("snapshot data directory must have a final path component"))?;
    let mut lock_name = directory_name.to_os_string();
    lock_name.push(".snapshot-upload.lock");
    let lock_path = parent.join(lock_name);
    let file = OpenOptions::new()
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(&lock_path)
        .with_context(|| format!("open snapshot upload lock {}", lock_path.display()))?;
    use fs2::FileExt;
    file.lock_exclusive().context("acquire exclusive snapshot upload lock")?;
    Ok(file)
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

#[cfg(test)]
mod snapshot_encryption_tests {
    use super::*;
    use tempfile::tempdir;

    #[test]
    fn key_rotation_restores_old_snapshots_and_fails_closed() {
        let old_key = [0x11u8; 32];
        let new_key = [0x22u8; 32];
        let old_id = key_id(&old_key);
        let new_id = key_id(&new_key);
        let keyring = serde_json::json!({(old_id.clone()): format!("{:02x}", 0x11).repeat(32)}).to_string();

        assert_eq!(resolve_snapshot_decryption_key(&new_id, &new_key, None).unwrap(), new_key);
        assert_eq!(resolve_snapshot_decryption_key(&old_id, &new_key, Some(&keyring)).unwrap(), old_key);
        assert!(resolve_snapshot_decryption_key(&old_id, &new_key, None).is_err());
        assert!(resolve_snapshot_decryption_key(&old_id, &new_key, Some("{}")).is_err());

        let mismatched = serde_json::json!({(old_id.clone()): format!("{:02x}", 0x33).repeat(32)}).to_string();
        assert!(resolve_snapshot_decryption_key(&old_id, &new_key, Some(&mismatched)).is_err());
    }

    #[test]
    fn legacy_v3_manifest_without_key_id_keeps_its_signed_payload_shape() {
        let object = SnapshotObject {
            path: "frontier.sqlite".into(),
            key: "nodes/id/snapshots/generation/frontier.sqlite".into(),
            size: 12,
            sha256: "ab".repeat(32),
        };
        let legacy_json = serde_json::json!({
            "format_version": 3,
            "node_id": "node",
            "created_at": 123,
            "objects": [object],
            "signature": "00".repeat(64)
        });
        let manifest: SnapshotManifest = serde_json::from_value(legacy_json).unwrap();
        assert_eq!(manifest.encryption_key_id, None);
        let payload = manifest_signing_bytes(
            PREVIOUS_SNAPSHOT_FORMAT, &manifest.node_id, manifest.created_at,
            &manifest.objects, manifest.encryption_key_id.as_deref()
        ).unwrap();
        let value: serde_json::Value = serde_json::from_slice(&payload).unwrap();
        assert!(value.get("encryption_key_id").is_none());
    }

    #[test]
    fn encrypted_snapshot_round_trips_and_authenticates_chunks() {
        let directory = tempdir().unwrap();
        let source = directory.path().join("source.warc");
        let encrypted = directory.path().join("source.warc.enc");
        let restored = directory.path().join("restored.warc");
        let content = vec![b'R'; ENCRYPTION_CHUNK_BYTES + 37];
        fs::write(&source, &content).unwrap();
        let key = [0x5au8; 32];

        encrypt_snapshot_file(&source, &encrypted, "crawl.warc.gz", &key).unwrap();
        decrypt_snapshot_file(&encrypted, &restored, "crawl.warc.gz", &key).unwrap();
        assert_eq!(fs::read(&restored).unwrap(), content);

        assert!(decrypt_snapshot_file(&encrypted, &restored, "frontier.sqlite", &key).is_err());
        let mut tampered = fs::read(&encrypted).unwrap();
        let last = tampered.len() - 1;
        tampered[last] ^= 1;
        fs::write(&encrypted, tampered).unwrap();
        assert!(decrypt_snapshot_file(&encrypted, &restored, "crawl.warc.gz", &key).is_err());
    }

    #[test]
    fn encrypted_snapshot_rejects_truncation_and_wrong_keys() {
        let directory = tempdir().unwrap();
        let source = directory.path().join("source");
        let encrypted = directory.path().join("source.enc");
        let restored = directory.path().join("restored");
        fs::write(&source, b"private snapshot data").unwrap();
        encrypt_snapshot_file(&source, &encrypted, "frontier.sqlite", &[1u8; 32]).unwrap();

        assert!(decrypt_snapshot_file(&encrypted, &restored, "frontier.sqlite", &[2u8; 32]).is_err());
        let mut bytes = fs::read(&encrypted).unwrap();
        bytes.truncate(bytes.len() - 1);
        fs::write(&encrypted, bytes).unwrap();
        assert!(decrypt_snapshot_file(&encrypted, &restored, "frontier.sqlite", &[1u8; 32]).is_err());
    }
}

#[cfg(test)]
mod manifest_signature_tests {
    use super::*;
    use tempfile::tempdir;

    #[test]
    fn manifest_signature_authenticates_snapshot_metadata_and_objects() {
        let directory = tempdir().unwrap();
        let identity = NodeIdentity::load_or_create(directory.path()).unwrap();
        let object = SnapshotObject {
            path: "frontier.sqlite".into(),
            key: format!("nodes/{}/snapshots/generation/frontier.sqlite", identity.node_id()),
            size: 12,
            sha256: "ab".repeat(32),
        };
        let bytes = manifest_signing_bytes(SNAPSHOT_FORMAT, &identity.node_id(), 123, &[object.clone()], Some(&"a".repeat(64))).unwrap();
        let signature = identity.sign(&bytes);
        NodeIdentity::verify(&identity.public_key_bytes(), &bytes, &signature).unwrap();

        let tampered = manifest_signing_bytes(SNAPSHOT_FORMAT, &identity.node_id(), 124, &[object], Some(&"a".repeat(64))).unwrap();
        assert!(NodeIdentity::verify(&identity.public_key_bytes(), &tampered, &signature).is_err());
    }

    #[test]
    fn manifest_signature_encoding_rejects_malformed_values() {
        assert!(decode_signature("not-a-signature").is_err());
        assert!(decode_signature(&"A".repeat(128)).is_err());
        let encoded = encode_signature(&[7u8; 64]);
        assert_eq!(decode_signature(&encoded).unwrap(), [7u8; 64]);
    }
}

/// Upload an immutable, checksummed snapshot. The latest pointer is published
/// only after every object and the manifest have uploaded successfully.
pub async fn upload(data_dir: &Path) -> Result<()> {
    let storage = SnapshotStorage::from_env()?;
    let encryption_key = snapshot_encryption_key()?;
    let encryption_key_id = key_id(&encryption_key);
    fs::create_dir_all(data_dir)?;
    // Serialize the complete snapshot transaction, including latest.json
    // publication, across scheduler/manual invocations sharing this data dir.
    let _upload_lock = lock_snapshot_upload(data_dir)?;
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
            if *name == "node-ed25519.key" {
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

        if !staged_paths.iter().any(|(name, _)| *name == "node-ed25519.key") {
            bail!("snapshot cannot be created without the node identity");
        }

        let mut objects = Vec::new();
        for (name, path) in &staged_paths {
            let encrypted_path = staging.join(format!("{}.enc", name));
            encrypt_snapshot_file(path, &encrypted_path, name, &encryption_key)?;
            let (size, sha256) = sha256_file(&encrypted_path)?;
            if size > MAX_ENCRYPTED_FILE_BYTES { bail!("encrypted snapshot file exceeds configured size limit"); }
            let key = format!("{}/{}", prefix, name);
            storage.upload_file(&key, &encrypted_path).await?;
            objects.push(SnapshotObject { path: name.clone(), key, size, sha256 });
            fs::remove_file(&encrypted_path)?;
        }

        let signing_bytes = manifest_signing_bytes(
            SNAPSHOT_FORMAT,
            &node_id,
            created_at,
            &objects,
            Some(&encryption_key_id),
        )?;
        let manifest = SnapshotManifest {
            format_version: SNAPSHOT_FORMAT,
            node_id: node_id.clone(),
            created_at,
            signature: encode_signature(&identity.sign(&signing_bytes)),
            objects,
            encryption_key_id: Some(encryption_key_id),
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
/// All files are verified in a sibling staging directory, then published as one
/// directory rename. This avoids exposing a partially restored set of node files.
pub async fn restore_latest(data_dir: &Path, node_id: &str) -> Result<()> {
    let storage = SnapshotStorage::from_env()?;
    if node_id.len() != 64 || !node_id.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase()) {
        bail!("node ID must be a lowercase 64-character SHA-256 fingerprint");
    }

    let parent = data_dir.parent()
        .filter(|path| !path.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    let directory_name = data_dir.file_name()
        .ok_or_else(|| anyhow!("restore target must have a final directory name"))?;
    fs::create_dir_all(parent)?;

    // Serialize restores targeting the same data directory. Without this stable
    // sibling lock, two processes could both pass the empty-target check and race
    // to publish different snapshot generations.
    let mut lock_name = directory_name.to_os_string();
    lock_name.push(".snapshot-restore.lock");
    let lock_path = parent.join(lock_name);
    let restore_lock = OpenOptions::new()
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(&lock_path)
        .with_context(|| format!("open snapshot restore lock {}", lock_path.display()))?;
    use fs2::FileExt;
    restore_lock.lock_exclusive().context("acquire exclusive snapshot restore lock")?;

    // Never replace an existing non-empty data directory. This check is repeated
    // immediately before publication to catch accidental concurrent initialization.
    if data_dir.exists() && fs::read_dir(data_dir)?.next().is_some() {
        bail!("restore target is not empty; refusing to mix snapshot data with existing files");
    }

    let staging_root = parent.join(format!(
        ".{}.snapshot-restore-{}",
        directory_name.to_string_lossy(),
        Uuid::new_v4()
    ));
    let payload = staging_root.join("payload");
    fs::create_dir_all(&payload)?;

    let result = async {
        let pointer_path = staging_root.join("latest.json");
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

        let manifest_path = staging_root.join("manifest.json");
        storage.download_file(&pointer.manifest_key, &manifest_path).await?;
        let manifest_bytes = fs::read(&manifest_path)?;
        if manifest_bytes.len() as u64 > MAX_MANIFEST_BYTES { bail!("snapshot manifest is oversized"); }
        let manifest: SnapshotManifest = serde_json::from_slice(&manifest_bytes)?;
        if ![PREVIOUS_SNAPSHOT_FORMAT, SNAPSHOT_FORMAT].contains(&manifest.format_version) || manifest.node_id != node_id {
            bail!("snapshot format or node identity does not match");
        }
        if manifest.objects.is_empty() || manifest.objects.len() > SNAPSHOT_FILES.len() {
            bail!("snapshot manifest object count is invalid");
        }

        let decryption_key = if manifest.format_version == PREVIOUS_SNAPSHOT_FORMAT {
            if manifest.encryption_key_id.is_some() { bail!("legacy snapshot unexpectedly contains a key ID"); }
            snapshot_encryption_key()?
        } else {
            let id = manifest.encryption_key_id.as_deref()
                .ok_or_else(|| anyhow!("encrypted snapshot manifest is missing its key ID"))?;
            snapshot_decryption_key(id)?
        };

        let snapshot_prefix = pointer.manifest_key.strip_suffix("/manifest.json")
            .ok_or_else(|| anyhow!("snapshot manifest key is malformed"))?;
        let mut seen = std::collections::HashSet::new();
        for object in &manifest.objects {
            validate_relative_path(&object.path)?;
            let expected_key = format!("{}/{}", snapshot_prefix, object.path);
            if !seen.insert(object.path.clone())
                || object.key != expected_key
                || object.size > MAX_ENCRYPTED_FILE_BYTES
            {
                bail!("snapshot manifest contains an invalid object");
            }
            let encrypted_target = staging_root.join(format!("{}.enc", object.path));
            storage.download_file(&object.key, &encrypted_target).await?;
            let (actual_size, actual_hash) = sha256_file(&encrypted_target)?;
            if actual_size != object.size || actual_hash != object.sha256 {
                bail!("snapshot integrity check failed for {}", object.path);
            }
            let target = payload.join(&object.path);
            decrypt_snapshot_file(&encrypted_target, &target, &object.path, &decryption_key)?;
            fs::remove_file(&encrypted_target)?;
        }

        let identity_path = payload.join("node-ed25519.key");
        if !seen.contains("node-ed25519.key") {
            bail!("snapshot does not contain the node identity");
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&identity_path, fs::Permissions::from_mode(0o600))?;
        }
        let restored_identity = NodeIdentity::load(&identity_path)?;
        if restored_identity.node_id() != node_id {
            bail!("restored private identity does not match snapshot node ID");
        }
        let signing_bytes = manifest_signing_bytes(
            manifest.format_version,
            &manifest.node_id,
            manifest.created_at,
            &manifest.objects,
            manifest.encryption_key_id.as_deref(),
        )?;
        let signature = decode_signature(&manifest.signature)?;
        NodeIdentity::verify(
            &restored_identity.public_key_bytes(),
            &signing_bytes,
            &signature,
        ).context("snapshot manifest signature verification failed")?;

        // Flush staged file contents before the directory becomes visible.
        for name in SNAPSHOT_FILES {
            let file_path = payload.join(name);
            if file_path.is_file() {
                File::open(&file_path)?.sync_all()?;
            }
        }
        File::open(&payload)?.sync_all()?;

        // Recheck the target immediately before commit. Only an absent or empty
        // directory is eligible; non-empty data is never overwritten.
        if data_dir.exists() {
            if fs::read_dir(data_dir)?.next().is_some() {
                bail!("restore target changed during download; refusing to overwrite it");
            }
            fs::remove_dir(data_dir)
                .with_context(|| format!("remove empty restore target {}", data_dir.display()))?;
        }

        // Staging and destination are siblings, so this rename stays on one
        // filesystem. The target appears as a complete generation, never file by file.
        fs::rename(&payload, data_dir)
            .with_context(|| format!("publish restored data directory {}", data_dir.display()))?;
        File::open(parent)?.sync_all()
            .context("sync parent directory after snapshot restore publication")?;
        Ok::<(), anyhow::Error>(())
    }.await;

    let _ = fs::remove_dir_all(&staging_root);
    result
}
