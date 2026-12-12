use std::collections::{BTreeMap, BTreeSet, VecDeque};

/// Hard limits keep graph scoring predictable on low-memory search nodes.
pub const MAX_CENTRALITY_NODES: usize = 10_000;
pub const MAX_CENTRALITY_EDGES: usize = 100_000;
pub const MAX_CENTRALITY_SOURCES: usize = 128;
pub const MAX_CENTRALITY_DEPTH: usize = 6;

/// Recompute and atomically persist the current graph's scores. Returns
/// None when the graph exceeds the snapshot budget; old scores remain intact
/// in that case rather than being replaced by an incomplete calculation.
pub fn score_and_persist_frontier(
    frontier: &mut crate::frontier::Frontier,
    computed_at: i64,
) -> anyhow::Result<Option<usize>> {
    const ALGORITHM_VERSION: &str = "sampled-harmonic-v1";
    let Some(edges) = frontier.host_link_snapshot()? else {
        return Ok(None);
    };
    let scores = sampled_harmonic_centrality(&edges)
        .ok_or_else(|| anyhow::anyhow!("host graph exceeds centrality limits"))?;
    let mut hosts = BTreeSet::new();
    for (source, destination) in &edges {
        hosts.insert(source.as_str());
        hosts.insert(destination.as_str());
    }
    let source_count = hosts.len().min(MAX_CENTRALITY_SOURCES) as u32;
    frontier.replace_host_centrality_scores(
        &scores,
        computed_at,
        ALGORITHM_VERSION,
        edges.len() as u64,
        source_count,
    )?;
    Ok(Some(scores.len()))
}

/// Calculate scores from a complete SQLite frontier snapshot. Oversized
/// graphs return None and are never silently sampled from a truncated prefix.
pub fn score_frontier(
    frontier: &crate::frontier::Frontier,
) -> anyhow::Result<Option<BTreeMap<String, f64>>> {
    let Some(edges) = frontier.host_link_snapshot()? else {
        return Ok(None);
    };
    Ok(sampled_harmonic_centrality(&edges))
}

/// Deterministic sampled harmonic centrality over a directed host graph.
///
/// Scores are the mean reciprocal shortest-path distance from a bounded,
/// evenly-spaced sample of source hosts. This is an independent Mobster
/// implementation; it does not copy Mycel's AGPL-licensed ranking code.
/// The caller must supply a complete snapshot within the declared limits.
pub fn sampled_harmonic_centrality(
    edges: &[(String, String)],
) -> Option<BTreeMap<String, f64>> {
    if edges.len() > MAX_CENTRALITY_EDGES {
        return None;
    }

    let mut hosts = BTreeSet::new();
    for (source, destination) in edges {
        if !valid_host(source) || !valid_host(destination) || source == destination {
            continue;
        }
        hosts.insert(source.as_str());
        hosts.insert(destination.as_str());
        if hosts.len() > MAX_CENTRALITY_NODES {
            return None;
        }
    }
    if hosts.is_empty() {
        return Some(BTreeMap::new());
    }

    let hosts: Vec<String> = hosts.into_iter().map(str::to_owned).collect();
    let mut adjacency: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for (source, destination) in edges {
        if valid_host(source) && valid_host(destination) && source != destination {
            adjacency.entry(source.clone()).or_default().push(destination.clone());
        }
    }
    for destinations in adjacency.values_mut() {
        destinations.sort();
        destinations.dedup();
    }

    let sample_count = hosts.len().min(MAX_CENTRALITY_SOURCES);
    let sources: Vec<&str> = if hosts.len() <= MAX_CENTRALITY_SOURCES {
        hosts.iter().map(String::as_str).collect()
    } else {
        (0..sample_count)
            .map(|index| {
                let position = index * (hosts.len() - 1) / (sample_count - 1);
                hosts[position].as_str()
            })
            .collect()
    };

    let mut totals: BTreeMap<String, f64> =
        hosts.iter().cloned().map(|host| (host, 0.0)).collect();

    for source in &sources {
        let mut distances = BTreeMap::new();
        let mut queue = VecDeque::new();
        distances.insert((*source).to_owned(), 0usize);
        queue.push_back((*source).to_owned());

        while let Some(host) = queue.pop_front() {
            let distance = distances[&host];
            if distance >= MAX_CENTRALITY_DEPTH {
                continue;
            }
            if let Some(neighbors) = adjacency.get(&host) {
                for neighbor in neighbors {
                    if distances.contains_key(neighbor) {
                        continue;
                    }
                    let next_distance = distance + 1;
                    distances.insert(neighbor.clone(), next_distance);
                    queue.push_back(neighbor.clone());
                }
            }
        }

        for (host, distance) in distances {
            if distance > 0 {
                *totals.get_mut(&host).expect("graph host was initialized") +=
                    1.0 / distance as f64;
            }
        }
    }

    let denominator = sources.len() as f64;
    for score in totals.values_mut() {
        *score /= denominator;
    }
    Some(totals)
}

fn valid_host(host: &str) -> bool {
    !host.is_empty()
        && host.len() <= 253
        && host == host.to_ascii_lowercase()
        && !host.ends_with('.')
        && host.bytes().all(|byte| {
            byte.is_ascii_alphanumeric()
                || matches!(byte, b'.' | b'-' | b':' | b'[' | b']')
        })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn directed_harmonic_scores_reflect_shortest_path_reachability() {
        let edges = vec![
            ("a.example".into(), "b.example".into()),
            ("a.example".into(), "c.example".into()),
            ("b.example".into(), "c.example".into()),
        ];
        let scores = sampled_harmonic_centrality(&edges).unwrap();
        assert!(scores["c.example"] > scores["b.example"]);
        assert!(scores["b.example"] > scores["a.example"]);
        assert_eq!(scores.len(), 3);
    }

    #[test]
    fn graph_scoring_is_deterministic_and_ignores_invalid_edges() {
        let edges = vec![
            ("a.example".into(), "b.example".into()),
            ("a.example".into(), "a.example".into()),
            ("Bad Host".into(), "c.example".into()),
        ];
        let first = sampled_harmonic_centrality(&edges).unwrap();
        let second = sampled_harmonic_centrality(&edges).unwrap();
        assert_eq!(first, second);
        assert_eq!(first.len(), 2);
        assert!(first["b.example"] > first["a.example"]);
    }

    #[test]
    fn empty_and_disconnected_graphs_are_safe() {
        assert!(sampled_harmonic_centrality(&[]).unwrap().is_empty());
        let edges = vec![("a.example".into(), "b.example".into())];
        let scores = sampled_harmonic_centrality(&edges).unwrap();
        assert_eq!(scores["a.example"], 0.0);
        assert_eq!(scores["b.example"], 0.5);
    }

    #[test]
    fn scoring_frontier_persists_scores_and_replaces_old_snapshot() {
        let dir = tempfile::tempdir().unwrap();
        let mut frontier = crate::frontier::Frontier::open(
            &dir.path().join("frontier.sqlite")
        ).unwrap();
        frontier.record_host_links(
            "a.example",
            &["b.example".to_owned(), "c.example".to_owned()],
            1,
        ).unwrap();
        frontier.record_host_links(
            "b.example",
            &["c.example".to_owned()],
            2,
        ).unwrap();

        let count = score_and_persist_frontier(&mut frontier, 50).unwrap().unwrap();
        assert_eq!(count, 3);
        let top = frontier.top_host_centrality_scores(10).unwrap();
        assert_eq!(top.len(), 3);
        assert_eq!(top[0].host, "c.example");
        assert_eq!(top[0].computed_at, 50);
    }

    #[test]
    fn frontier_snapshot_can_be_scored_without_partial_graph_reads() {
        let dir = tempfile::tempdir().unwrap();
        let mut frontier = crate::frontier::Frontier::open(
            &dir.path().join("frontier.sqlite")
        ).unwrap();
        frontier.record_host_links(
            "a.example",
            &["b.example".to_owned(), "c.example".to_owned()],
            1,
        ).unwrap();
        frontier.record_host_links(
            "b.example",
            &["c.example".to_owned()],
            2,
        ).unwrap();

        let scores = score_frontier(&frontier).unwrap().unwrap();
        assert!(scores["c.example"] > scores["b.example"]);
        assert!(scores["b.example"] > scores["a.example"]);
    }

    #[test]
    fn oversized_graph_is_rejected_instead_of_scored_partially() {
        let edges = vec![("a.example".into(), "b.example".into()); MAX_CENTRALITY_EDGES + 1];
        assert!(sampled_harmonic_centrality(&edges).is_none());
    }
}
