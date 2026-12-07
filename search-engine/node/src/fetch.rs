use anyhow::{Context, Result, anyhow, bail};
use reqwest::{
    Client, StatusCode,
    header::{ACCEPT, ACCEPT_ENCODING, CONTENT_LENGTH, CONTENT_TYPE, LOCATION, USER_AGENT},
};
use std::{collections::HashSet, net::IpAddr, time::Duration};
use url::Url;

const MAX_REDIRECTS: usize = 5;
const MAX_BODY_BYTES: usize = 10 * 1024 * 1024;
const MAX_HEADER_BYTES: usize = 64 * 1024;
const MAX_URL_BYTES: usize = 2_048;
const CONNECT_TIMEOUT: Duration = Duration::from_secs(5);
const REQUEST_TIMEOUT: Duration = Duration::from_secs(20);

#[derive(Debug, Clone)]
pub struct FetchedResponse {
    pub final_url: String,
    pub status_line: String,
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

/// Fetch a single public HTTP(S) resource. Redirects are handled manually so
/// each destination is revalidated and DNS-pinned before a new connection.
/// Environment proxy settings are deliberately disabled to avoid bypassing
/// the pinned resolver.
pub async fn fetch_public(raw_url: &str) -> Result<FetchedResponse> {
    let mut current = crate::url_safety::validate_crawl_url(raw_url)?;
    if current.as_str().len() > MAX_URL_BYTES {
        bail!("crawler URL exceeds {MAX_URL_BYTES} bytes");
    }
    let mut visited = HashSet::new();

    for redirect_count in 0..=MAX_REDIRECTS {
        if !visited.insert(current.as_str().to_owned()) {
            bail!("redirect loop detected");
        }

        let host = current.host_str().ok_or_else(|| anyhow!("URL has no host"))?.to_owned();
        let port = current.port_or_known_default().ok_or_else(|| anyhow!("URL has no port"))?;
        let pinned = crate::url_safety::resolve_public_addrs(&host, port).await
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
        let response = client.get(current.clone())
            .header(ACCEPT, "text/html, text/plain;q=0.9, */*;q=0.1")
            .header(ACCEPT_ENCODING, "identity")
            .send().await.context("send crawler HTTP request")?;

        let status = response.status();
        if is_redirect(status) {
            if redirect_count == MAX_REDIRECTS {
                bail!("crawler exceeded {MAX_REDIRECTS} redirects");
            }
            let location = response.headers().get(LOCATION)
                .ok_or_else(|| anyhow!("redirect response has no Location header"))?
                .to_str().context("redirect Location is not valid text")?;
            let next = current.join(location).context("resolve redirect URL")?;
            let next = crate::url_safety::validate_crawl_url(next.as_str())
                .context("redirect target failed crawler URL safety policy")?;
            if current.scheme() == "https" && next.scheme() != "https" {
                bail!("HTTPS-to-HTTP redirect downgrade is blocked");
            }
            if next.as_str().len() > MAX_URL_BYTES {
                bail!("redirect URL exceeds {MAX_URL_BYTES} bytes");
            }
            current = next;
            continue;
        }

        let mut header_bytes = 0usize;
        let mut headers = Vec::new();
        for (name, value) in response.headers() {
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

        // Content-Type is retained in headers for the WARC/indexing stage.
        let _content_type = headers.iter().find(|(name, _)| name.eq_ignore_ascii_case(CONTENT_TYPE.as_str()));
        return Ok(FetchedResponse {
            final_url: current.to_string(),
            status_line,
            headers,
            body,
        });
    }

    bail!("crawler redirect loop exhausted")
}

fn is_redirect(status: StatusCode) -> bool {
    matches!(status.as_u16(), 301 | 302 | 303 | 307 | 308)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn recognizes_only_supported_redirect_statuses() {
        for code in [301, 302, 303, 307, 308] {
            assert!(is_redirect(StatusCode::from_u16(code).unwrap()));
        }
        for code in [200, 300, 304, 400, 500] {
            assert!(!is_redirect(StatusCode::from_u16(code).unwrap()));
        }
    }

    #[test]
    fn redirect_targets_are_resolved_relative_to_current_url() {
        let current = Url::parse("https://example.org/a/page").unwrap();
        let next = current.join("../next").unwrap();
        assert_eq!(next.as_str(), "https://example.org/next");
        assert!(crate::url_safety::validate_crawl_url(next.as_str()).is_ok());
    }

    #[test]
    fn crawler_policy_rejects_private_redirect_destinations() {
        for target in [
            "http://127.0.0.1/admin",
            "http://169.254.169.254/latest/meta-data/",
            "http://localhost/private",
            "file:///etc/passwd",
        ] {
            assert!(crate::url_safety::validate_crawl_url(target).is_err(), "{target}");
        }
    }
}
