use anyhow::{Context, Result, bail};
use ed25519_dalek::{Signature, Signer, SigningKey, Verifier, VerifyingKey};
use rand_core::OsRng;
use sha2::{Digest, Sha256};
use std::{
    fs::{self, OpenOptions},
    io::{Read, Write},
    path::{Path, PathBuf},
};

const PRIVATE_KEY_BYTES: usize = 32;
const PUBLIC_KEY_BYTES: usize = 32;
const SIGNATURE_BYTES: usize = 64;
const IDENTITY_FILE_NAME: &str = "node-ed25519.key";

/// A persistent Ed25519 node identity. The secret key is never serialized
/// into public advertisements; callers receive only the public key and ID.
#[derive(Clone)]
pub struct NodeIdentity {
    signing_key: SigningKey,
}

impl NodeIdentity {
    /// Load an existing raw 32-byte Ed25519 secret key, or create one once.
    /// Creation uses create_new so concurrent starts cannot overwrite a key.
    pub fn load_or_create(data_dir: impl AsRef<Path>) -> Result<Self> {
        let path = data_dir.as_ref().join(IDENTITY_FILE_NAME);
        if path.exists() {
            return Self::load(&path);
        }

        fs::create_dir_all(data_dir.as_ref())
            .with_context(|| format!("create identity directory {}", data_dir.as_ref().display()))?;

        let signing_key = SigningKey::generate(&mut OsRng);
        let secret = signing_key.to_bytes();

        let mut options = OpenOptions::new();
        options.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }

        match options.open(&path) {
            Ok(mut file) => {
                file.write_all(&secret)
                    .with_context(|| format!("write private identity key {}", path.display()))?;
                file.sync_all()
                    .with_context(|| format!("sync private identity key {}", path.display()))?;
                #[cfg(unix)]
                {
                    use std::os::unix::fs::PermissionsExt;
                    fs::set_permissions(&path, fs::Permissions::from_mode(0o600))
                        .context("restrict private identity key permissions")?;
                }
                Ok(Self { signing_key })
            }
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => Self::load(&path),
            Err(error) => Err(error).with_context(|| format!("create private identity key {}", path.display())),
        }
    }

    /// Load a previously generated key only from a regular, owner-private file.
    pub fn load(path: impl AsRef<Path>) -> Result<Self> {
        let path = path.as_ref();
        let metadata = fs::symlink_metadata(path)
            .with_context(|| format!("read identity metadata {}", path.display()))?;
        if !metadata.file_type().is_file() {
            bail!("private identity key must be a regular file, not a symlink or special file");
        }
        if metadata.len() != PRIVATE_KEY_BYTES as u64 {
            bail!("private identity key must be exactly {PRIVATE_KEY_BYTES} bytes");
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            if metadata.permissions().mode() & 0o077 != 0 {
                bail!("private identity key permissions are too broad; run chmod 600 on {}", path.display());
            }
        }

        let mut bytes = [0u8; PRIVATE_KEY_BYTES];
        let mut file = fs::File::open(path)
            .with_context(|| format!("open private identity key {}", path.display()))?;
        file.read_exact(&mut bytes)
            .with_context(|| format!("read private identity key {}", path.display()))?;
        Ok(Self { signing_key: SigningKey::from_bytes(&bytes) })
    }

    /// Lowercase hexadecimal SHA-256 fingerprint of the 32-byte public key.
    pub fn node_id(&self) -> String {
        let digest = Sha256::digest(self.public_key_bytes());
        hex_encode(&digest)
    }

    pub fn public_key_bytes(&self) -> [u8; PUBLIC_KEY_BYTES] {
        self.signing_key.verifying_key().to_bytes()
    }

    pub fn public_key_hex(&self) -> String {
        hex_encode(&self.public_key_bytes())
    }

    pub fn sign(&self, message: &[u8]) -> [u8; SIGNATURE_BYTES] {
        self.signing_key.sign(message).to_bytes()
    }

    /// Verify a signature against a supplied 32-byte public key.
    pub fn verify(public_key: &[u8; PUBLIC_KEY_BYTES], message: &[u8], signature: &[u8; SIGNATURE_BYTES]) -> Result<()> {
        let key = VerifyingKey::from_bytes(public_key).context("invalid Ed25519 public key")?;
        key.verify(message, &Signature::from_bytes(signature))
            .context("Ed25519 signature verification failed")
    }

    /// Verify that a public key actually corresponds to a claimed node ID.
    pub fn verify_node_id(public_key: &[u8; PUBLIC_KEY_BYTES], claimed_node_id: &str) -> bool {
        let digest = Sha256::digest(public_key);
        constant_time_eq(&digest, &hex_decode_32(claimed_node_id).unwrap_or([0u8; 32]))
            && claimed_node_id.len() == 64
            && claimed_node_id.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
    }

    pub fn key_path(data_dir: impl AsRef<Path>) -> PathBuf {
        data_dir.as_ref().join(IDENTITY_FILE_NAME)
    }
}

fn hex_encode(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut output = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        output.push(HEX[(byte >> 4) as usize] as char);
        output.push(HEX[(byte & 0x0f) as usize] as char);
    }
    output
}

fn hex_decode_32(value: &str) -> Option<[u8; 32]> {
    if value.len() != 64 { return None; }
    let mut output = [0u8; 32];
    for (index, pair) in value.as_bytes().chunks_exact(2).enumerate() {
        let high = (pair[0] as char).to_digit(16)? as u8;
        let low = (pair[1] as char).to_digit(16)? as u8;
        output[index] = (high << 4) | low;
    }
    Some(output)
}

fn constant_time_eq(left: &[u8], right: &[u8]) -> bool {
    if left.len() != right.len() { return false; }
    left.iter().zip(right).fold(0u8, |diff, (a, b)| diff | (a ^ b)) == 0
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::tempdir;

    #[test]
    fn identity_is_persisted_and_stable_across_loads() {
        let dir = tempdir().unwrap();
        let first = NodeIdentity::load_or_create(dir.path()).unwrap();
        let second = NodeIdentity::load_or_create(dir.path()).unwrap();
        assert_eq!(first.node_id(), second.node_id());
        assert_eq!(first.public_key_bytes(), second.public_key_bytes());
        assert_eq!(fs::metadata(NodeIdentity::key_path(dir.path())).unwrap().len(), 32);
    }

    #[cfg(unix)]
    #[test]
    fn loading_rejects_group_or_world_readable_private_key() {
        use std::os::unix::fs::PermissionsExt;
        let dir = tempdir().unwrap();
        let identity = NodeIdentity::load_or_create(dir.path()).unwrap();
        let key_path = NodeIdentity::key_path(dir.path());
        fs::set_permissions(&key_path, fs::Permissions::from_mode(0o644)).unwrap();
        assert!(NodeIdentity::load(&key_path).err().expect("permissive key must be rejected").to_string().contains("permissions are too broad"));
        // Restore the fixture's key before the temporary directory is removed.
        fs::set_permissions(&key_path, fs::Permissions::from_mode(0o600)).unwrap();
        assert_eq!(NodeIdentity::load(&key_path).unwrap().node_id(), identity.node_id());
    }

    #[cfg(unix)]
    #[test]
    fn loading_rejects_symlink_identity_files() {
        let dir = tempdir().unwrap();
        let identity = NodeIdentity::load_or_create(dir.path()).unwrap();
        let link = dir.path().join("linked-key");
        std::os::unix::fs::symlink(NodeIdentity::key_path(dir.path()), &link).unwrap();
        assert!(NodeIdentity::load(&link).err().expect("symlink key must be rejected").to_string().contains("regular file"));
        assert!(NodeIdentity::load(&NodeIdentity::key_path(dir.path())).is_ok());
    }

    #[test]
    fn generated_node_id_is_sha256_of_public_key() {
        let dir = tempdir().unwrap();
        let identity = NodeIdentity::load_or_create(dir.path()).unwrap();
        assert!(NodeIdentity::verify_node_id(&identity.public_key_bytes(), &identity.node_id()));
        assert_eq!(identity.node_id().len(), 64);
        assert!(identity.node_id().bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)));
    }

    #[test]
    fn signatures_verify_only_for_original_message_and_key() {
        let dir = tempdir().unwrap();
        let identity = NodeIdentity::load_or_create(dir.path()).unwrap();
        let message = b"mobster seed node identity proof v1";
        let signature = identity.sign(message);
        NodeIdentity::verify(&identity.public_key_bytes(), message, &signature).unwrap();
        assert!(NodeIdentity::verify(&identity.public_key_bytes(), b"tampered", &signature).is_err());
        assert!(!NodeIdentity::verify_node_id(&identity.public_key_bytes(), &"0".repeat(64)));
    }

    #[test]
    fn malformed_private_key_files_are_rejected() {
        let dir = tempdir().unwrap();
        let path = NodeIdentity::key_path(dir.path());
        fs::write(&path, b"short").unwrap();
        assert!(NodeIdentity::load(&path).is_err());
    }

    #[test]
    fn node_id_validation_rejects_noncanonical_hex() {
        let dir = tempdir().unwrap();
        let identity = NodeIdentity::load_or_create(dir.path()).unwrap();
        assert!(!NodeIdentity::verify_node_id(&identity.public_key_bytes(), &identity.node_id().to_uppercase()));
        assert!(!NodeIdentity::verify_node_id(&identity.public_key_bytes(), "not-a-fingerprint"));
    }
}
