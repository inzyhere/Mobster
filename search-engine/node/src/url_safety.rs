use anyhow::{Result, anyhow, bail};
use std::{
    net::{IpAddr, Ipv4Addr, Ipv6Addr, SocketAddr},
};
use url::Url;

/// Parse a crawl target and reject URL forms that are unsafe or ambiguous.
pub fn validate_crawl_url(raw: &str) -> Result<Url> {
    let mut url = Url::parse(raw)?;
    if !matches!(url.scheme(), "http" | "https") {
        bail!("crawler accepts only HTTP and HTTPS URLs");
    }
    if !url.username().is_empty() || url.password().is_some() {
        bail!("crawler URLs must not contain credentials");
    }
    let host = url.host_str().ok_or_else(|| anyhow!("URL has no host"))?.to_ascii_lowercase();
    if host == "localhost"
        || host.ends_with(".localhost")
        || host.ends_with(".local")
        || host.ends_with(".internal")
    {
        bail!("local and internal hostnames are not crawlable");
    }
    if let Ok(ip) = host.parse::<IpAddr>() {
        if !is_public_ip(ip) {
            bail!("non-public IP addresses are not crawlable");
        }
    }
    if let Some(port) = url.port() {
        let expected = if url.scheme() == "https" { 443 } else { 80 };
        if port != expected {
            bail!("non-standard ports are disabled in the initial crawler");
        }
    }
    url.set_fragment(None);
    Ok(url)
}

/// Normalize discovered page URLs without changing application query parameters.
/// Only well-known analytics parameters are removed; fragments are never sent to servers.
pub fn canonicalize_discovery_url(raw: &str) -> Result<Url> {
    let mut url = validate_crawl_url(raw)?;
    let tracking_names = ["fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "igshid"];
    if let Some(query) = url.query() {
        let retained = url::form_urlencoded::parse(query.as_bytes())
            .filter(|(name, _)| {
                let lower = name.to_ascii_lowercase();
                !lower.starts_with("utm_") && !tracking_names.contains(&lower.as_str())
            })
            .map(|(name, value)| (name.into_owned(), value.into_owned()))
            .collect::<Vec<_>>();
        if retained.is_empty() {
            url.set_query(None);
        } else {
            url.query_pairs_mut().clear().extend_pairs(retained);
        }
    }
    Ok(url)
}

/// Resolve once, reject the whole host if any answer is non-public, then pin
/// this exact result set in the HTTP client's resolver before connecting.
pub async fn resolve_public_addrs(host: &str, port: u16) -> Result<Vec<SocketAddr>> {
    if let Ok(ip) = host.parse::<IpAddr>() {
        if !is_public_ip(ip) {
            bail!("non-public IP address rejected");
        }
        return Ok(vec![SocketAddr::new(ip, port)]);
    }

    let resolved = tokio::net::lookup_host((host, port)).await?;
    let mut addresses = resolved.collect::<Vec<_>>();
    addresses.sort();
    addresses.dedup();
    if addresses.is_empty() {
        bail!("hostname resolved to no addresses");
    }
    if addresses.iter().any(|address| !is_public_ip(address.ip())) {
        bail!("hostname has at least one non-public DNS answer; refusing to crawl");
    }
    Ok(addresses)
}

pub fn is_public_ip(ip: IpAddr) -> bool {
    match ip {
        IpAddr::V4(ip) => is_public_ipv4(ip),
        IpAddr::V6(ip) => is_public_ipv6(ip),
    }
}

fn is_public_ipv4(ip: Ipv4Addr) -> bool {
    let octets = ip.octets();
    let [a, b, c, _] = octets;

    !(ip.is_private()
        || ip.is_loopback()
        || ip.is_link_local()
        || ip.is_broadcast()
        || ip.is_unspecified()
        || ip.is_multicast()
        || a == 0
        || (a == 100 && (64..=127).contains(&b))       // shared address space 100.64/10
        || (a == 192 && b == 0 && c == 0)             // IETF protocol assignments
        || (a == 192 && b == 0 && c == 2)             // documentation
        || (a == 192 && b == 88 && c == 99)            // deprecated 6to4 relay
        || (a == 198 && (b == 18 || b == 19))          // benchmarking
        || (a == 198 && b == 51 && c == 100)           // documentation
        || (a == 203 && b == 0 && c == 113)            // documentation
        || a >= 240)
}

fn ipv6_in_prefix(ip: Ipv6Addr, network: Ipv6Addr, prefix_len: u32) -> bool {
    let mask = if prefix_len == 0 { 0 } else { u128::MAX << (128 - prefix_len) };
    (u128::from(ip) & mask) == (u128::from(network) & mask)
}

fn is_public_ipv6(ip: Ipv6Addr) -> bool {
    if let Some(mapped) = ip.to_ipv4_mapped() {
        return is_public_ipv4(mapped);
    }
    let segments = ip.segments();
    let first = segments[0];
    let is_global_unicast = first & 0xe000 == 0x2000; // 2000::/3
    let is_iana_special = ipv6_in_prefix(ip, "2001::".parse().unwrap(), 23);
    let is_documentation = ipv6_in_prefix(ip, "2001:db8::".parse().unwrap(), 32)
        || ipv6_in_prefix(ip, "3fff::".parse().unwrap(), 20);
    let is_6to4 = ipv6_in_prefix(ip, "2002::".parse().unwrap(), 16);

    is_global_unicast
        && !is_iana_special
        && !is_documentation
        && !is_6to4
        && !ip.is_loopback()
        && !ip.is_unspecified()
        && !ip.is_multicast()
        && !ip.is_unicast_link_local()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_local_private_and_special_ipv4_ranges() {
        for raw in [
            "0.1.2.3", "10.0.0.1", "100.64.0.1", "127.0.0.1",
            "169.254.169.254", "172.16.0.1", "192.168.1.1",
            "192.0.0.1", "192.0.2.1", "198.18.0.1", "198.51.100.1",
            "203.0.113.1", "224.0.0.1", "240.0.0.1",
        ] {
            assert!(!is_public_ip(raw.parse().unwrap()), "{raw} should be rejected");
        }
    }

    #[test]
    fn accepts_public_ipv4_and_ipv6() {
        assert!(is_public_ip("1.1.1.1".parse().unwrap()));
        assert!(is_public_ip("8.8.8.8".parse().unwrap()));
        assert!(is_public_ip("192.0.1.1".parse().unwrap()));
        assert!(is_public_ip("2606:4700:4700::1111".parse().unwrap()));
    }

    #[test]
    fn rejects_private_and_special_ipv6_ranges() {
        for raw in [
            "::", "::1", "fc00::1", "fe80::1", "ff02::1",
            "2001:db8::1", "2001:2::1", "2001:10::1", "2001:20::1",
            "2002::1", "3fff::1",
        ] {
            assert!(!is_public_ip(raw.parse().unwrap()), "{raw} should be rejected");
        }
    }

    #[test]
    fn discovery_urls_strip_tracking_and_fragments_but_preserve_functional_queries() {
        let url = canonicalize_discovery_url(
            "https://EXAMPLE.org/watch?id=42&utm_source=newsletter&FBCLID=abc&lang=en#comments"
        ).unwrap();
        assert_eq!(url.as_str(), "https://example.org/watch?id=42&lang=en");
        let signed = canonicalize_discovery_url(
            "https://example.org/watch?token=abc%2Fdef&expires=123"
        ).unwrap();
        assert_eq!(signed.query(), Some("token=abc%2Fdef&expires=123"));
    }

    #[test]
    fn discovery_url_normalization_keeps_distinct_content_queries() {
        let first = canonicalize_discovery_url("https://example.org/search?q=cats&utm_medium=social").unwrap();
        let second = canonicalize_discovery_url("https://example.org/search?q=dogs").unwrap();
        assert_ne!(first, second);
    }

    #[test]
    fn validates_crawl_url_policy() {
        assert!(validate_crawl_url("https://example.org/path#fragment").is_ok());
        assert!(validate_crawl_url("file:///etc/passwd").is_err());
        assert!(validate_crawl_url("http://127.0.0.1/").is_err());
        assert!(validate_crawl_url("http://localhost/").is_err());
        assert!(validate_crawl_url("https://user:pass@example.org/").is_err());
        assert!(validate_crawl_url("https://example.org:8443/").is_err());
    }
}
