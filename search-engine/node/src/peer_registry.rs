use crate::{advertisement::SignedAdvertisement, federation::TrustedPeer};
use anyhow::{Context, Result, bail};
use rusqlite::{Connection, OptionalExtension, params};
use std::path::Path;

/// Local trust decisions for remote Mobster search nodes.
///
/// A valid signature only proves control of a node key. Registration always
/// creates a candidate; only an explicit local approval makes it queryable.
pub struct PeerRegistryStore {
    connection: Connection,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PeerRecord {
    pub node_id: String,
    pub public_key: String,
    pub base_url: String,
    pub state: String,
    pub operator_label: Option<String>,
    pub issued_at: i64,
    pub expires_at: i64,
    pub first_seen_at: i64,
    pub last_seen_at: i64,
    pub last_error: Option<String>,
}

impl PeerRegistryStore {
    pub fn open(path: &Path) -> Result<Self> {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)
                .with_context(|| format!("create peer registry directory {}", parent.display()))?;
        }
        let connection = Connection::open(path)
            .with_context(|| format!("open peer registry {}", path.display()))?;
        connection.busy_timeout(std::time::Duration::from_secs(5))?;
        connection.execute_batch(
            "PRAGMA journal_mode = WAL;
             PRAGMA synchronous = FULL;
             CREATE TABLE IF NOT EXISTS seed_peers (
                 node_id TEXT PRIMARY KEY NOT NULL,
                 public_key TEXT NOT NULL,
                 base_url TEXT NOT NULL,
                 state TEXT NOT NULL CHECK(state IN ('candidate', 'trusted', 'unavailable', 'revoked')),
                 operator_label TEXT,
                 advertisement_json TEXT NOT NULL,
                 issued_at INTEGER NOT NULL,
                 expires_at INTEGER NOT NULL,
                 first_seen_at INTEGER NOT NULL,
                 last_seen_at INTEGER NOT NULL,
                 last_error TEXT
             );
             CREATE UNIQUE INDEX IF NOT EXISTS seed_peers_endpoint_idx
                 ON seed_peers(base_url) WHERE state != 'revoked';
             CREATE INDEX IF NOT EXISTS seed_peers_state_idx
                 ON seed_peers(state, last_seen_at);"
        ).context("initialize seed peer registry schema")?;
        Ok(Self { connection })
    }

    /// Store a cryptographically valid advertisement as a candidate.
    /// Existing trust is never granted by registration or refresh.
    pub fn register_candidate(&mut self, ad: &SignedAdvertisement, now: i64) -> Result<()> {
        ad.verify(now).context("reject unverified seed advertisement")?;
        let payload = &ad.payload;
        let serialized = serde_json::to_string(ad)?;
        let existing: Option<(String, String, String)> = self.connection.query_row(
            "SELECT public_key, base_url, state FROM seed_peers WHERE node_id = ?1",
            params![payload.node_id],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        ).optional()?;

        if let Some((public_key, base_url, state)) = existing {
            if public_key != payload.public_key {
                bail!("node ID is already bound to a different public key");
            }
            if state == "revoked" {
                bail!("revoked node identities cannot be re-registered");
            }
            if state == "trusted" && base_url != payload.base_url {
                bail!("trusted node endpoint changed; explicit trust migration is required");
            }
            if base_url != payload.base_url {
                let changed = self.connection.execute(
                    "UPDATE seed_peers SET base_url = ?2, operator_label = ?3,
                     advertisement_json = ?4, issued_at = ?5, expires_at = ?6,
                     last_seen_at = ?7, last_error = NULL
                     WHERE node_id = ?1 AND state = 'candidate'",
                    params![payload.node_id, payload.base_url, payload.operator_label,
                        serialized, payload.issued_at, payload.expires_at, now],
                )?;
                if changed != 1 {
                    bail!("candidate endpoint update was not applied");
                }
            } else {
                self.connection.execute(
                    "UPDATE seed_peers SET state = CASE WHEN state = 'unavailable' THEN 'candidate' ELSE state END,
                     operator_label = ?2, advertisement_json = ?3,
                     issued_at = ?4, expires_at = ?5, last_seen_at = ?6, last_error = NULL
                     WHERE node_id = ?1",
                    params![payload.node_id, payload.operator_label, serialized,
                        payload.issued_at, payload.expires_at, now],
                )?;
            }
            return Ok(());
        }

        let endpoint_owner: Option<String> = self.connection.query_row(
            "SELECT node_id FROM seed_peers WHERE base_url = ?1 AND state != 'revoked'",
            params![payload.base_url],
            |row| row.get(0),
        ).optional()?;
        if endpoint_owner.is_some() {
            bail!("seed endpoint is already registered to another node identity");
        }

        self.connection.execute(
            "INSERT INTO seed_peers (
                node_id, public_key, base_url, state, operator_label,
                advertisement_json, issued_at, expires_at, first_seen_at, last_seen_at
             ) VALUES (?1, ?2, ?3, 'candidate', ?4, ?5, ?6, ?7, ?8, ?8)",
            params![payload.node_id, payload.public_key, payload.base_url,
                payload.operator_label, serialized, payload.issued_at,
                payload.expires_at, now],
        ).context("store seed peer candidate")?;
        Ok(())
    }

    /// This method is the only transition into trusted state.
    pub fn approve(&mut self, node_id: &str, now: i64) -> Result<()> {
        let changed = self.connection.execute(
            "UPDATE seed_peers SET state = 'trusted', last_error = NULL
             WHERE node_id = ?1 AND state = 'candidate' AND expires_at > ?2",
            params![node_id, now],
        )?;
        if changed != 1 {
            bail!("only a registered, unexpired candidate can be approved");
        }
        Ok(())
    }

    pub fn revoke(&mut self, node_id: &str) -> Result<()> {
        let changed = self.connection.execute(
            "UPDATE seed_peers SET state = 'revoked'
             WHERE node_id = ?1 AND state != 'revoked'",
            params![node_id],
        )?;
        if changed != 1 {
            bail!("peer does not exist or is already revoked");
        }
        Ok(())
    }

    pub fn mark_unavailable(&mut self, node_id: &str, reason: &str) -> Result<()> {
        let reason: String = reason.chars().take(256).collect();
        let changed = self.connection.execute(
            "UPDATE seed_peers SET state = 'unavailable', last_error = ?2
             WHERE node_id = ?1 AND state = 'trusted'",
            params![node_id, reason],
        )?;
        if changed != 1 {
            bail!("only a trusted peer can be marked unavailable");
        }
        Ok(())
    }

    pub fn list(&self) -> Result<Vec<PeerRecord>> {
        let mut statement = self.connection.prepare(
            "SELECT node_id, public_key, base_url, state, operator_label,
                    issued_at, expires_at, first_seen_at, last_seen_at, last_error
             FROM seed_peers ORDER BY first_seen_at, node_id"
        )?;
        let rows = statement.query_map([], |row| {
            Ok(PeerRecord {
                node_id: row.get(0)?,
                public_key: row.get(1)?,
                base_url: row.get(2)?,
                state: row.get(3)?,
                operator_label: row.get(4)?,
                issued_at: row.get(5)?,
                expires_at: row.get(6)?,
                first_seen_at: row.get(7)?,
                last_seen_at: row.get(8)?,
                last_error: row.get(9)?,
            })
        })?;
        rows.collect::<rusqlite::Result<Vec<_>>>()
            .context("read seed peer registry")
    }

    /// Return only trusted, currently advertised peers. Candidates,
    /// unavailable peers, revoked peers and expired advertisements are excluded.
    pub fn trusted_peers(&self, now: i64) -> Result<Vec<TrustedPeer>> {
        let mut statement = self.connection.prepare(
            "SELECT node_id, public_key, base_url FROM seed_peers
             WHERE state = 'trusted' AND expires_at > ?1
             ORDER BY node_id LIMIT 64"
        )?;
        let rows = statement.query_map(params![now], |row| {
            Ok(TrustedPeer { node_id: row.get(0)?, public_key: row.get(1)?, base_url: row.get(2)? })
        })?;
        rows.collect::<rusqlite::Result<Vec<_>>>()
            .context("load trusted seed peers")
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{advertisement::SignedAdvertisement, identity::NodeIdentity};
    use tempfile::tempdir;

    fn fixture() -> (tempfile::TempDir, NodeIdentity, SignedAdvertisement) {
        let dir = tempdir().unwrap();
        let identity = NodeIdentity::load_or_create(dir.path()).unwrap();
        let ad = SignedAdvertisement::create(
            &identity, "https://node.example.org/search", 1_000, 5_000,
            vec!["v1".into()], vec!["search".into()], Some("Community".into()),
        ).unwrap();
        (dir, identity, ad)
    }

    #[test]
    fn registration_is_candidate_until_explicit_approval() {
        let (dir, _, ad) = fixture();
        let mut store = PeerRegistryStore::open(&dir.path().join("peers.sqlite")).unwrap();
        store.register_candidate(&ad, 2_000).unwrap();
        assert_eq!(store.list().unwrap()[0].state, "candidate");
        assert!(store.trusted_peers(2_000).unwrap().is_empty());
        store.approve(&ad.payload.node_id, 2_000).unwrap();
        assert_eq!(store.trusted_peers(2_000).unwrap().len(), 1);
    }

    #[test]
    fn revoked_identity_cannot_be_re_registered_or_approved() {
        let (dir, _, ad) = fixture();
        let mut store = PeerRegistryStore::open(&dir.path().join("peers.sqlite")).unwrap();
        store.register_candidate(&ad, 2_000).unwrap();
        store.approve(&ad.payload.node_id, 2_000).unwrap();
        store.revoke(&ad.payload.node_id).unwrap();
        assert!(store.register_candidate(&ad, 2_000).is_err());
        assert!(store.approve(&ad.payload.node_id, 2_000).is_err());
        assert!(store.trusted_peers(2_000).unwrap().is_empty());
    }

    #[test]
    fn trusted_endpoint_cannot_change_silently() {
        let (dir, identity, ad) = fixture();
        let mut store = PeerRegistryStore::open(&dir.path().join("peers.sqlite")).unwrap();
        store.register_candidate(&ad, 2_000).unwrap();
        store.approve(&ad.payload.node_id, 2_000).unwrap();
        let changed = SignedAdvertisement::create(
            &identity, "https://other.example.org/search", 2_100, 5_000,
            vec!["v1".into()], vec!["search".into()], None,
        ).unwrap();
        assert!(store.register_candidate(&changed, 2_100).is_err());
        assert_eq!(store.trusted_peers(2_100).unwrap()[0].base_url, ad.payload.base_url);
    }

    #[test]
    fn expired_advertisements_and_expired_trust_are_rejected() {
        let (dir, _, ad) = fixture();
        let mut store = PeerRegistryStore::open(&dir.path().join("peers.sqlite")).unwrap();
        assert!(store.register_candidate(&ad, 5_000).is_err());
        store.register_candidate(&ad, 2_000).unwrap();
        assert!(store.approve(&ad.payload.node_id, 5_000).is_err());
        assert!(store.trusted_peers(5_000).unwrap().is_empty());
    }

    #[test]
    fn node_id_key_binding_and_endpoint_collisions_are_enforced() {
        let (dir, identity, ad) = fixture();
        let mut store = PeerRegistryStore::open(&dir.path().join("peers.sqlite")).unwrap();
        store.register_candidate(&ad, 2_000).unwrap();
        let other_dir = tempdir().unwrap();
        let other = NodeIdentity::load_or_create(other_dir.path()).unwrap();
        let collision = SignedAdvertisement::create(
            &other, "https://different.example.org", 2_000, 5_000,
            vec!["v1".into()], vec!["search".into()], None,
        ).unwrap();
        assert_ne!(identity.node_id(), other.node_id());
        assert!(store.register_candidate(&collision, 2_000).is_ok());
        let duplicate_endpoint = SignedAdvertisement::create(
            &other, &ad.payload.base_url, 2_000, 5_000,
            vec!["v1".into()], vec!["search".into()], None,
        ).unwrap();
        assert!(store.register_candidate(&duplicate_endpoint, 2_000).is_err());
    }

    #[test]
    fn database_persists_trust_state_across_reopen() {
        let (dir, _, ad) = fixture();
        let path = dir.path().join("peers.sqlite");
        {
            let mut store = PeerRegistryStore::open(&path).unwrap();
            store.register_candidate(&ad, 2_000).unwrap();
            store.approve(&ad.payload.node_id, 2_000).unwrap();
        }
        let store = PeerRegistryStore::open(&path).unwrap();
        assert_eq!(store.list().unwrap()[0].state, "trusted");
    }
}
