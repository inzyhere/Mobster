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
