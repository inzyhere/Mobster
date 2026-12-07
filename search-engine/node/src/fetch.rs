use anyhow::{Context, Result, anyhow, bail};
use reqwest::{
    Client,
    header::{ACCEPT, ACCEPT_ENCODING, CONTENT_LENGTH, IF_MODIFIED_SINCE, IF_NONE_MATCH},
};
use std::{collections::HashSet, net::IpAddr, time::Duration};
use url::Url;

const MAX_BODY_BYTES: usize = 10 * 1024 * 1024;
const MAX_HEADER_BYTES: usize = 64 * 1024;
const MAX_URL_BYTES: usize = 2_048;
const CONNECT_TIMEOUT: Duration = Duration::from_secs(5);
const REQUEST_TIMEOUT: Duration = Duration::from_secs(20);

#[derive(Debug, Clone)]
pub struct FetchedResponse {
    pub final_url: String,
    pub status_code: u16,
    pub status_line: String,
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

/// Fetch without conditional headers. Used for robots.txt and first-time fetches.
pub async fn fetch_public(raw_url: &str) -> Result<FetchedResponse> {
    fetch_public_conditional(raw_url, None, None).await
}

/// Fetch exactly one URL with optional HTTP validators, without following redirects.
pub async fn fetch_public_conditional(
    raw_url: &str,
    etag: Option<&str>,
    last_modified: Option<&str>,
) -> Result<FetchedResponse> {
    let current = crate::url_safety::validate_crawl_url(raw_url)?;
    if current.as_str().len() > MAX_URL_BYTES {
        bail!("crawler URL exceeds {MAX_URL_BYTES} bytes");
    }

    let host = current.host_str().ok_or_else(|| anyhow!("URL has no host"))?.to_owned();
    let port = current.port_or_known_default().ok_or_else(|| anyhow!("URL has no port"))?;
    let pinned = tokio::time::timeout(
        CONNECT_TIMEOUT,
        crate::url_safety::resolve_public_addrs(&host, port),
    ).await.map_err(|_| anyhow!("DNS resolution timed out for {host}"))?
        .with_context(|| format!("resolve public addresses for {host}"))?;

    let mut builder = Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .connect_timeout(CONNECT_TIMEOUT)
        .timeout(REQUEST_TIMEOUT)
        .http1_only()
        .user_agent("MobsterBot/0.1 (+https://github.com/inzyhere/UniversalVideoExtractor)")
        .pool_max_idle_per_host(0);

    if host.parse::<IpAddr>().is_err() {
        builder = builder.resolve_to_addrs(&host, &pinned);
    }

    let client = builder.build().context("build pinned crawler HTTP client")?;
    let mut request = client.get(current.clone())
        .header(ACCEPT, "text/html, text/plain;q=0.9, */*;q=0.1")
        .header(ACCEPT_ENCODING, "identity");
    if let Some(etag) = etag.filter(|value| !value.is_empty() && value.len() <= 4_096) {
        request = request.header(IF_NONE_MATCH, etag);
    }
    if let Some(last_modified) = last_modified.filter(|value| !value.is_empty() && value.len() <= 256) {
        request = request.header(IF_MODIFIED_SINCE, last_modified);
    }
    let response = request.send().await.context("send crawler HTTP request")?;

    let status = response.status();
    let mut connection_tokens = HashSet::new();
    for value in response.headers().get_all("connection").iter() {
        if let Ok(value) = value.to_str() {
            for token in value.split(',') {
                connection_tokens.insert(token.trim().to_ascii_lowercase());
            }
        }
    }
    let mut header_bytes = 0usize;
    let mut headers = Vec::new();
    for (name, value) in response.headers() {
        if should_skip_response_header(name.as_str(), &connection_tokens) { continue; }
        let value = value.to_str().context("response contains a non-text header value")?;
        header_bytes = header_bytes
            .saturating_add(name.as_str().len())
            .saturating_add(value.len())
            .saturating_add(4);
        if header_bytes > MAX_HEADER_BYTES {
            bail!("response headers exceed {MAX_HEADER_BYTES} bytes");
        }
        headers.push((name.as_str().to_owned(), value.to_owned()));
    }

    if let Some(length) = response.headers().get(CONTENT_LENGTH) {
        let length = length.to_str()?.parse::<u64>().context("invalid Content-Length")?;
        if length > MAX_BODY_BYTES as u64 {
            bail!("response body exceeds {MAX_BODY_BYTES} bytes");
        }
    }
    if let Some(encoding) = response.headers().get("content-encoding") {
        let encoding = encoding.to_str()?.trim();
        if !encoding.eq_ignore_ascii_case("identity") {
            bail!("compressed HTTP response bodies are not accepted by the crawler yet");
        }
    }

    let version = match response.version() {
        reqwest::Version::HTTP_10 => "HTTP/1.0",
        _ => "HTTP/1.1",
    };
    let reason = status.canonical_reason().unwrap_or("Unknown");
    let status_line = format!("{version} {} {reason}", status.as_u16());
    let mut body = Vec::new();
    let mut response = response;
    while let Some(chunk) = response.chunk().await.context("read crawler response body")? {
        if body.len().saturating_add(chunk.len()) > MAX_BODY_BYTES {
            bail!("response body exceeds {MAX_BODY_BYTES} bytes");
        }
        body.extend_from_slice(&chunk);
    }

    Ok(FetchedResponse {
        final_url: current.to_string(),
        status_code: status.as_u16(),
        status_line,
        headers,
        body,
    })
}

fn should_skip_response_header(name: &str, connection_tokens: &HashSet<String>) -> bool {
    let name = name.to_ascii_lowercase();
    matches!(
        name.as_str(),
        "connection" | "keep-alive" | "proxy-authenticate" | "proxy-authorization"
            | "proxy-connection" | "te" | "trailer" | "transfer-encoding" | "upgrade"
            | "set-cookie" | "set-cookie2"
    ) || connection_tokens.contains(&name)
}

pub fn is_redirect_status(status: u16) -> bool {
    matches!(status, 301 | 302 | 303 | 307 | 308)
}

pub fn redirect_target(current: &Url, location: &str) -> Result<Url> {
    let next = current.join(location).context("resolve redirect URL")?;
    let next = crate::url_safety::validate_crawl_url(next.as_str())
        .context("redirect target failed crawler URL safety policy")?;
    if current.scheme() == "https" && next.scheme() != "https" {
        bail!("HTTPS-to-HTTP redirect downgrade is blocked");
    }
    if next.as_str().len() > MAX_URL_BYTES {
        bail!("redirect URL exceeds {MAX_URL_BYTES} bytes");
    }
    Ok(next)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn strips_hop_by_hop_and_cookie_headers_before_archiving() {
        let mut connection_tokens = HashSet::new();
        connection_tokens.insert("x-hop".to_owned());
        for name in ["connection", "transfer-encoding", "keep-alive", "set-cookie", "x-hop"] {
            assert!(should_skip_response_header(name, &connection_tokens));
        }
        for name in ["content-type", "content-length", "x-robots-tag", "location"] {
            assert!(!should_skip_response_header(name, &connection_tokens));
        }
    }

    #[test]
    fn recognizes_only_supported_redirect_statuses() {
        for code in [301, 302, 303, 307, 308] {
            assert!(is_redirect_status(code));
        }
        for code in [200, 300, 304, 400, 500] {
            assert!(!is_redirect_status(code));
        }
    }

    #[test]
    fn redirect_targets_are_resolved_and_revalidated() {
        let current = Url::parse("https://example.org/a/page").unwrap();
        let next = redirect_target(&current, "../next").unwrap();
        assert_eq!(next.as_str(), "https://example.org/next");
        assert!(redirect_target(&current, "http://example.org/downgrade").is_err());
    }

    #[test]
    fn redirect_targets_cannot_reach_private_addresses() {
        let current = Url::parse("https://example.org/").unwrap();
        for target in [
            "http://127.0.0.1/admin",
            "http://169.254.169.254/latest/meta-data/",
            "http://localhost/private",
            "file:///etc/passwd",
        ] {
            assert!(redirect_target(&current, target).is_err(), "{target}");
        }
    }
}
