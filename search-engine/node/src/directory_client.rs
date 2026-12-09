use crate::{advertisement::SignedAdvertisement, peer_registry::PeerRegistryStore, url_safety};
use anyhow::{Context, Result, bail};
use serde::Deserialize;
use std::{collections::HashSet, path::Path, time::Duration};
use url::Url;

const PAGE_LIMIT: usize = 100;
const MAX_PAGES: usize = 20;
const MAX_BODY_BYTES: usize = 1_048_576;

#[derive(Debug, Deserialize)]
struct DirectorySnapshot {
    protocol_version: u16,
    generated_at: i64,
    next_cursor: Option<String>,
    advertisements: Vec<SignedAdvertisement>,
}

/// Publish this node's signed advertisement to a configured HTTPS directory.
pub async fn publish_advertisement(directory: &str, advertisement: &SignedAdvertisement, now: i64) -> Result<()> {
    advertisement.verify(now).context("refuse to publish an invalid or expired node advertisement")?;
    let mut base = Url::parse(directory).context("parse publication directory URL")?;
    url_safety::validate_crawl_url(base.as_str())
        .context("publication directory URL failed public-address URL policy")?;
    if base.scheme() != "https"
        || base.host_str().is_none()
        || !base.username().is_empty()
        || base.password().is_some()
        || base.query().is_some()
        || base.fragment().is_some()
        || base.port().is_some_and(|port| port != 443)
    {
        bail!("publication directory must be a clean HTTPS URL on the standard port");
    }
    if !base.path().ends_with('/') {
        let path = format!("{}/", base.path());
        base.set_path(&path);
    }
    let endpoint = base.join("v1/directory/peers")?;
    let client = reqwest::Client::builder()
        .https_only(true)
        .redirect(reqwest::redirect::Policy::none())
        .no_proxy()
        .connect_timeout(Duration::from_secs(8))
        .timeout(Duration::from_secs(20))
        .build()
        .context("build directory publication HTTP client")?;
    let response = client.post(endpoint)
        .header(reqwest::header::ACCEPT, "application/json")
        .json(advertisement)
        .send().await.context("publish signed node advertisement")?;
    if response.status().is_redirection() {
        bail!("directory publication redirects are not followed");
    }
    if !response.status().is_success() {
        bail!("directory rejected node advertisement with HTTP {}", response.status());
    }
    Ok(())
}

/// Fetch one configured directory and import only independently verified
/// advertisements. Directory membership never changes a peer's trust state.
pub async fn sync_directory(directory: &str, registry_path: &Path, now: i64) -> Result<(usize, usize)> {
    let mut base = Url::parse(directory).context("parse seed directory URL")?;
    url_safety::validate_crawl_url(base.as_str())
        .context("seed directory URL failed public-address URL policy")?;
    if base.scheme() != "https"
        || base.host_str().is_none()
        || !base.username().is_empty()
        || base.password().is_some()
        || base.query().is_some()
        || base.fragment().is_some()
        || base.port().is_some_and(|port| port != 443)
    {
        bail!("seed directory must be a clean HTTPS URL on the standard port");
    }
    if !base.path().ends_with('/') {
        let path = format!("{}/", base.path());
        base.set_path(&path);
    }
    let endpoint = base.join("v1/directory/peers")?;

    let client = reqwest::Client::builder()
        .https_only(true)
        .redirect(reqwest::redirect::Policy::none())
        .no_proxy()
        .connect_timeout(Duration::from_secs(8))
        .timeout(Duration::from_secs(20))
        .build()
        .context("build seed directory HTTP client")?;

    let mut registry = PeerRegistryStore::open(registry_path)?;
    let mut cursor: Option<String> = None;
    let mut seen_cursors = HashSet::new();
    let mut accepted = 0usize;
    let mut rejected = 0usize;

    for page_number in 0..MAX_PAGES {
        let mut request_url = endpoint.clone();
        {
            let mut pairs = request_url.query_pairs_mut();
            pairs.append_pair("limit", &PAGE_LIMIT.to_string());
            if let Some(value) = cursor.as_deref() {
                if value.len() > 512 {
                    bail!("directory cursor exceeds 512 bytes");
                }
                pairs.append_pair("cursor", value);
            }
        }

        let response = client.get(request_url)
            .header(reqwest::header::ACCEPT, "application/json")
            .send().await.context("fetch seed directory snapshot page")?;
        if response.status().is_redirection() {
            bail!("seed directory redirects are not followed");
        }
        if !response.status().is_success() {
            bail!("seed directory returned HTTP {}", response.status());
        }
        if response.content_length().is_some_and(|length| length > MAX_BODY_BYTES as u64) {
            bail!("seed directory response exceeds 1 MiB");
        }
        let mut response = response;
        let mut body = Vec::new();
        while let Some(chunk) = response.chunk().await.context("read seed directory response")? {
            if body.len().saturating_add(chunk.len()) > MAX_BODY_BYTES {
                bail!("seed directory response exceeds 1 MiB");
            }
            body.extend_from_slice(&chunk);
        }

        let snapshot: DirectorySnapshot = serde_json::from_slice(&body)
            .context("decode seed directory snapshot JSON")?;
        if snapshot.protocol_version != 1 {
            bail!("unsupported seed directory protocol version");
        }
        if snapshot.generated_at < 0 || snapshot.generated_at > now.saturating_add(300) {
            bail!("seed directory snapshot timestamp is invalid");
        }
        if snapshot.advertisements.len() > PAGE_LIMIT {
            bail!("seed directory page contains more than {PAGE_LIMIT} advertisements");
        }

        for advertisement in snapshot.advertisements {
            match registry.register_candidate(&advertisement, now) {
                Ok(()) => accepted += 1,
                Err(error) => {
                    rejected += 1;
                    tracing::warn!(node_id = %advertisement.payload.node_id, %error,
                        "directory advertisement rejected; no trust granted");
                }
            }
        }

        let Some(next) = snapshot.next_cursor.filter(|value| !value.is_empty()) else {
            return Ok((accepted, rejected));
        };
        if !seen_cursors.insert(next.clone()) {
            bail!("seed directory repeated a pagination cursor");
        }
        cursor = Some(next);
        if page_number + 1 == MAX_PAGES {
            tracing::warn!("seed directory sync stopped at the 20-page safety limit");
        }
    }

    Ok((accepted, rejected))
}
