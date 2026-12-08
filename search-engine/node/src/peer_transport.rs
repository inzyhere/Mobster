use anyhow::{Context, Result, bail};
use reqwest::Client;
use std::{net::SocketAddr, time::Duration};
use url::Url;

pub fn validate_peer_endpoint(base_url: &str) -> Result<Url> {
    let parsed = crate::url_safety::validate_crawl_url(base_url)
        .context("peer endpoint failed URL safety validation")?;
    if parsed.scheme() != "https" || parsed.query().is_some() || parsed.fragment().is_some()
        || parsed.port().is_some_and(|port| port != 443)
        || parsed.host_str().and_then(|host| host.parse::<std::net::IpAddr>().ok()).is_some()
    {
        bail!("peer endpoint must be a clean HTTPS URL using a DNS hostname and standard port");
    }
    Ok(parsed)
}

/// Perform the signed identity challenge against the node's fixed API route.
/// The expected key must come from the local trusted registry, never from the
/// remote response itself.
pub async fn verify_peer_identity(
    base_url: &str,
    expected_node_id: &str,
    expected_public_key: &str,
    local_identity: &crate::identity::NodeIdentity,
) -> Result<()> {
    let (client, mut endpoint, _) = build_pinned_client(base_url).await?;
    endpoint.set_path("/v1/peer/challenge");
    endpoint.set_query(None);
    endpoint.set_fragment(None);

    let request = crate::peer_auth::ChallengeRequest::create(local_identity, unix_now())?;
    let response = client.post(endpoint).json(&request).send().await
        .context("send signed peer challenge")?
        .error_for_status().context("peer challenge endpoint returned an error status")?;

    if response.content_length().is_some_and(|length| length > crate::peer_auth::max_challenge_body_bytes() as u64) {
        bail!("peer challenge response exceeds body limit");
    }
    let mut response = response;
    let mut body = Vec::with_capacity(1024);
    while let Some(chunk) = response.chunk().await.context("read peer challenge response")? {
        if body.len().saturating_add(chunk.len()) > crate::peer_auth::max_challenge_body_bytes() {
            bail!("peer challenge response exceeds body limit");
        }
        body.extend_from_slice(&chunk);
    }
    let proof: crate::peer_auth::ChallengeResponse =
        serde_json::from_slice(&body).context("decode peer challenge response")?;
    proof.verify(&request, expected_node_id, expected_public_key, unix_now())
        .context("peer failed pinned Ed25519 identity challenge")?;
    Ok(())
}

fn unix_now() -> i64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default().as_secs().min(i64::MAX as u64) as i64
}

/// Resolve once, reject every non-public DNS answer, and pin the complete
/// accepted address set into the client. Redirects and ambient proxies are off.
pub async fn build_pinned_client(base_url: &str) -> Result<(Client, Url, Vec<SocketAddr>)> {
    let parsed = validate_peer_endpoint(base_url)?;
    let host = parsed.host_str().context("peer endpoint has no hostname")?.to_owned();
    let addresses = crate::url_safety::resolve_public_addrs(&host, 443).await
        .context("peer hostname did not resolve exclusively to public IP addresses")?;
    let client = Client::builder()
        .https_only(true)
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .connect_timeout(Duration::from_secs(3))
        .timeout(Duration::from_secs(8))
        .resolve_to_addrs(&host, &addresses)
        .build()
        .context("build DNS-pinned peer HTTP client")?;
    Ok((client, parsed, addresses))
}


/// Challenge and query a peer over the same DNS-pinned HTTPS client.
/// The pinned identity is supplied by the local trusted registry.
pub async fn query_peer(
    peer: &crate::federation::TrustedPeer,
    local_identity: &crate::identity::NodeIdentity,
    query: &str,
    limit: u8,
) -> Result<crate::peer_search::SignedSearchResponse> {
    let (client, endpoint, _) = build_pinned_client(&peer.base_url).await?;
    query_peer_with_client(&client, endpoint, peer, local_identity, query, limit).await
}

/// Execute the signed challenge/search exchange over an already configured
/// client. Keeping client construction separate allows controlled transport
/// tests to inject a test CA and pinned loopback address without changing the
/// production DNS/public-address policy.
async fn query_peer_with_client(
    client: &Client,
    mut endpoint: Url,
    peer: &crate::federation::TrustedPeer,
    local_identity: &crate::identity::NodeIdentity,
    query: &str,
    limit: u8,
) -> Result<crate::peer_search::SignedSearchResponse> {
    use anyhow::Context;
    use crate::peer_auth::{ChallengeRequest, ChallengeResponse};

    let now = unix_now();
    let challenge = ChallengeRequest::create(local_identity, now)?;
    endpoint.set_path("/v1/peer/challenge");
    endpoint.set_query(None);
    endpoint.set_fragment(None);
    let challenge_response = client.post(endpoint.clone()).json(&challenge).send().await
        .context("send signed peer identity challenge")?
        .error_for_status().context("peer challenge endpoint returned an error status")?;
    let challenge_bytes = read_bounded(challenge_response, crate::peer_auth::max_challenge_body_bytes()).await?;
    let proof: ChallengeResponse = serde_json::from_slice(&challenge_bytes)
        .context("decode signed peer challenge response")?;
    proof.verify(&challenge, &peer.node_id, &peer.public_key, unix_now())
        .context("peer failed pinned identity challenge")?;

    let request = crate::peer_search::SignedSearchRequest::create(
        local_identity, &peer.node_id, query, limit, unix_now(),
    )?;
    endpoint.set_path("/v1/peer/search");
    let response = client.post(endpoint).json(&request).send().await
        .context("send signed peer search query")?
        .error_for_status().context("peer search endpoint returned an error status")?;
    let body = read_bounded(response, crate::peer_search::max_message_bytes()).await?;
    let signed: crate::peer_search::SignedSearchResponse = serde_json::from_slice(&body)
        .context("decode signed peer search response")?;
    signed.verify(&request, &peer.node_id, &peer.public_key, unix_now())
        .context("peer search response failed signature or nonce verification")?;
    Ok(signed)
}

async fn read_bounded(response: reqwest::Response, max_bytes: usize) -> Result<Vec<u8>> {
    use anyhow::bail;
    if response.content_length().is_some_and(|length| length > max_bytes as u64) {
        bail!("peer response exceeds body size limit");
    }
    let mut response = response;
    let mut body = Vec::with_capacity(2048);
    while let Some(chunk) = response.chunk().await.context("read peer response body")? {
        if body.len().saturating_add(chunk.len()) > max_bytes {
            bail!("peer response exceeds body size limit");
        }
        body.extend_from_slice(&chunk);
    }
    Ok(body)
}

fn unix_now() -> i64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default().as_secs().min(i64::MAX as u64) as i64
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn peer_endpoint_requires_https_dns_hostname_and_standard_port() {
        for endpoint in [
            "http://seed.example.org",
            "https://seed.example.org:8443",
            "https://seed.example.org/?token=x",
            "https://seed.example.org/#fragment",
            "https://user:pass@seed.example.org",
            "https://127.0.0.1",
            "https://localhost",
        ] {
            assert!(validate_peer_endpoint(endpoint).is_err(), "{endpoint}");
        }
        assert!(validate_peer_endpoint("https://seed.example.org/api").is_ok());
    }
}
