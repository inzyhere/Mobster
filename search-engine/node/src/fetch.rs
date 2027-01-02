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
    if has_non_identity_content_encoding(response.headers()) {
        bail!("compressed or ambiguous HTTP response content encodings are not accepted by the crawler yet");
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

fn has_non_identity_content_encoding(headers: &reqwest::header::HeaderMap) -> bool {
    headers.get_all("content-encoding").iter().any(|value| {
        value.to_str().map_or(true, |value| !value.trim().eq_ignore_ascii_case("identity"))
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
    fn common_crawl_range_headers_accept_an_exact_partial_response() {
        use reqwest::header::{HeaderMap, HeaderValue, CONTENT_LENGTH, CONTENT_RANGE};
        let mut headers = HeaderMap::new();
        headers.insert(CONTENT_RANGE, HeaderValue::from_static("bytes 100-199/1000"));
        headers.insert(CONTENT_LENGTH, HeaderValue::from_static("100"));
        assert!(validate_common_crawl_range_headers(
            reqwest::StatusCode::PARTIAL_CONTENT, &headers, 100, 100
        ).is_ok());
    }

    #[test]
    fn common_crawl_range_headers_reject_zero_and_oversized_lengths() {
        use reqwest::header::HeaderMap;
        let headers = HeaderMap::new();
        assert!(validate_common_crawl_range_headers(
            reqwest::StatusCode::PARTIAL_CONTENT, &headers, 0, 0
        ).is_err());
        assert!(validate_common_crawl_range_headers(
            reqwest::StatusCode::PARTIAL_CONTENT, &headers, 0, COMMON_CRAWL_MAX_RANGE_BYTES + 1
        ).is_err());
    }

    #[test]
    fn common_crawl_range_headers_reject_invalid_status_and_ranges() {
        use reqwest::header::{HeaderMap, HeaderValue, CONTENT_LENGTH, CONTENT_RANGE};
        let mut headers = HeaderMap::new();
        headers.insert(CONTENT_RANGE, HeaderValue::from_static("bytes 100-199/1000"));
        headers.insert(CONTENT_LENGTH, HeaderValue::from_static("100"));
        assert!(validate_common_crawl_range_headers(
            reqwest::StatusCode::OK, &headers, 100, 100
        ).is_err());

        for value in ["bytes 101-199/1000", "bytes 100-199/199", "bytes 100-199/*"] {
            headers.insert(CONTENT_RANGE, HeaderValue::from_str(value).unwrap());
            assert!(validate_common_crawl_range_headers(
                reqwest::StatusCode::PARTIAL_CONTENT, &headers, 100, 100
            ).is_err(), "{value}");
        }
        headers.remove(CONTENT_RANGE);
        assert!(validate_common_crawl_range_headers(
            reqwest::StatusCode::PARTIAL_CONTENT, &headers, 100, 100
        ).is_err());
    }

    #[test]
    fn common_crawl_range_headers_reject_encoded_or_wrong_length_bodies() {
        use reqwest::header::{HeaderMap, HeaderValue, CONTENT_ENCODING, CONTENT_LENGTH, CONTENT_RANGE};
        let mut headers = HeaderMap::new();
        headers.insert(CONTENT_RANGE, HeaderValue::from_static("bytes 0-9/100"));
        headers.insert(CONTENT_LENGTH, HeaderValue::from_static("10"));
        headers.insert(CONTENT_ENCODING, HeaderValue::from_static("gzip"));
        assert!(validate_common_crawl_range_headers(
            reqwest::StatusCode::PARTIAL_CONTENT, &headers, 0, 10
        ).is_err());
        headers.remove(CONTENT_ENCODING);
        headers.insert(CONTENT_LENGTH, HeaderValue::from_static("9"));
        assert!(validate_common_crawl_range_headers(
            reqwest::StatusCode::PARTIAL_CONTENT, &headers, 0, 10
        ).is_err());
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



fn valid_common_crawl_warc_filename(filename: &str) -> bool {
    filename.len() <= 2_048
        && filename.starts_with("crawl-data/")
        && filename.ends_with(".warc.gz")
        && !filename.contains("..")
        && !filename.contains('\\')
        && !filename.contains('?')
        && !filename.contains('#')
        && !filename.contains('%')
        && !filename.bytes().any(|byte| byte.is_ascii_control())
        && filename.split('/').all(|segment| !segment.is_empty())
}

const COMMON_CRAWL_MAX_RANGE_BYTES: u64 = 12 * 1024 * 1024;

fn validate_common_crawl_range_headers(
    status: reqwest::StatusCode,
    headers: &reqwest::header::HeaderMap,
    offset: u64,
    length: u64,
) -> Result<()> {
    use reqwest::header::{CONTENT_LENGTH, CONTENT_RANGE};

    if length == 0 || length > COMMON_CRAWL_MAX_RANGE_BYTES {
        bail!("Common Crawl WARC range length must be between 1 byte and {COMMON_CRAWL_MAX_RANGE_BYTES} bytes");
    }
    if status != reqwest::StatusCode::PARTIAL_CONTENT {
        bail!("Common Crawl range request returned HTTP {status}; expected 206 Partial Content");
    }
    if has_non_identity_content_encoding(headers) {
        bail!("encoded or ambiguous Common Crawl range responses are not accepted");
    }
    let end = offset.checked_add(length - 1)
        .ok_or_else(|| anyhow!("Common Crawl WARC byte range overflows"))?;
    let expected_range = format!("bytes {offset}-{end}/");
    let content_range = headers.get(CONTENT_RANGE)
        .ok_or_else(|| anyhow!("Common Crawl response omitted Content-Range"))?
        .to_str().context("invalid Common Crawl Content-Range")?;
    let total = content_range.strip_prefix(&expected_range)
        .filter(|value| !value.is_empty() && value.bytes().all(|byte| byte.is_ascii_digit()))
        .and_then(|value| value.parse::<u64>().ok())
        .ok_or_else(|| anyhow!("Common Crawl Content-Range does not match the requested byte interval"))?;
    if total <= end {
        bail!("Common Crawl Content-Range total is smaller than the requested interval");
    }
    if let Some(value) = headers.get(CONTENT_LENGTH) {
        let actual = value.to_str()?.parse::<u64>().context("invalid Common Crawl Content-Length")?;
        if actual != length {
            bail!("Common Crawl Content-Length does not match the requested range");
        }
    }
    Ok(())
}

/// Fetch one Common Crawl WARC byte range through the same DNS-pinned,
/// redirect-disabled transport boundary as ordinary Mobster crawling.
/// The manifest supplies only a path and byte coordinates; it never supplies
/// an arbitrary host or URL.
pub async fn fetch_common_crawl_warc_range(
    filename: &str,
    offset: u64,
    length: u64,
) -> Result<Vec<u8>> {
    use reqwest::header::{CONTENT_RANGE, RANGE};

    if !valid_common_crawl_warc_filename(filename) {
        bail!("invalid Common Crawl WARC filename");
    }
    if length == 0 || length > COMMON_CRAWL_MAX_RANGE_BYTES {
        bail!("Common Crawl WARC range length must be between 1 byte and {COMMON_CRAWL_MAX_RANGE_BYTES} bytes");
    }
    let end = offset.checked_add(length - 1)
        .ok_or_else(|| anyhow!("Common Crawl WARC byte range overflows"))?;
    let url = Url::parse(&format!("https://data.commoncrawl.org/{filename}"))?;
    if url.host_str() != Some("data.commoncrawl.org")
        || url.scheme() != "https"
        || url.query().is_some()
        || url.fragment().is_some()
    {
        bail!("Common Crawl WARC URL failed origin validation");
    }

    let host = "data.commoncrawl.org";
    let port = 443;
    let pinned = tokio::time::timeout(
        CONNECT_TIMEOUT,
        crate::url_safety::resolve_public_addrs(host, port),
    ).await.map_err(|_| anyhow!("DNS resolution timed out for {host}"))?
        .with_context(|| format!("resolve public addresses for {host}"))?;
    let client = Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .connect_timeout(CONNECT_TIMEOUT)
        .timeout(REQUEST_TIMEOUT)
        .http1_only()
        .user_agent("MobsterBot/0.1 (+https://github.com/inzyhere/UniversalVideoExtractor)")
        .pool_max_idle_per_host(0)
        .resolve_to_addrs(host, &pinned)
        .build()
        .context("build pinned Common Crawl HTTP client")?;

    fetch_common_crawl_range_with_client(&client, url, offset, length).await
}

/// Execute and validate a single WARC range request. The production caller
/// supplies a DNS-pinned client and an origin-validated Common Crawl URL;
/// tests use a loopback client to exercise the real HTTP response path.
async fn fetch_common_crawl_range_with_client(
    client: &Client,
    url: Url,
    offset: u64,
    length: u64,
) -> Result<Vec<u8>> {
    use reqwest::header::{ACCEPT_ENCODING, RANGE};

    if length == 0 || length > COMMON_CRAWL_MAX_RANGE_BYTES {
        bail!("Common Crawl WARC range length must be between 1 byte and {COMMON_CRAWL_MAX_RANGE_BYTES} bytes");
    }
    let end = offset.checked_add(length - 1)
        .ok_or_else(|| anyhow!("Common Crawl WARC byte range overflows"))?;
    let response = client.get(url)
        .header(ACCEPT_ENCODING, "identity")
        .header(RANGE, format!("bytes={offset}-{end}"))
        .send().await.context("request Common Crawl WARC byte range")?;
    validate_common_crawl_range_headers(response.status(), response.headers(), offset, length)?;

    let mut body = Vec::with_capacity(length as usize);
    let mut response = response;
    while let Some(chunk) = response.chunk().await.context("read Common Crawl WARC range")? {
        if (body.len() as u64).saturating_add(chunk.len() as u64) > length {
            bail!("Common Crawl returned more bytes than requested");
        }
        body.extend_from_slice(&chunk);
    }
    if body.len() as u64 != length {
        bail!("Common Crawl returned a truncated byte range");
    }
    Ok(body)
}


#[cfg(test)]
mod common_crawl_http_tests {
    use super::*;
    use tokio::{io::{AsyncReadExt, AsyncWriteExt}, net::TcpListener};

    async fn serve_once(response: &'static str) -> (Url, tokio::task::JoinHandle<String>) {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let address = listener.local_addr().unwrap();
        let task = tokio::spawn(async move {
            let (mut stream, _) = listener.accept().await.unwrap();
            let mut request = vec![0u8; 4096];
            let count = stream.read(&mut request).await.unwrap();
            let request = String::from_utf8_lossy(&request[..count]).to_string();
            stream.write_all(response.as_bytes()).await.unwrap();
            request
        });
        (Url::parse(&format!("http://{address}/fixture.warc.gz")).unwrap(), task)
    }

    #[test]
    fn every_content_encoding_header_must_be_identity() {
        use reqwest::header::{HeaderMap, HeaderValue};
        let mut headers = HeaderMap::new();
        assert!(!has_non_identity_content_encoding(&headers));
        headers.append("content-encoding", HeaderValue::from_static("identity"));
        assert!(!has_non_identity_content_encoding(&headers));
        headers.append("content-encoding", HeaderValue::from_static("gzip"));
        assert!(has_non_identity_content_encoding(&headers));
        headers.clear();
        headers.append("content-encoding", HeaderValue::from_static("identity, gzip"));
        assert!(has_non_identity_content_encoding(&headers));
        headers.clear();
        headers.append("content-encoding", HeaderValue::from_static(" "));
        assert!(has_non_identity_content_encoding(&headers));
    }

    fn test_client() -> Client {
        Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .timeout(Duration::from_secs(3))
            .build()
            .unwrap()
    }

    #[tokio::test]
    async fn actual_http_client_sends_range_and_accepts_exact_206_body() {
        let (url, server) = serve_once(
            "HTTP/1.1 206 Partial Content\r\nContent-Range: bytes 10-14/100\r\nContent-Length: 5\r\nConnection: close\r\n\r\nabcde"
        ).await;
        let body = fetch_common_crawl_range_with_client(&test_client(), url, 10, 5).await.unwrap();
        let request = server.await.unwrap().to_ascii_lowercase();
        assert!(request.contains("range: bytes=10-14"));
        assert!(request.contains("accept-encoding: identity"));
        assert_eq!(body, b"abcde");
    }

    #[tokio::test]
    async fn actual_http_client_rejects_200_and_mismatched_content_range() {
        let (url, server) = serve_once(
            "HTTP/1.1 200 OK\r\nContent-Length: 5\r\nConnection: close\r\n\r\nabcde"
        ).await;
        assert!(fetch_common_crawl_range_with_client(&test_client(), url, 10, 5).await.is_err());
        server.await.unwrap();

        let (url, server) = serve_once(
            "HTTP/1.1 206 Partial Content\r\nContent-Range: bytes 11-15/100\r\nContent-Length: 5\r\nConnection: close\r\n\r\nabcde"
        ).await;
        assert!(fetch_common_crawl_range_with_client(&test_client(), url, 10, 5).await.is_err());
        server.await.unwrap();
    }

    #[tokio::test]
    async fn actual_http_client_rejects_truncated_range_body() {
        let (url, server) = serve_once(
            "HTTP/1.1 206 Partial Content\r\nContent-Range: bytes 10-14/100\r\nContent-Length: 5\r\nConnection: close\r\n\r\nab"
        ).await;
        assert!(fetch_common_crawl_range_with_client(&test_client(), url, 10, 5).await.is_err());
        server.await.unwrap();
    }
}
