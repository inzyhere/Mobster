use crate::identity::NodeIdentity;
use anyhow::{Context, Result, bail};
use ed25519_dalek::VerifyingKey;
use rand_core::{OsRng, RngCore};
use serde::{Deserialize, Serialize};

const DOMAIN_REQUEST: &[u8] = b"mobster-peer-challenge-request-v1\0";
const DOMAIN_RESPONSE: &[u8] = b"mobster-peer-challenge-response-v1\0";
const CLOCK_SKEW_SECS: i64 = 120;
const MAX_CHALLENGE_BODY_BYTES: usize = 4 * 1024;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ChallengeRequest {
    pub requester_node_id: String,
    pub requester_public_key: String,
    pub nonce: String,
    pub issued_at: i64,
    pub signature: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ChallengeResponse {
    pub responder_node_id: String,
    pub responder_public_key: String,
    pub nonce: String,
    pub issued_at: i64,
    pub signature: String,
}

impl ChallengeRequest {
    pub fn create(identity: &NodeIdentity, now: i64) -> Result<Self> {
        let mut nonce = [0u8; 32];
        OsRng.fill_bytes(&mut nonce);
        let nonce = hex_encode(&nonce);
        let requester_node_id = identity.node_id();
        let requester_public_key = identity.public_key_hex();
        let bytes = request_signing_bytes(&requester_node_id, &requester_public_key, &nonce, now);
        let signature = hex_encode(&identity.sign(&bytes));
        let request = Self { requester_node_id, requester_public_key, nonce, issued_at: now, signature };
        request.verify(now)?;
        Ok(request)
    }

    pub fn verify(&self, now: i64) -> Result<()> {
        validate_timestamp(self.issued_at, now)?;
        let public_key = decode_hex::<32>(&self.requester_public_key)?;
        let signature = decode_hex::<64>(&self.signature)?;
        if !NodeIdentity::verify_node_id(&public_key, &self.requester_node_id) {
            bail!("challenge requester node ID does not match its public key");
        }
        decode_hex::<32>(&self.nonce).context("invalid challenge nonce")?;
        let key = VerifyingKey::from_bytes(&public_key).context("invalid requester public key")?;
        let bytes = request_signing_bytes(&self.requester_node_id, &self.requester_public_key, &self.nonce, self.issued_at);
        key.verify_strict(&bytes, &ed25519_dalek::Signature::from_bytes(&signature))
            .context("challenge request signature verification failed")?;
        if serde_json::to_vec(self)?.len() > MAX_CHALLENGE_BODY_BYTES {
            bail!("challenge request exceeds body limit");
        }
        Ok(())
    }
}

impl ChallengeResponse {
    pub fn create(identity: &NodeIdentity, request: &ChallengeRequest, now: i64) -> Result<Self> {
        request.verify(now)?;
        let responder_node_id = identity.node_id();
        let responder_public_key = identity.public_key_hex();
        let bytes = response_signing_bytes(
            &responder_node_id, &responder_public_key, &request.nonce,
            request.issued_at, now, &request.requester_node_id,
        );
        Ok(Self {
            responder_node_id,
            responder_public_key,
            nonce: request.nonce.clone(),
            issued_at: now,
            signature: hex_encode(&identity.sign(&bytes)),
        })
    }

    pub fn verify(&self, request: &ChallengeRequest, expected_node_id: &str,
        expected_public_key: &str, now: i64) -> Result<()> {
        request.verify(now)?;
        validate_timestamp(self.issued_at, now)?;
        if self.nonce != request.nonce {
            bail!("peer challenge nonce mismatch (possible replay)");
        }
        if self.responder_node_id != expected_node_id || self.responder_public_key != expected_public_key {
            bail!("peer challenge responder does not match the pinned identity");
        }
        let public_key = decode_hex::<32>(&self.responder_public_key)?;
        let signature = decode_hex::<64>(&self.signature)?;
        if !NodeIdentity::verify_node_id(&public_key, &self.responder_node_id) {
            bail!("peer challenge responder node ID does not match its public key");
        }
        let key = VerifyingKey::from_bytes(&public_key).context("invalid responder public key")?;
        let bytes = response_signing_bytes(
            &self.responder_node_id, &self.responder_public_key, &self.nonce,
            request.issued_at, self.issued_at, &request.requester_node_id,
        );
        key.verify_strict(&bytes, &ed25519_dalek::Signature::from_bytes(&signature))
            .context("peer challenge response signature verification failed")?;
        Ok(())
    }
}

pub fn max_challenge_body_bytes() -> usize { MAX_CHALLENGE_BODY_BYTES }

fn validate_timestamp(timestamp: i64, now: i64) -> Result<()> {
    if timestamp < 0 || timestamp > now.saturating_add(CLOCK_SKEW_SECS)
        || now.saturating_sub(timestamp) > CLOCK_SKEW_SECS {
        bail!("peer challenge timestamp is outside the allowed clock-skew window");
    }
    Ok(())
}

fn request_signing_bytes(node_id: &str, public_key: &str, nonce: &str, issued_at: i64) -> Vec<u8> {
    let timestamp = issued_at.to_string();
    [DOMAIN_REQUEST, node_id.as_bytes(), b"\0", public_key.as_bytes(), b"\0",
     nonce.as_bytes(), b"\0", timestamp.as_bytes()].concat()
}

fn response_signing_bytes(node_id: &str, public_key: &str, nonce: &str,
    request_issued_at: i64, response_issued_at: i64, requester_node_id: &str) -> Vec<u8> {
    let request_timestamp = request_issued_at.to_string();
    let response_timestamp = response_issued_at.to_string();
    [DOMAIN_RESPONSE, node_id.as_bytes(), b"\0", public_key.as_bytes(), b"\0",
     nonce.as_bytes(), b"\0", request_timestamp.as_bytes(), b"\0",
     response_timestamp.as_bytes(), b"\0", requester_node_id.as_bytes()].concat()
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
    fn signed_challenge_round_trip_binds_nonce_and_both_identities() {
        let requester = identity();
        let responder = identity();
        let request = ChallengeRequest::create(&requester, 10_000).unwrap();
        request.verify(10_001).unwrap();
        let response = ChallengeResponse::create(&responder, &request, 10_001).unwrap();
        response.verify(&request, &responder.node_id(), &responder.public_key_hex(), 10_002).unwrap();
    }

    #[test]
    fn altered_nonce_identity_or_signature_is_rejected() {
        let requester = identity();
        let responder = identity();
        let request = ChallengeRequest::create(&requester, 10_000).unwrap();
        let response = ChallengeResponse::create(&responder, &request, 10_001).unwrap();
        let mut replay = response.clone();
        let replacement = if replay.nonce.starts_with("00") { "01" } else { "00" };
        replay.nonce.replace_range(..2, replacement);
        assert_ne!(replay.nonce, response.nonce);
        assert!(replay.verify(&request, &responder.node_id(), &responder.public_key_hex(), 10_002).is_err());
        assert!(response.verify(&request, &requester.node_id(), &requester.public_key_hex(), 10_002).is_err());
        let mut forged = response;
        // Keep the fixture well formed and always different, even for a 00 prefix.
        let original = forged.signature.clone();
        let replacement = if original.starts_with("00") { "01" } else { "00" };
        forged.signature.replace_range(..2, replacement);
        assert_ne!(forged.signature, original);
        assert!(forged.verify(&request, &responder.node_id(), &responder.public_key_hex(), 10_002).is_err());
    }

    #[test]
    fn stale_future_and_malformed_requests_are_rejected() {
        let identity = identity();
        let request = ChallengeRequest::create(&identity, 10_000).unwrap();
        assert!(request.verify(10_121).is_err());
        assert!(request.verify(9_879).is_err());
        let mut malformed = request;
        malformed.nonce = "not-a-nonce".into();
        assert!(malformed.verify(10_001).is_err());
    }

    #[test]
    fn request_signature_is_bound_to_timestamp_and_identity() {
        let identity = identity();
        let mut request = ChallengeRequest::create(&identity, 10_000).unwrap();
        request.issued_at += 1;
        assert!(request.verify(10_001).is_err());
    }
}
