use crate::{identity::NodeIdentity, url_safety};
use anyhow::{Context, Result, bail};
use ed25519_dalek::VerifyingKey;
use serde::{Deserialize, Serialize};
use std::net::IpAddr;
use url::Url;

const PROTOCOL_VERSION: u16 = 1;
const MAX_ADVERTISEMENT_LIFETIME_SECS: i64 = 30 * 24 * 60 * 60;
const CLOCK_SKEW_SECS: i64 = 5 * 60;
const MAX_CAPABILITIES: usize = 32;
const MAX_API_VERSIONS: usize = 16;
const MAX_LABEL_CHARS: usize = 80;

/// Fields are serialized in declaration order. This exact JSON byte sequence
/// is the v1 signing payload; do not reorder fields without changing protocol.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct AdvertisementPayload {
    pub protocol_version: u16,
    pub node_id: String,
    pub public_key: String,
    pub base_url: String,
    pub issued_at: i64,
    pub expires_at: i64,
    pub api_versions: Vec<String>,
    pub capabilities: Vec<String>,
    pub operator_label: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SignedAdvertisement {
    pub payload: AdvertisementPayload,
    pub signature: String,
}

impl SignedAdvertisement {
    pub fn create(
        identity: &NodeIdentity,
        base_url: &str,
        issued_at: i64,
        expires_at: i64,
        api_versions: Vec<String>,
        capabilities: Vec<String>,
        operator_label: Option<String>,
    ) -> Result<Self> {
        validate_endpoint(base_url)?;
        validate_time_window(issued_at, expires_at, issued_at)?;
        validate_string_list(&api_versions, MAX_API_VERSIONS, "API versions")?;
        validate_string_list(&capabilities, MAX_CAPABILITIES, "capabilities")?;
        if operator_label.as_ref().is_some_and(|label| label.chars().count() > MAX_LABEL_CHARS) {
            bail!("operator label exceeds {MAX_LABEL_CHARS} characters");
        }

        let payload = AdvertisementPayload {
            protocol_version: PROTOCOL_VERSION,
            node_id: identity.node_id(),
            public_key: identity.public_key_hex(),
            base_url: canonical_endpoint(base_url)?,
            issued_at,
            expires_at,
            api_versions,
            capabilities,
            operator_label,
        };
        let bytes = canonical_payload_bytes(&payload)?;
        let signature = hex_encode(&identity.sign(&bytes));
        Ok(Self { payload, signature })
    }

    /// Verify key fingerprint, Ed25519 signature, protocol and freshness.
    /// Signature proves possession of the advertised key, not peer honesty.
    pub fn verify(&self, now: i64) -> Result<()> {
        let payload = &self.payload;
        if payload.protocol_version != PROTOCOL_VERSION {
            bail!("unsupported seed advertisement protocol version");
        }
        let public_key_bytes = decode_hex::<32>(&payload.public_key)
            .context("invalid advertisement public key encoding")?;
        let signature_bytes = decode_hex::<64>(&self.signature)
            .context("invalid advertisement signature encoding")?;
        if !NodeIdentity::verify_node_id(&public_key_bytes, &payload.node_id) {
            bail!("advertisement node ID does not match public key fingerprint");
        }
        validate_endpoint(&payload.base_url)?;
        if canonical_endpoint(&payload.base_url)? != payload.base_url {
            bail!("advertisement endpoint is not canonical");
        }
        validate_time_window(payload.issued_at, payload.expires_at, now)?;
        validate_string_list(&payload.api_versions, MAX_API_VERSIONS, "API versions")?;
        validate_string_list(&payload.capabilities, MAX_CAPABILITIES, "capabilities")?;
        if payload.operator_label.as_ref().is_some_and(|label| label.chars().count() > MAX_LABEL_CHARS) {
            bail!("operator label exceeds {MAX_LABEL_CHARS} characters");
        }

        let key = VerifyingKey::from_bytes(&public_key_bytes).context("invalid Ed25519 public key")?;
        let bytes = canonical_payload_bytes(payload)?;
        key.verify_strict(&bytes, &ed25519_dalek::Signature::from_bytes(&signature_bytes))
            .context("advertisement signature verification failed")?;
        Ok(())
    }
}

fn canonical_payload_bytes(payload: &AdvertisementPayload) -> Result<Vec<u8>> {
    serde_json::to_vec(payload).context("serialize canonical advertisement payload")
}

fn validate_endpoint(raw: &str) -> Result<()> {
    // validate_crawl_url intentionally strips fragments for crawl targets.
    // Directory advertisements must reject them, so inspect the original URL
    // before applying that normalization.
    let original = Url::parse(raw).context("invalid advertisement endpoint URL")?;
    if original.query().is_some() || original.fragment().is_some() {
        bail!("seed node endpoint must not contain query or fragment");
    }
    let parsed = url_safety::validate_crawl_url(raw)
        .context("advertisement endpoint failed public HTTPS URL policy")?;
    if parsed.scheme() != "https" {
        bail!("seed node endpoint must use HTTPS");
    }
    if parsed.port().is_some_and(|port| port != 443) {
        bail!("seed node endpoint must use standard HTTPS port");
    }
    if parsed.host_str().and_then(|host| host.parse::<IpAddr>().ok()).is_some() {
        bail!("seed node endpoint must use a DNS hostname, not an IP literal");
    }
    Ok(())
}

fn canonical_endpoint(raw: &str) -> Result<String> {
    let mut url = Url::parse(raw)?;
    url.set_fragment(None);
    Ok(url.to_string().trim_end_matches('/').to_owned())
}

fn validate_time_window(issued_at: i64, expires_at: i64, now: i64) -> Result<()> {
    if issued_at < 0 || expires_at <= issued_at {
        bail!("invalid advertisement timestamp range");
    }
    if issued_at > now.saturating_add(CLOCK_SKEW_SECS) {
        bail!("advertisement issue time is too far in the future");
    }
    if expires_at <= now {
        bail!("advertisement has expired");
    }
    if expires_at.saturating_sub(issued_at) > MAX_ADVERTISEMENT_LIFETIME_SECS {
        bail!("advertisement lifetime exceeds 30 days");
    }
    Ok(())
}

fn validate_string_list(values: &[String], max_items: usize, label: &str) -> Result<()> {
    if values.len() > max_items {
        bail!("{label} count exceeds {max_items}");
    }
    let mut seen = std::collections::HashSet::new();
    for value in values {
        if value.is_empty() || value.len() > 64 || !value.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.')) {
            bail!("{label} contains an invalid value");
        }
        if !seen.insert(value) {
            bail!("{label} contains duplicates");
        }
    }
    Ok(())
}

fn hex_encode(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(HEX[(byte >> 4) as usize] as char);
        out.push(HEX[(byte & 0x0f) as usize] as char);
    }
    out
}

fn decode_hex<const N: usize>(value: &str) -> Result<[u8; N]> {
    if value.len() != N * 2 || !value.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase()) {
        bail!("expected {N}-byte lowercase hexadecimal value");
    }
    let mut out = [0u8; N];
    for (i, pair) in value.as_bytes().chunks_exact(2).enumerate() {
        let high = (pair[0] as char).to_digit(16).context("invalid hex digit")? as u8;
        let low = (pair[1] as char).to_digit(16).context("invalid hex digit")? as u8;
        out[i] = (high << 4) | low;
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::tempdir;

    fn identity() -> NodeIdentity {
        NodeIdentity::load_or_create(tempdir().unwrap().path()).unwrap()
    }

    fn valid_ad(identity: &NodeIdentity) -> SignedAdvertisement {
        SignedAdvertisement::create(
            identity,
            "https://seed.example.org/search/",
            1_000,
            2_000,
            vec!["v1".into()],
            vec!["search".into(), "video-search".into()],
            Some("Community node".into()),
        ).unwrap()
    }

    #[test]
    fn advertisement_round_trip_verifies_and_normalizes_endpoint() {
        let identity = identity();
        let ad = valid_ad(&identity);
        assert_eq!(ad.payload.base_url, "https://seed.example.org/search");
        ad.verify(1_500).unwrap();
        let json = serde_json::to_string(&ad).unwrap();
        let decoded: SignedAdvertisement = serde_json::from_str(&json).unwrap();
        decoded.verify(1_500).unwrap();
    }

    #[test]
    fn tampered_fields_and_signatures_are_rejected() {
        let identity = identity();
        let mut ad = valid_ad(&identity);
        ad.payload.operator_label = Some("Impersonated node".into());
        assert!(ad.verify(1_500).is_err());

        let mut ad = valid_ad(&identity);
        // Keep the fixture well formed and always different, even for a 00 prefix.
        let original = ad.signature.clone();
        let replacement = if original.starts_with("00") { "01" } else { "00" };
        ad.signature.replace_range(..2, replacement);
        assert_ne!(ad.signature, original);
        assert!(ad.verify(1_500).is_err());
    }

    #[test]
    fn expired_future_and_overlong_advertisements_are_rejected() {
        let identity = identity();
        let ad = valid_ad(&identity);
        assert!(ad.verify(2_000).is_err());
        assert!(ad.verify(500).is_err());
        assert!(SignedAdvertisement::create(
            &identity, "https://seed.example.org", 1_000, 1_000 + MAX_ADVERTISEMENT_LIFETIME_SECS + 1,
            vec![], vec![], None
        ).is_err());
    }

    #[test]
    fn unsafe_endpoints_are_rejected() {
        let identity = identity();
        for endpoint in [
            "http://seed.example.org",
            "https://127.0.0.1",
            "https://seed.example.org:8443",
            "https://user:pass@seed.example.org",
            "https://seed.example.org/?token=secret",
            "https://seed.example.org/#fragment",
        ] {
            assert!(SignedAdvertisement::create(&identity, endpoint, 1_000, 2_000, vec![], vec![], None).is_err(), "{endpoint}");
        }
    }

    #[test]
    fn invalid_metadata_lists_are_rejected() {
        let identity = identity();
        assert!(SignedAdvertisement::create(
            &identity, "https://seed.example.org", 1_000, 2_000,
            vec!["v1".into(), "v1".into()], vec![], None
        ).is_err());
        assert!(SignedAdvertisement::create(
            &identity, "https://seed.example.org", 1_000, 2_000,
            vec![], vec!["not allowed".into()], None
        ).is_err());
    }
}
