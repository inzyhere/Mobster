use anyhow::{Context, Result, bail};
use std::collections::{BTreeMap, HashSet};
use url::Url;

const MAX_TRUSTED_PEERS: usize = 64;
const MAX_PEER_RESULTS: usize = 100;
const RRF_K: f64 = 60.0;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TrustedPeer {
    /// Operator-pinned logical identity. The transport layer must verify that
    /// the remote node proves this identity before accepting its results.
    pub node_id: String,
    /// Locally pinned Ed25519 public key from the approved advertisement.
    /// Never replace this with a key supplied by a live peer response.
    pub public_key: String,
    /// HTTPS base URL configured by the local node operator.
    pub base_url: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AlternateSource {
    pub title: String,
    pub url: String,
    pub domain: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PeerHit {
    pub title: String,
    pub url: String,
    pub domain: String,
    pub snippet: String,
    pub alternate_sources: Vec<AlternateSource>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PeerResults {
    pub node_id: String,
    /// Results must be in the peer's local rank order (best first).
    pub results: Vec<PeerHit>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct MergedHit {
    pub title: String,
    pub url: String,
    pub domain: String,
    pub snippet: String,
    pub fused_score: f64,
    pub source_nodes: Vec<String>,
    pub alternate_sources: Vec<AlternateSource>,
}

#[derive(Debug, Clone, Default)]
pub struct PeerRegistry {
    peers: BTreeMap<String, TrustedPeer>,
}

impl PeerRegistry {
    pub fn new(peers: Vec<TrustedPeer>) -> Result<Self> {
        if peers.len() > MAX_TRUSTED_PEERS {
            bail!("trusted peer count exceeds {MAX_TRUSTED_PEERS}");
        }
        let mut registry = Self::default();
        let mut urls = HashSet::new();
        for peer in peers {
            validate_node_id(&peer.node_id)?;
            let parsed = Url::parse(&peer.base_url)?;
            crate::url_safety::validate_crawl_url(&peer.base_url)
                .context("trusted peer URL failed public-address URL policy")?;
            if parsed.scheme() != "https"
                || parsed.host_str().is_none()
                || !parsed.username().is_empty()
                || parsed.password().is_some()
                || parsed.query().is_some()
                || parsed.fragment().is_some()
            {
                bail!("trusted peer base URL must be a clean HTTPS origin or base path");
            }
            if parsed.port().is_some_and(|port| port != 443) {
                bail!("trusted peer must use standard HTTPS port");
            }
            let normalized = normalize_peer_url(&parsed);
            if !urls.insert(normalized) {
                bail!("duplicate trusted peer URL");
            }
            if registry.peers.insert(peer.node_id.clone(), peer).is_some() {
                bail!("duplicate trusted peer node identity");
            }
        }
        Ok(registry)
    }

    pub fn peers(&self) -> impl Iterator<Item = &TrustedPeer> {
        self.peers.values()
    }

    pub fn contains(&self, node_id: &str) -> bool {
        self.peers.contains_key(node_id)
    }

    pub fn len(&self) -> usize {
        self.peers.len()
    }

    pub fn is_empty(&self) -> bool {
        self.peers.is_empty()
    }
}

fn validate_node_id(node_id: &str) -> Result<()> {
    if !(16..=128).contains(&node_id.len())
        || !node_id.bytes().all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_'))
    {
        bail!("node identity must be 16-128 ASCII letters, digits, '-' or '_'");
    }
    Ok(())
}

fn normalize_peer_url(url: &Url) -> String {
    let mut normalized = url.clone();
    normalized.set_fragment(None);
    normalized.to_string().trim_end_matches('/').to_owned()
}

fn canonical_result_url(raw: &str) -> Option<(String, String)> {
    crate::url_safety::validate_crawl_url(raw).ok()?;
    let mut url = Url::parse(raw).ok()?;
    if !matches!(url.scheme(), "http" | "https")
        || url.host_str().is_none()
        || !url.username().is_empty()
        || url.password().is_some()
    {
        return None;
    }
    url.set_fragment(None);
    let host = url.host_str()?.to_ascii_lowercase();
    Some((url.to_string(), host))
}

/// Merge independently ranked peer results without comparing their raw
/// Tantivy scores. Reciprocal-rank fusion combines rank positions instead.
/// Invalid URLs and duplicate entries from a single peer are discarded.
pub fn merge_ranked_results(registry: &PeerRegistry, batches: &[PeerResults], limit: usize) -> Vec<MergedHit> {
    merge_ranked_results_with_local(registry, batches, "", limit)
}

pub fn merge_ranked_results_with_local(registry: &PeerRegistry, batches: &[PeerResults], local_node_id: &str, limit: usize) -> Vec<MergedHit> {
    if limit == 0 {
        return Vec::new();
    }
    let mut merged: BTreeMap<String, MergedHit> = BTreeMap::new();
    let mut seen_nodes = HashSet::new();

    for batch in batches.iter().take(MAX_TRUSTED_PEERS) {
        if (batch.node_id != local_node_id && !registry.contains(&batch.node_id)) || !seen_nodes.insert(batch.node_id.clone()) {
            continue;
        }
        let mut seen_urls = HashSet::new();
        for (rank_index, hit) in batch.results.iter().take(MAX_PEER_RESULTS).enumerate() {
            let Some((canonical_url, host)) = canonical_result_url(&hit.url) else {
                continue;
            };
            if !seen_urls.insert(canonical_url.clone()) {
                continue;
            }
            let rank = rank_index + 1;
            let contribution = 1.0 / (RRF_K + rank as f64);
            let entry = merged.entry(canonical_url.clone()).or_insert_with(|| MergedHit {
                title: hit.title.chars().take(512).collect(),
                url: canonical_url.clone(),
                domain: if hit.domain.is_empty() { host.clone() } else { hit.domain.chars().take(253).collect() },
                snippet: hit.snippet.chars().take(1_000).collect(),
                fused_score: 0.0,
                source_nodes: Vec::new(),
                alternate_sources: Vec::new(),
            });
            entry.fused_score += contribution;
            if !entry.source_nodes.contains(&batch.node_id) {
                entry.source_nodes.push(batch.node_id.clone());
            }
            for source in &hit.alternate_sources {
                let Some((source_url, source_host)) = canonical_result_url(&source.url) else { continue; };
                if source_url == entry.url || entry.alternate_sources.len() >= 10
                    || entry.alternate_sources.iter().any(|existing| existing.url == source_url)
                { continue; }
                entry.alternate_sources.push(AlternateSource {
                    title: source.title.chars().take(512).collect(),
                    url: source_url,
                    domain: if source.domain.is_empty() { source_host } else { source.domain.chars().take(253).collect() },
                });
            }
            // Keep the best-ranked peer's display fields, not whichever peer
            // happened to finish its request first.
            if rank == 1 {
                entry.title = hit.title.chars().take(512).collect();
                entry.domain = if hit.domain.is_empty() { host } else { hit.domain.chars().take(253).collect() };
                entry.snippet = hit.snippet.chars().take(1_000).collect();
            }
        }
    }

    let mut candidates = merged.into_values().collect::<Vec<_>>();
    candidates.sort_by(|a, b| {
        b.fused_score.total_cmp(&a.fused_score)
            .then_with(|| a.url.cmp(&b.url))
    });

    // First pass favors host diversity; second pass fills remaining slots.
    let mut selected = Vec::with_capacity(limit.min(candidates.len()));
    let mut selected_urls = HashSet::new();
    let mut selected_hosts = HashSet::new();
    for hit in &candidates {
        let host = canonical_result_url(&hit.url).map(|(_, host)| host).unwrap_or_default();
        if selected_hosts.insert(host) {
            selected_urls.insert(hit.url.clone());
            selected.push(hit.clone());
            if selected.len() == limit { return selected; }
        }
    }
    for hit in candidates {
        if selected.len() == limit { break; }
        if selected_urls.insert(hit.url.clone()) {
            selected.push(hit);
        }
    }
    selected
}

#[cfg(test)]
mod tests {
    use super::*;

    fn hit(url: &str, title: &str) -> PeerHit {
        PeerHit {
            title: title.into(),
            url: url.into(),
            domain: String::new(),
            snippet: format!("snippet for {title}"),
            alternate_sources: Vec::new(),
        }
    }

    #[test]
    fn registry_accepts_only_unique_clean_https_peers() {
        let registry = PeerRegistry::new(vec![
            TrustedPeer {
                node_id: "node_identity_0001".into(),
                public_key: "00".repeat(32),
                base_url: "https://search-one.example".into(),
            },
            TrustedPeer {
                node_id: "node_identity_0002".into(),
                public_key: "00".repeat(32),
                base_url: "https://search-two.example/api".into(),
            },
        ]).unwrap();
        assert_eq!(registry.len(), 2);
        assert!(registry.contains("node_identity_0001"));
        assert!(PeerRegistry::new(vec![TrustedPeer {
            node_id: "node_identity_0003".into(),
            public_key: "00".repeat(32),
            base_url: "http://search.example".into(),
        }]).is_err());
        assert!(PeerRegistry::new(vec![TrustedPeer {
            node_id: "node_identity_0004".into(),
            public_key: "00".repeat(32),
            base_url: "https://127.0.0.1:443".into(),
        }]).is_err());
    }

    #[test]
    fn registry_rejects_duplicate_identity_and_duplicate_endpoint() {
        let peer = TrustedPeer {
            node_id: "node_identity_0001".into(),
            public_key: "00".repeat(32),
            base_url: "https://search.example".into(),
        };
        assert!(PeerRegistry::new(vec![peer.clone(), peer.clone()]).is_err());
        assert!(PeerRegistry::new(vec![
            peer.clone(),
            TrustedPeer {
                node_id: "node_identity_0002".into(),
                public_key: "00".repeat(32),
                base_url: "https://search.example/".into(),
            },
        ]).is_err());
    }

    #[test]
    fn rank_fusion_deduplicates_urls_and_combines_peer_ranks() {
        let batches = vec![
            PeerResults {
                node_id: "node_identity_0001".into(),
                results: vec![
                    hit("https://example.org/a#section", "A"),
                    hit("https://example.org/b", "B"),
                ],
            },
            PeerResults {
                node_id: "node_identity_0002".into(),
                results: vec![
                    hit("https://example.org/b", "B from peer two"),
                    hit("https://example.org/a", "A from peer two"),
                ],
            },
        ];
        let registry = PeerRegistry::new(vec![
            TrustedPeer { node_id: "node_identity_0001".into(), public_key: "00".repeat(32), base_url: "https://peer-one.example".into() },
            TrustedPeer { node_id: "node_identity_0002".into(), public_key: "00".repeat(32), base_url: "https://peer-two.example".into() },
        ]).unwrap();
        let merged = merge_ranked_results(&registry, &batches, 10);
        assert_eq!(merged.len(), 2);
        let a = merged.iter().find(|item| item.url.ends_with("/a")).unwrap();
        let b = merged.iter().find(|item| item.url.ends_with("/b")).unwrap();
        assert_eq!(a.source_nodes.len(), 2);
        assert_eq!(b.source_nodes.len(), 2);
        assert_eq!(a.fused_score, b.fused_score);
    }

    #[test]
    fn fusion_derives_primary_and_alternate_domains_from_urls() {
        let mut primary = hit("https://real-publisher.example/story", "Story");
        primary.domain = "spoofed-publisher.example".into();
        primary.alternate_sources.push(AlternateSource {
            title: "Mirror".into(),
            url: "https://real-mirror.example/story".into(),
            domain: "spoofed-mirror.example".into(),
        });
        let batch = PeerResults {
            node_id: "node_identity_0001".into(),
            results: vec![primary],
        };
        let registry = PeerRegistry::new(vec![TrustedPeer {
            node_id: "node_identity_0001".into(),
            public_key: "00".repeat(32),
            base_url: "https://peer-one.example".into(),
        }]).unwrap();
        let merged = merge_ranked_results(&registry, &[batch], 10);
        assert_eq!(merged[0].domain, "real-publisher.example");
        assert_eq!(merged[0].alternate_sources[0].domain, "real-mirror.example");
    }

    #[test]
    fn fusion_rejects_invalid_urls_and_duplicate_peer_batches() {
        let batch = PeerResults {
            node_id: "node_identity_0001".into(),
            results: vec![hit("file:///etc/passwd", "bad"), hit("https://example.org/good", "good")],
        };
        let registry = PeerRegistry::new(vec![TrustedPeer {
            node_id: "node_identity_0001".into(), public_key: "00".repeat(32), base_url: "https://peer-one.example".into(),
        }]).unwrap();
        let merged = merge_ranked_results(&registry, &[batch.clone(), batch], 10);
        assert_eq!(merged.len(), 1);
        assert!(merged[0].url.starts_with("https://"));
    }

    #[test]
    fn fusion_prefers_host_diversity_when_scores_are_close() {
        let batches = vec![PeerResults {
            node_id: "node_identity_0001".into(),
            results: vec![
                hit("https://same.example/one", "one"),
                hit("https://same.example/two", "two"),
                hit("https://other.example/three", "three"),
            ],
        }];
        let registry = PeerRegistry::new(vec![TrustedPeer {
            node_id: "node_identity_0001".into(), public_key: "00".repeat(32), base_url: "https://peer-one.example".into(),
        }]).unwrap();
        let merged = merge_ranked_results(&registry, &batches, 2);
        assert_eq!(merged.len(), 2);
        assert!(merged.iter().any(|item| item.url.ends_with("/three")));
    }
}
