use anyhow::{Context, Result, bail};
use reqwest::Client;
use std::{net::SocketAddr, time::Duration};
use url::Url;

pub fn validate_peer_endpoint(base_url: &str) -> Result<Url> {
    let original = Url::parse(base_url).context("invalid peer endpoint URL")?;
    if original.fragment().is_some() {
        bail!("peer endpoint must not contain a URL fragment");
    }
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

#[cfg(test)]
mod tests {
    use super::*;


    #[tokio::test]
    async fn pinned_tls_transport_completes_signed_challenge_and_search() {
        let requester_dir = tempfile::tempdir().unwrap();
        let responder_dir = tempfile::tempdir().unwrap();
        let requester = crate::identity::NodeIdentity::load_or_create(requester_dir.path()).unwrap();
        let responder = crate::identity::NodeIdentity::load_or_create(responder_dir.path()).unwrap();
        let expected_node_id = responder.node_id();
        let expected_public_key = responder.public_key_hex();
        let (address, root_pem, server) = start_test_tls_peer(responder, 2).await;
        let client = test_tls_client(address, &root_pem);
        let base_url = format!("https://seed.test:{}", address.port());
        let peer = crate::federation::TrustedPeer {
            node_id: expected_node_id,
            public_key: expected_public_key,
            base_url: base_url.clone(),
        };
        let endpoint = Url::parse(&base_url).unwrap();

        let response = query_peer_with_client(
            &client, endpoint, &peer, &requester, "mobster transport test", 5,
        ).await.unwrap();

        assert_eq!(response.payload.responder_node_id, peer.node_id);
        assert_eq!(response.payload.requester_node_id, requester.node_id());
        assert!(response.payload.results.is_empty());
        server.await.unwrap();
    }

    #[tokio::test]
    async fn pinned_tls_transport_rejects_untrusted_certificate() {
        let requester_dir = tempfile::tempdir().unwrap();
        let responder_dir = tempfile::tempdir().unwrap();
        let wrong_ca = rcgen::generate_simple_self_signed(vec!["seed.test".to_owned()]).unwrap();
        let wrong_ca_pem = wrong_ca.cert.pem();
        let requester = crate::identity::NodeIdentity::load_or_create(requester_dir.path()).unwrap();
        let responder = crate::identity::NodeIdentity::load_or_create(responder_dir.path()).unwrap();
        let (address, _real_root_pem, server) = start_test_tls_peer(responder.clone(), 2).await;
        let client = test_tls_client(address, &wrong_ca_pem);
        let base_url = format!("https://seed.test:{}", address.port());
        let peer = crate::federation::TrustedPeer {
            node_id: responder.node_id(),
            public_key: responder.public_key_hex(),
            base_url: base_url.clone(),
        };

        let result = query_peer_with_client(
            &client, Url::parse(&base_url).unwrap(), &peer, &requester, "must fail TLS", 3,
        ).await;

        assert!(result.is_err(), "an untrusted TLS certificate must be rejected");
        server.await.unwrap();
    }

    fn test_tls_client(address: SocketAddr, root_pem: &str) -> Client {
        test_tls_client_with_timeout(address, root_pem, Duration::from_secs(4))
    }

    fn test_tls_client_with_timeout(address: SocketAddr, root_pem: &str, timeout: Duration) -> Client {
        let root = reqwest::Certificate::from_pem(root_pem.as_bytes()).unwrap();
        Client::builder()
            .https_only(true)
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .connect_timeout(Duration::from_secs(2))
            .timeout(timeout)
            .add_root_certificate(root)
            .resolve_to_addrs("seed.test", &[address])
            .build()
            .unwrap()
    }

    async fn start_test_tls_peer(
        responder: crate::identity::NodeIdentity,
        request_count: usize,
    ) -> (SocketAddr, String, tokio::task::JoinHandle<()>) {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        use tokio_rustls::{TlsAcceptor, rustls};

        let certified = rcgen::generate_simple_self_signed(vec!["seed.test".to_owned()]).unwrap();
        let root_pem = certified.cert.pem();
        let private_key = rustls::pki_types::PrivateKeyDer::Pkcs8(
            rustls::pki_types::PrivatePkcs8KeyDer::from(certified.key_pair.serialize_der()),
        );
        let server_config = rustls::ServerConfig::builder()
            .with_no_client_auth()
            .with_single_cert(vec![certified.cert.der().clone()], private_key)
            .unwrap();
        let acceptor = TlsAcceptor::from(std::sync::Arc::new(server_config));
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let address = listener.local_addr().unwrap();

        let server = tokio::spawn(async move {
            // Each response closes its connection so the tiny test server can
            // handle the challenge and search requests independently.
            for _ in 0..request_count {
                let (tcp, _) = listener.accept().await.unwrap();
                let mut tls = match acceptor.accept(tcp).await {
                    Ok(stream) => stream,
                    Err(_) => return, // expected in the untrusted-certificate test
                };

                let mut headers = Vec::new();
                loop {
                    let mut byte = [0u8; 1];
                    if tls.read_exact(&mut byte).await.is_err() { return; }
                    headers.push(byte[0]);
                    assert!(headers.len() <= 16 * 1024, "test request headers exceeded limit");
                    if headers.ends_with(b"\r\n\r\n") { break; }
                }
                let header_text = std::str::from_utf8(&headers).unwrap();
                let request_line = header_text.lines().next().unwrap();
                let path = request_line.split_whitespace().nth(1).unwrap();
                let content_length = header_text.lines()
                    .find_map(|line| {
                        let (name, value) = line.split_once(':')?;
                        name.eq_ignore_ascii_case("content-length")
                            .then(|| value.trim().parse::<usize>().unwrap())
                    }).unwrap_or(0);
                assert!(content_length <= 64 * 1024);
                let mut body = vec![0u8; content_length];
                tls.read_exact(&mut body).await.unwrap();
                let now = unix_now();

                let response_body = match path {
                    "/v1/peer/challenge" => {
                        let request: crate::peer_auth::ChallengeRequest =
                            serde_json::from_slice(&body).unwrap();
                        serde_json::to_vec(
                            &crate::peer_auth::ChallengeResponse::create(&responder, &request, now).unwrap()
                        ).unwrap()
                    }
                    "/v1/peer/search" => {
                        let request: crate::peer_search::SignedSearchRequest =
                            serde_json::from_slice(&body).unwrap();
                        serde_json::to_vec(
                            &crate::peer_search::SignedSearchResponse::create(&responder, &request, Vec::new(), now).unwrap()
                        ).unwrap()
                    }
                    other => panic!("unexpected peer endpoint: {other}"),
                };
                let response_headers = format!(
                    "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                    response_body.len()
                );
                tls.write_all(response_headers.as_bytes()).await.unwrap();
                tls.write_all(&response_body).await.unwrap();
                tls.shutdown().await.unwrap();
            }
        });

        (address, root_pem, server)
    }

    #[tokio::test]
    async fn pinned_tls_transport_rejects_valid_certificate_with_wrong_peer_identity() {
        let requester_dir = tempfile::tempdir().unwrap();
        let responder_dir = tempfile::tempdir().unwrap();
        let impostor_dir = tempfile::tempdir().unwrap();
        let requester = crate::identity::NodeIdentity::load_or_create(requester_dir.path()).unwrap();
        let responder = crate::identity::NodeIdentity::load_or_create(responder_dir.path()).unwrap();
        let impostor = crate::identity::NodeIdentity::load_or_create(impostor_dir.path()).unwrap();
        let (address, root_pem, server) = start_test_tls_peer(responder, 1).await;
        let client = test_tls_client(address, &root_pem);
        let base_url = format!("https://seed.test:{}", address.port());
        let peer = crate::federation::TrustedPeer {
            node_id: impostor.node_id(),
            public_key: impostor.public_key_hex(),
            base_url: base_url.clone(),
        };

        let result = query_peer_with_client(
            &client, Url::parse(&base_url).unwrap(), &peer, &requester,
            "wrong pinned identity", 3,
        ).await;

        assert!(result.is_err(), "TLS trust must not replace Ed25519 peer identity verification");
        server.await.unwrap();
    }

    #[tokio::test]
    async fn pinned_tls_transport_times_out_when_peer_stalls() {
        let requester_dir = tempfile::tempdir().unwrap();
        let responder_dir = tempfile::tempdir().unwrap();
        let requester = crate::identity::NodeIdentity::load_or_create(requester_dir.path()).unwrap();
        let responder = crate::identity::NodeIdentity::load_or_create(responder_dir.path()).unwrap();
        let (address, root_pem, server) = start_stalled_tls_peer().await;
        let client = test_tls_client_with_timeout(address, &root_pem, Duration::from_millis(200));
        let base_url = format!("https://seed.test:{}", address.port());
        let peer = crate::federation::TrustedPeer {
            node_id: responder.node_id(),
            public_key: responder.public_key_hex(),
            base_url: base_url.clone(),
        };

        let result = query_peer_with_client(
            &client, Url::parse(&base_url).unwrap(), &peer, &requester,
            "timeout test", 3,
        ).await;

        assert!(result.is_err(), "a stalled peer must be bounded by the HTTP timeout");
        server.await.unwrap();
    }

    async fn start_stalled_tls_peer() -> (SocketAddr, String, tokio::task::JoinHandle<()>) {
        use tokio_rustls::{TlsAcceptor, rustls};

        let certified = rcgen::generate_simple_self_signed(vec!["seed.test".to_owned()]).unwrap();
        let root_pem = certified.cert.pem();
        let private_key = rustls::pki_types::PrivateKeyDer::Pkcs8(
            rustls::pki_types::PrivatePkcs8KeyDer::from(certified.key_pair.serialize_der()),
        );
        let server_config = rustls::ServerConfig::builder()
            .with_no_client_auth()
            .with_single_cert(vec![certified.cert.der().clone()], private_key)
            .unwrap();
        let acceptor = TlsAcceptor::from(std::sync::Arc::new(server_config));
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let address = listener.local_addr().unwrap();

        let server = tokio::spawn(async move {
            let (tcp, _) = listener.accept().await.unwrap();
            let _tls = acceptor.accept(tcp).await.unwrap();
            tokio::time::sleep(Duration::from_secs(2)).await;
        });
        (address, root_pem, server)
    }

    #[test]
    fn search_signature_domains_are_nul_terminated_and_distinct() {
        assert!(crate::peer_search::REQUEST_DOMAIN.ends_with(&[0]));
        assert!(crate::peer_search::RESPONSE_DOMAIN.ends_with(&[0]));
        assert_ne!(crate::peer_search::REQUEST_DOMAIN, crate::peer_search::RESPONSE_DOMAIN);
    }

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
