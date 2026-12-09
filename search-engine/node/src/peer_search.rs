use crate::identity::NodeIdentity;
use anyhow::{Context, Result, bail};
use ed25519_dalek::VerifyingKey;
use rand_core::{OsRng, RngCore};
use serde::{Deserialize, Serialize};

pub(crate) const REQUEST_DOMAIN: &[u8] = b"mobster-peer-search-request-v1\0";
pub(crate) const RESPONSE_DOMAIN: &[u8] = b"mobster-peer-search-response-v1\0";
const CLOCK_SKEW_SECS: i64 = 120;
const MAX_QUERY_CHARS: usize = 512;
const MAX_RESULTS: usize = 20;
const MAX_TITLE_CHARS: usize = 512;
const MAX_URL_CHARS: usize = 2048;
const MAX_DOMAIN_CHARS: usize = 253;
const MAX_SNIPPET_CHARS: usize = 1000;
const MAX_ALTERNATE_SOURCES: usize = 10;
const MAX_MESSAGE_BYTES: usize = 64 * 1024;
pub fn max_message_bytes() -> usize { MAX_MESSAGE_BYTES }

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct AlternateSource {
    pub title: String,
    pub url: String,
    pub domain: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SearchHit {
    pub title: String,
    pub url: String,
    pub domain: String,
    pub snippet: String,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub alternate_sources: Vec<AlternateSource>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SearchRequestPayload {
    pub requester_node_id: String,
    pub requester_public_key: String,
    pub target_node_id: String,
    pub nonce: String,
    pub issued_at: i64,
    pub query: String,
    pub limit: u8,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SignedSearchRequest {
    pub payload: SearchRequestPayload,
    pub signature: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SearchResponsePayload {
    pub responder_node_id: String,
    pub responder_public_key: String,
    pub requester_node_id: String,
    pub nonce: String,
    pub issued_at: i64,
    pub results: Vec<SearchHit>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SignedSearchResponse {
    pub payload: SearchResponsePayload,
    pub signature: String,
}

impl SignedSearchRequest {
    pub fn create(identity: &NodeIdentity, target_node_id: &str, query: &str, limit: u8, now: i64) -> Result<Self> {
        if query.trim().is_empty() || query.chars().count() > MAX_QUERY_CHARS {
            bail!("peer search query must contain 1-512 characters");
        }
        if !(1..=MAX_RESULTS as u8).contains(&limit) {
            bail!("peer search result limit must be between 1 and 20");
        }
        validate_identity_text(target_node_id)?;
        let mut nonce = [0u8; 32];
        OsRng.fill_bytes(&mut nonce);
        let payload = SearchRequestPayload {
            requester_node_id: identity.node_id(),
            requester_public_key: identity.public_key_hex(),
            target_node_id: target_node_id.to_owned(),
            nonce: hex_encode(&nonce),
            issued_at: now,
            query: query.to_owned(),
            limit,
        };
        validate_request_payload(&payload, now)?;
        let signature = hex_encode(&identity.sign(&signing_bytes(REQUEST_DOMAIN, &payload)?));
        Ok(Self { payload, signature })
    }

    pub fn verify(&self, expected_target_node_id: &str, now: i64) -> Result<()> {
        validate_request_payload(&self.payload, now)?;
        if self.payload.target_node_id != expected_target_node_id {
            bail!("peer search request targets a different node");
        }
        let public_key = decode_hex::<32>(&self.payload.requester_public_key)?;
        if !NodeIdentity::verify_node_id(&public_key, &self.payload.requester_node_id) {
            bail!("peer search requester identity does not match its public key");
        }
        let signature = decode_hex::<64>(&self.signature)?;
        let key = VerifyingKey::from_bytes(&public_key).context("invalid requester public key")?;
        key.verify_strict(&signing_bytes(REQUEST_DOMAIN, &self.payload)?, &ed25519_dalek::Signature::from_bytes(&signature))
            .context("peer search request signature verification failed")?;
        if serde_json::to_vec(self)?.len() > MAX_MESSAGE_BYTES {
            bail!("peer search request exceeds message size limit");
        }
        Ok(())
    }
}

impl SignedSearchResponse {
    pub fn create(identity: &NodeIdentity, request: &SignedSearchRequest, results: Vec<SearchHit>, now: i64) -> Result<Self> {
        request.verify(&identity.node_id(), now)?;
        validate_hits(&results)?;
        let payload = SearchResponsePayload {
            responder_node_id: identity.node_id(),
            responder_public_key: identity.public_key_hex(),
            requester_node_id: request.payload.requester_node_id.clone(),
            nonce: request.payload.nonce.clone(),
            issued_at: now,
            results,
        };
        validate_timestamp(payload.issued_at, now)?;
        let signature = hex_encode(&identity.sign(&signing_bytes(RESPONSE_DOMAIN, &payload)?));
        let response = Self { payload, signature };
        if serde_json::to_vec(&response)?.len() > MAX_MESSAGE_BYTES {
            bail!("peer search response exceeds message size limit");
        }
        Ok(response)
    }

    pub fn verify(&self, request: &SignedSearchRequest, expected_node_id: &str, expected_public_key: &str, now: i64) -> Result<()> {
        request.verify(expected_node_id, now)?;
        validate_timestamp(self.payload.issued_at, now)?;
        if self.payload.responder_node_id != expected_node_id
            || self.payload.responder_public_key != expected_public_key
            || self.payload.requester_node_id != request.payload.requester_node_id
            || self.payload.nonce != request.payload.nonce
        {
            bail!("peer search response does not match the pinned peer and request nonce");
        }
        let public_key = decode_hex::<32>(&self.payload.responder_public_key)?;
        if !NodeIdentity::verify_node_id(&public_key, &self.payload.responder_node_id) {
            bail!("peer search responder identity does not match its public key");
        }
        validate_hits(&self.payload.results)?;
        let signature = decode_hex::<64>(&self.signature)?;
        let key = VerifyingKey::from_bytes(&public_key).context("invalid responder public key")?;
        key.verify_strict(&signing_bytes(RESPONSE_DOMAIN, &self.payload)?, &ed25519_dalek::Signature::from_bytes(&signature))
            .context("peer search response signature verification failed")?;
        if serde_json::to_vec(self)?.len() > MAX_MESSAGE_BYTES {
            bail!("peer search response exceeds message size limit");
        }
        Ok(())
    }
}

fn validate_request_payload(payload: &SearchRequestPayload, now: i64) -> Result<()> {
    validate_timestamp(payload.issued_at, now)?;
    validate_identity_text(&payload.requester_node_id)?;
    validate_identity_text(&payload.target_node_id)?;
    if payload.query.trim().is_empty() || payload.query.chars().count() > MAX_QUERY_CHARS {
        bail!("peer search query must contain 1-512 characters");
    }
    if !(1..=MAX_RESULTS as u8).contains(&payload.limit) {
        bail!("peer search result limit must be between 1 and 20");
    }
    decode_hex::<32>(&payload.requester_public_key)?;
    decode_hex::<32>(&payload.nonce)?;
    Ok(())
}

fn public_url_matches_domain(raw_url: &str, domain: &str) -> bool {
    let Ok(parsed) = url::Url::parse(raw_url) else { return false; };
    matches!(parsed.scheme(), "http" | "https")
        && parsed.host_str().is_some_and(|host| host.eq_ignore_ascii_case(domain))
        && parsed.username().is_empty()
        && parsed.password().is_none()
}

fn validate_hits(hits: &[SearchHit]) -> Result<()> {
    if hits.len() > MAX_RESULTS { bail!("peer search returned more than 20 results"); }
    for hit in hits {
        if hit.title.chars().count() > MAX_TITLE_CHARS
            || hit.url.chars().count() > MAX_URL_CHARS
            || hit.domain.chars().count() > MAX_DOMAIN_CHARS
            || hit.snippet.chars().count() > MAX_SNIPPET_CHARS
        {
            bail!("peer search result field exceeds its size limit");
        }
        if !public_url_matches_domain(&hit.url, &hit.domain) {
            bail!("peer search result URL and publisher domain do not match");
        }
        if hit.alternate_sources.len() > MAX_ALTERNATE_SOURCES {
            bail!("peer search result contains more than {MAX_ALTERNATE_SOURCES} alternate sources");
        }
        for source in &hit.alternate_sources {
            if source.title.chars().count() > MAX_TITLE_CHARS
                || source.url.chars().count() > MAX_URL_CHARS
                || source.domain.chars().count() > MAX_DOMAIN_CHARS
                || !public_url_matches_domain(&source.url, &source.domain)
            {
                bail!("peer search alternate source URL and publisher domain do not match or exceed size limits");
            }
        }
    }
    Ok(())
}

fn validate_identity_text(value: &str) -> Result<()> {
    if !(16..=128).contains(&value.len()) || !value.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_')) {
        bail!("invalid peer node identity");
    }
    Ok(())
}

fn validate_timestamp(timestamp: i64, now: i64) -> Result<()> {
    if timestamp < 0 || timestamp > now.saturating_add(CLOCK_SKEW_SECS)
        || now.saturating_sub(timestamp) > CLOCK_SKEW_SECS {
        bail!("peer search timestamp is outside the allowed clock-skew window");
    }
    Ok(())
}

fn signing_bytes<T: Serialize>(domain: &[u8], payload: &T) -> Result<Vec<u8>> {
    let encoded = serde_json::to_vec(payload).context("serialize canonical peer search payload")?;
    let mut bytes = Vec::with_capacity(domain.len() + encoded.len());
    bytes.extend_from_slice(domain);
    bytes.extend_from_slice(&encoded);
    Ok(bytes)
}

fn hex_encode(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut output = String::with_capacity(bytes.len() * 2);
    for byte in bytes { output.push(HEX[(byte >> 4) as usize] as char); output.push(HEX[(byte & 0x0f) as usize] as char); }
    output
}

fn decode_hex<const N: usize>(value: &str) -> Result<[u8; N]> {
    if value.len() != N * 2 || !value.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase()) {
        bail!("expected {N}-byte lowercase hexadecimal value");
    }
    let mut output = [0u8; N];
    for (index, pair) in value.as_bytes().chunks_exact(2).enumerate() {
        let high = (pair[0] as char).to_digit(16).context("invalid hex digit")? as u8;
        let low = (pair[1] as char).to_digit(16).context("invalid hex digit")? as u8;
        output[index] = (high << 4) | low;
    }
    Ok(output)
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::tempdir;

    fn identity() -> NodeIdentity {
        let dir = tempdir().unwrap();
        NodeIdentity::load_or_create(dir.path()).unwrap()
    }

    #[test]
    fn empty_alternate_sources_keep_v1_peer_payload_compatible() {
        let value = serde_json::json!({
            "title": "Mobster",
            "url": "https://example.org/",
            "domain": "example.org",
            "snippet": "search result"
        });
        let hit: SearchHit = serde_json::from_value(value).unwrap();
        assert!(hit.alternate_sources.is_empty());
        let encoded = serde_json::to_value(hit).unwrap();
        assert!(encoded.get("alternate_sources").is_none());
    }

    #[test]
    fn peer_result_domains_must_match_their_urls() {
        assert!(public_url_matches_domain("https://example.org/page", "example.org"));
        assert!(public_url_matches_domain("https://EXAMPLE.org/page", "example.org"));
        assert!(!public_url_matches_domain("https://example.org/page", "trusted-looking.example"));
        assert!(!public_url_matches_domain("javascript:alert(1)", "example.org"));

        let mismatched_primary = SearchHit {
            title: "Example".into(),
            url: "https://example.org/page".into(),
            domain: "attacker.example".into(),
            snippet: "text".into(),
            alternate_sources: Vec::new(),
        };
        assert!(validate_hits(&[mismatched_primary]).is_err());

        let mismatched_alternate = SearchHit {
            title: "Example".into(),
            url: "https://example.org/page".into(),
            domain: "example.org".into(),
            snippet: "text".into(),
            alternate_sources: vec![AlternateSource {
                title: "Mirror".into(),
                url: "https://mirror.example/page".into(),
                domain: "example.org".into(),
            }],
        };
        assert!(validate_hits(&[mismatched_alternate]).is_err());
    }

    #[test]
    fn signed_search_round_trip_binds_peer_nonce_and_result_payload() {
        let requester = identity();
        let responder = identity();
        let request = SignedSearchRequest::create(&requester, &responder.node_id(), "mobster search", 10, 10_000).unwrap();
        request.verify(&responder.node_id(), 10_001).unwrap();
        let hit = SearchHit { title: "Mobster".into(), url: "https://example.org/mobster".into(), domain: "example.org".into(), snippet: "search result".into(), alternate_sources: vec![AlternateSource { title: "Mirror".into(), url: "https://mirror.example/mobster".into(), domain: "mirror.example".into() }] };
        let response = SignedSearchResponse::create(&responder, &request, vec![hit], 10_001).unwrap();
        response.verify(&request, &responder.node_id(), &responder.public_key_hex(), 10_002).unwrap();
    }

    #[test]
    fn wrong_target_tampering_replay_and_wrong_pinned_key_are_rejected() {
        let requester = identity();
        let responder = identity();
        let other = identity();
        let request = SignedSearchRequest::create(&requester, &responder.node_id(), "query", 5, 10_000).unwrap();
        assert!(request.verify(&other.node_id(), 10_001).is_err());
        let response = SignedSearchResponse::create(&responder, &request, vec![], 10_001).unwrap();
        assert!(response.verify(&request, &responder.node_id(), &other.public_key_hex(), 10_002).is_err());
        let mut altered = response.clone();
        altered.payload.nonce = "00".repeat(32);
        assert!(altered.verify(&request, &responder.node_id(), &responder.public_key_hex(), 10_002).is_err());
        let mut forged = request.clone();
        forged.payload.query = "different".into();
        assert!(forged.verify(&responder.node_id(), 10_001).is_err());
    }

    #[test]
    fn oversized_queries_results_and_expired_messages_are_rejected() {
        let requester = identity();
        let responder = identity();
        assert!(SignedSearchRequest::create(&requester, &responder.node_id(), &"x".repeat(513), 5, 10_000).is_err());
        assert!(SignedSearchRequest::create(&requester, &responder.node_id(), "query", 21, 10_000).is_err());
        let request = SignedSearchRequest::create(&requester, &responder.node_id(), "query", 5, 10_000).unwrap();
        assert!(request.verify(&responder.node_id(), 10_121).is_err());
        let too_many = vec![SearchHit { title: "t".into(), url: "https://example.org".into(), domain: "example.org".into(), snippet: "s".into(), alternate_sources: Vec::new() }; 21];
        assert!(SignedSearchResponse::create(&responder, &request, too_many, 10_001).is_err());
    }
}
