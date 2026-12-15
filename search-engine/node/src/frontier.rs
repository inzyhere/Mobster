use anyhow::{Context, Result, anyhow, bail};
use rusqlite::{Connection, OptionalExtension, TransactionBehavior, params};
use std::{collections::HashSet, path::Path};

const MAX_FRONTIER_ITEMS: i64 = 1_000_000;
const MAX_URL_BYTES: usize = 2_048;
const MAX_HOST_BYTES: usize = 253;
pub(crate) const MAX_DEPTH: u32 = 32;
const MAX_LEASE_SECONDS: i64 = 3_600;
const MAX_CLAIM_BATCH: usize = 100;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CrawlJob {
    pub url: String,
    pub host: String,
    pub depth: u32,
    pub attempts: u32,
    pub lease_until: i64,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CachedRobots {
    pub status_code: u16,
    pub body: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PageValidators {
    pub etag: Option<String>,
    pub last_modified: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OriginSchedule {
    pub host: String,
    pub next_allowed_at: i64,
    pub crawl_delay_ms: u64,
}

#[derive(Debug, Clone, PartialEq)]
pub struct HostCentralityScore {
    pub host: String,
    pub score: f64,
    pub computed_at: i64,
    pub algorithm_version: String,
    pub graph_edge_count: u64,
    pub source_count: u32,
}

/// Durable, bounded crawl frontier. This module does not perform network I/O:
/// callers must validate URLs and enforce robots/DNS policy before fetching.
pub struct Frontier {
    connection: Connection,
}

impl Frontier {
    pub fn open(path: &Path) -> Result<Self> {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)
                .with_context(|| format!("create frontier directory {}", parent.display()))?;
        }
        let connection = Connection::open(path)
            .with_context(|| format!("open crawl frontier {}", path.display()))?;
        connection.busy_timeout(std::time::Duration::from_secs(5))?;
        connection.execute_batch(
            "PRAGMA journal_mode = WAL;
             PRAGMA synchronous = FULL;
             PRAGMA foreign_keys = ON;
             CREATE TABLE IF NOT EXISTS frontier (
                 url TEXT PRIMARY KEY NOT NULL,
                 host TEXT NOT NULL,
                 depth INTEGER NOT NULL CHECK(depth >= 0 AND depth <= 32),
                 state TEXT NOT NULL CHECK(state IN ('queued', 'leased', 'done', 'failed')),
                 next_fetch_at INTEGER NOT NULL,
                 lease_until INTEGER,
                 attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts >= 0),
                 discovered_at INTEGER NOT NULL,
                 completed_at INTEGER,
                 last_error TEXT
             );
             CREATE INDEX IF NOT EXISTS frontier_due_idx
                 ON frontier(state, next_fetch_at, lease_until);
             CREATE INDEX IF NOT EXISTS frontier_host_idx
                 ON frontier(host, state);
             CREATE TABLE IF NOT EXISTS origin_schedule (
                 host TEXT PRIMARY KEY NOT NULL,
                 next_allowed_at INTEGER NOT NULL DEFAULT 0,
                 crawl_delay_ms INTEGER NOT NULL DEFAULT 1000 CHECK(crawl_delay_ms >= 0),
                 robots_body TEXT,
                 robots_status INTEGER,
                 robots_fetched_at INTEGER
             );
             CREATE TABLE IF NOT EXISTS publisher_crawl_budget (
                 publisher TEXT PRIMARY KEY NOT NULL,
                 window_start INTEGER NOT NULL,
                 attempts INTEGER NOT NULL CHECK(attempts >= 0)
             );
             CREATE TABLE IF NOT EXISTS robots_cache (
                 origin TEXT PRIMARY KEY NOT NULL,
                 robots_body TEXT NOT NULL,
                 robots_status INTEGER NOT NULL CHECK(robots_status BETWEEN 100 AND 599),
                 robots_fetched_at INTEGER NOT NULL
             );
             CREATE TABLE IF NOT EXISTS page_validators (
                 url TEXT PRIMARY KEY NOT NULL,
                 etag TEXT,
                 last_modified TEXT,
                 updated_at INTEGER NOT NULL
             );
             CREATE TABLE IF NOT EXISTS host_link_edges (
                 source_host TEXT NOT NULL,
                 destination_host TEXT NOT NULL,
                 first_seen_at INTEGER NOT NULL,
                 last_seen_at INTEGER NOT NULL,
                 observations INTEGER NOT NULL DEFAULT 1 CHECK(observations > 0),
                 PRIMARY KEY(source_host, destination_host),
                 CHECK(source_host <> destination_host)
             );
             CREATE INDEX IF NOT EXISTS host_link_edges_destination_idx
                 ON host_link_edges(destination_host);
             CREATE TABLE IF NOT EXISTS host_centrality_scores (
                 host TEXT PRIMARY KEY NOT NULL,
                 score REAL NOT NULL CHECK(score >= 0.0 AND score <= 1.0),
                 computed_at INTEGER NOT NULL,
                 algorithm_version TEXT NOT NULL,
                 graph_edge_count INTEGER NOT NULL CHECK(graph_edge_count >= 0),
                 source_count INTEGER NOT NULL CHECK(source_count > 0)
             );
             CREATE INDEX IF NOT EXISTS host_centrality_scores_rank_idx
                 ON host_centrality_scores(score DESC, host ASC);"
        ).context("initialize crawl frontier schema")?;
        let has_robots_status = {
            let mut statement = connection.prepare("PRAGMA table_info(origin_schedule)")?;
            let columns = statement.query_map([], |row| row.get::<_, String>(1))?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            columns.iter().any(|column| column == "robots_status")
        };
        if !has_robots_status {
            connection.execute("ALTER TABLE origin_schedule ADD COLUMN robots_status INTEGER", [])?;
        }
        let has_completed_at = {
            let mut statement = connection.prepare("PRAGMA table_info(frontier)")?;
            let columns = statement.query_map([], |row| row.get::<_, String>(1))?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            columns.iter().any(|column| column == "completed_at")
        };
        if !has_completed_at {
            connection.execute("ALTER TABLE frontier ADD COLUMN completed_at INTEGER", [])?;
        }
        connection.execute_batch(
            "CREATE INDEX IF NOT EXISTS frontier_completed_at_idx
             ON frontier(state, completed_at);"
        )?;
        Ok(Self { connection })
    }

    /// Persist observed cross-host HTML links as a bounded, deduplicated directed graph.
    /// Callers must pass only URLs already accepted by the crawler's URL safety policy.
    pub fn record_host_links(
        &mut self,
        source_host: &str,
        destination_hosts: &[String],
        observed_at: i64,
    ) -> Result<usize> {
        fn valid_host(host: &str) -> bool {
            !host.is_empty()
                && host.len() <= MAX_HOST_BYTES
                && host == host.to_ascii_lowercase()
                && !host.ends_with('.')
                && host.bytes().all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'.' | b'-' | b':' | b'[' | b']'))
        }

        if !valid_host(source_host) {
            bail!("invalid source host for link graph");
        }

        const MAX_LINKS_PER_PAGE: usize = 500;
        const MAX_HOST_LINK_EDGES: i64 = 2_000_000;
        let mut unique = HashSet::new();
        for host in destination_hosts.iter().take(MAX_LINKS_PER_PAGE * 2) {
            if !valid_host(host) || host == source_host {
                continue;
            }
            unique.insert(host.as_str());
            if unique.len() >= MAX_LINKS_PER_PAGE {
                break;
            }
        }
        if unique.is_empty() {
            return Ok(0);
        }

        let tx = self.connection.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let mut edge_count: i64 = tx.query_row(
            "SELECT COUNT(*) FROM host_link_edges", [], |row| row.get(0)
        )?;
        let mut inserted_or_updated = 0usize;
        for destination_host in unique {
            let exists: bool = tx.query_row(
                "SELECT EXISTS(
                    SELECT 1 FROM host_link_edges
                    WHERE source_host = ?1 AND destination_host = ?2
                )",
                params![source_host, destination_host],
                |row| row.get(0),
            )?;
            if !exists && edge_count >= MAX_HOST_LINK_EDGES {
                continue;
            }
            let changed = tx.execute(
                "INSERT INTO host_link_edges(
                    source_host, destination_host, first_seen_at, last_seen_at, observations
                 ) VALUES (?1, ?2, ?3, ?3, 1)
                 ON CONFLICT(source_host, destination_host) DO UPDATE SET
                    last_seen_at = MAX(host_link_edges.last_seen_at, excluded.last_seen_at),
                    observations = MIN(host_link_edges.observations + 1, 2147483647)",
                params![source_host, destination_host, observed_at],
            )?;
            if changed > 0 {
                inserted_or_updated += 1;
                if !exists { edge_count += 1; }
            }
        }
        tx.commit()?;
        Ok(inserted_or_updated)
    }

    /// Read a complete, deterministic graph snapshot for bounded ranking.
    /// Returns None rather than scoring a truncated graph when it exceeds the
    /// centrality algorithm's edge budget.
    pub fn host_link_snapshot(&self) -> Result<Option<Vec<(String, String)>>> {
        const MAX_SNAPSHOT_EDGES: i64 = 100_000;
        let count: i64 = self.connection.query_row(
            "SELECT COUNT(*) FROM host_link_edges", [], |row| row.get(0)
        )?;
        if count > MAX_SNAPSHOT_EDGES {
            return Ok(None);
        }
        let mut statement = self.connection.prepare(
            "SELECT source_host, destination_host
             FROM host_link_edges
             ORDER BY source_host ASC, destination_host ASC"
        )?;
        let edges = statement.query_map([], |row| {
            Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
        })?.collect::<rusqlite::Result<Vec<_>>>()?;
        Ok(Some(edges))
    }

    /// Atomically replace the latest score snapshot. Metadata is repeated per
    /// row so readers can reject stale or mixed algorithm versions.
    pub fn replace_host_centrality_scores(
        &mut self,
        scores: &std::collections::BTreeMap<String, f64>,
        computed_at: i64,
        algorithm_version: &str,
        graph_edge_count: u64,
        source_count: u32,
    ) -> Result<()> {
        if algorithm_version.is_empty() || algorithm_version.len() > 64
            || graph_edge_count > 100_000 || source_count > 128
            || scores.len() > 10_000
        {
            bail!("invalid host centrality snapshot metadata");
        }
        for (host, score) in scores {
            if host.is_empty() || host.len() > MAX_HOST_BYTES
                || host != &host.to_ascii_lowercase()
                || host.ends_with('.')
                || !host.bytes().all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'.' | b'-' | b':' | b'[' | b']'))
                || !score.is_finite() || !(0.0..=1.0).contains(score)
            {
                bail!("invalid host centrality score");
            }
        }

        let tx = self.connection.transaction_with_behavior(TransactionBehavior::Immediate)?;
        tx.execute("DELETE FROM host_centrality_scores", [])?;
        for (host, score) in scores {
            tx.execute(
                "INSERT INTO host_centrality_scores(
                    host, score, computed_at, algorithm_version, graph_edge_count, source_count
                 ) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
                params![host, score, computed_at, algorithm_version, graph_edge_count as i64, i64::from(source_count)],
            )?;
        }
        tx.commit()?;
        Ok(())
    }

    /// Read the latest persisted scores in descending score order.
    pub fn top_host_centrality_scores(&self, limit: usize) -> Result<Vec<HostCentralityScore>> {
        let limit = limit.min(1_000) as i64;
        let mut statement = self.connection.prepare(
            "SELECT host, score, computed_at, algorithm_version, graph_edge_count, source_count
             FROM host_centrality_scores
             ORDER BY score DESC, host ASC LIMIT ?1"
        )?;
        let rows = statement.query_map(params![limit], |row| {
            Ok(HostCentralityScore {
                host: row.get(0)?,
                score: row.get(1)?,
                computed_at: row.get(2)?,
                algorithm_version: row.get(3)?,
                graph_edge_count: row.get::<_, i64>(4)?.max(0) as u64,
                source_count: row.get::<_, i64>(5)?.max(0) as u32,
            })
        })?.collect::<rusqlite::Result<Vec<_>>>()?;
        Ok(rows)
    }

    /// Insert a URL once. Duplicate discoveries never reset completed work or
    /// a currently leased job. Global and per-host caps bound disk growth.
    /// A seed is acknowledged only after it exists in the persistent explicit lane.
    pub fn has_explicit_seed(&self, url: &str, host: &str) -> Result<bool> {
        Ok(self.connection.query_row(
            "SELECT EXISTS(SELECT 1 FROM frontier WHERE url=?1 AND host=?2 AND depth=0)",
            params![url,host], |row| row.get(0),
        )?)
    }

    pub fn enqueue(
        &mut self,
        url: &str,
        host: &str,
        depth: u32,
        now: i64,
        per_host_limit: u32,
    ) -> Result<bool> {
        validate_key(url, host, depth)?;
        if per_host_limit == 0 {
            return Ok(false);
        }

        let tx = self.connection.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let total: i64 = tx.query_row("SELECT COUNT(*) FROM frontier", [], |row| row.get(0))?;
        if total >= MAX_FRONTIER_ITEMS {
            return Ok(false);
        }
        let existing: Option<String> = tx.query_row(
            "SELECT state FROM frontier WHERE url = ?1",
            params![url],
            |row| row.get(0),
        ).optional()?;
        if existing.is_some() {
            // Explicit reviewed seed admission may promote an already discovered
            // URL into the depth-zero lane without resetting its lease or retry.
            let promoted = if depth == 0 {
                tx.execute("UPDATE frontier SET depth=0 WHERE url=?1 AND host=?2 AND depth>0
                            AND state!='leased'", params![url,host])?
            } else {0};
            tx.commit()?;
            return Ok(promoted>0);
        }
        let host_count: i64 = tx.query_row(
            "SELECT COUNT(*) FROM frontier WHERE host = ?1 AND state IN ('queued', 'leased')",
            params![host],
            |row| row.get(0),
        )?;
        if host_count >= i64::from(per_host_limit) {
            tx.commit()?;
            return Ok(false);
        }

        tx.execute(
            "INSERT INTO frontier(url, host, depth, state, next_fetch_at, discovered_at)
             VALUES (?1, ?2, ?3, 'queued', ?4, ?4)",
            params![url, host, i64::from(depth), now],
        )?;
        tx.execute(
            "INSERT INTO origin_schedule(host, next_allowed_at, crawl_delay_ms)
             VALUES (?1, 0, 1000) ON CONFLICT(host) DO NOTHING",
            params![host],
        )?;
        tx.commit()?;
        Ok(true)
    }

    /// Atomically lease due URLs, choosing at most one queue head per host so a
    /// single busy domain cannot crowd other domains out of a bounded claim batch.
    /// Prefer video-shaped URLs globally; rotate ready hosts within the same
    /// discovery tier. General links remain discoverable when higher tiers drain.
    /// Expired leases are recoverable after a crash.
    pub fn claim_due(&mut self, now: i64, lease_seconds: i64, limit: usize) -> Result<Vec<CrawlJob>> {
        self.claim_due_through_depth(now, lease_seconds, limit, None)
    }

    pub fn claim_due_through_depth(&mut self, now: i64, lease_seconds: i64, limit: usize, max_depth: Option<u32>) -> Result<Vec<CrawlJob>> {
        if lease_seconds <= 0 || lease_seconds > MAX_LEASE_SECONDS {
            bail!("lease duration must be between 1 and {MAX_LEASE_SECONDS} seconds");
        }
        if limit == 0 {
            return Ok(Vec::new());
        }
        let limit = limit.min(MAX_CLAIM_BATCH);
        let lease_until = now.saturating_add(lease_seconds);
        let tx = self.connection.transaction_with_behavior(TransactionBehavior::Immediate)?;

        // Rank all ready URLs before rotating hosts. Generic navigation must
        // not outrank a known watch candidate simply because its host is new.
        // URL hints guide discovery only; they never authorize index admission.
        let mut statement = tx.prepare(
            "WITH ready AS (
                 SELECT f.url, f.host, f.depth, f.attempts, f.next_fetch_at, f.discovered_at,
                        COALESCE(o.next_allowed_at, 0) AS host_ready,
                        COALESCE(CASE WHEN b.window_start=?1/3600 THEN b.attempts ELSE 0 END,0) AS recent_attempts,
                        CASE
                          WHEN lower(f.url) LIKE '%?search=%'
                            OR lower(f.url) LIKE '%/news/%'
                            OR lower(f.url) LIKE '%/blogs/%'
                            OR lower(f.url) LIKE '%/articles/%'
                            OR lower(f.url) LIKE '%/forums/%'
                            OR lower(f.url) LIKE '%newsletter%'
                            OR lower(f.url) LIKE '%/signup%'
                            OR lower(f.url) LIKE '%/subscribe%'
                            OR lower(f.url) LIKE '%/store/apps/%'
                            OR lower(f.url) LIKE '%/issues/%'
                            OR lower(f.url) LIKE '%.m3u8%'
                            OR lower(f.url) LIKE '%.mpd%' THEN 3
                          WHEN lower(f.url) LIKE '%/watch/%'
                            OR lower(f.url) LIKE '%/watch?v=%'
                            OR lower(f.url) LIKE '%/watch-online/%'
                            OR lower(f.url) LIKE '%/videos/video/%'
                            OR lower(f.url) LIKE '%/videos/v/%'
                            OR lower(f.url) LIKE '%/reels/%'
                            OR lower(f.url) LIKE '%/video/%'
                            OR lower(f.url) LIKE '%/videos/watch/%'
                            OR lower(f.url) LIKE '%/w/%'
                            OR lower(f.url) LIKE '%/talks/%'
                            OR lower(f.url) LIKE '%/episodes/%'
                            OR lower(f.url) LIKE '%/shorts/%' THEN 0
                          WHEN lower(f.url) LIKE '%sitemap%'
                            OR lower(f.url) LIKE '%/videos%'
                            OR lower(f.url) LIKE '%/talks%'
                            OR lower(f.url) LIKE '%/film-and-videos/%' THEN 1
                          ELSE 2 END AS focus
                 FROM frontier f LEFT JOIN origin_schedule o ON o.host=f.host
                 LEFT JOIN publisher_crawl_budget b ON b.publisher=
                    CASE WHEN substr(f.host,1,4)='www.' THEN substr(f.host,5) ELSE f.host END
                 WHERE ((f.state='queued' AND f.next_fetch_at<=?1)
                     OR (f.state='leased' AND f.lease_until<=?1))
                   AND COALESCE(o.next_allowed_at,0)<=?1
                   AND (?3 IS NULL OR f.depth<=?3)
                   AND NOT EXISTS (
                     SELECT 1 FROM frontier active WHERE
                       (active.host=f.host OR active.host='www.'||f.host OR f.host='www.'||active.host)
                       AND active.state='leased' AND active.lease_until>?1 AND active.url<>f.url
                   )
             ), heads AS (
                 SELECT *, ROW_NUMBER() OVER (PARTITION BY CASE WHEN substr(host,1,4)='www.' THEN substr(host,5) ELSE host END
                     ORDER BY focus, attempts, depth, next_fetch_at, discovered_at, url) AS position
                 FROM ready
             )
             SELECT url, host, depth, attempts FROM heads WHERE position=1
             ORDER BY CASE WHEN ?3=0 AND focus<=1 THEN 0 ELSE focus END,
                      CASE WHEN ?3=0 THEN recent_attempts ELSE 0 END,
                      focus, host_ready, attempts, depth, next_fetch_at, discovered_at, url
             LIMIT ?2"
        )?;
        let selected = statement.query_map(params![now, limit as i64, max_depth.map(i64::from)], |row| {
            Ok((
                row.get::<_, String>(0)?,
                row.get::<_, String>(1)?,
                row.get::<_, u32>(2)?,
                row.get::<_, u32>(3)?,
            ))
        })?.collect::<rusqlite::Result<Vec<_>>>()?;
        drop(statement);

        let mut jobs = Vec::with_capacity(selected.len());
        let mut claimed_hosts = HashSet::new();
        for (url, host, depth, attempts) in selected {
            if !claimed_hosts.insert(host.clone()) { continue; }
            let changed = tx.execute(
                "UPDATE frontier
                 SET state = 'leased', lease_until = ?2, attempts = attempts + 1
                 WHERE url = ?1 AND (
                     (state = 'queued' AND next_fetch_at <= ?3)
                     OR (state = 'leased' AND lease_until <= ?3)
                 )",
                params![url, lease_until, now],
            )?;
            if changed == 1 {
                // Count every leased attempt, including failures, to prevent
                // a busy or failing publisher consuming all reviewed seed work.
                if max_depth == Some(0) {
                    let publisher = host.strip_prefix("www.").unwrap_or(&host);
                    tx.execute("INSERT INTO publisher_crawl_budget(publisher,window_start,attempts)
                        VALUES (?1,?2,1) ON CONFLICT(publisher) DO UPDATE SET
                        attempts=CASE WHEN publisher_crawl_budget.window_start=excluded.window_start
                            THEN publisher_crawl_budget.attempts+1 ELSE 1 END,
                        window_start=excluded.window_start",params![publisher,now/3600])?;
                }
                jobs.push(CrawlJob {
                    url,
                    host,
                    depth,
                    attempts: attempts.saturating_add(1),
                    lease_until,
                });
            }
        }
        tx.commit()?;
        Ok(jobs)
    }

    /// Lease one specific due URL without accidentally taking unrelated
    /// jobs from the frontier (used by the single-seed CLI command).
    pub fn claim_url(&mut self, url: &str, now: i64, lease_seconds: i64) -> Result<Option<CrawlJob>> {
        if lease_seconds <= 0 || lease_seconds > MAX_LEASE_SECONDS {
            bail!("lease duration must be between 1 and {MAX_LEASE_SECONDS} seconds");
        }
        let lease_until = now.saturating_add(lease_seconds);
        let tx = self.connection.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let selected: Option<(String, u32, u32)> = tx.query_row(
            "SELECT f.host, f.depth, f.attempts
             FROM frontier f
             LEFT JOIN origin_schedule o ON o.host = f.host
             WHERE f.url = ?1
               AND ((f.state = 'queued' AND f.next_fetch_at <= ?2)
                 OR (f.state = 'leased' AND f.lease_until <= ?2))
               AND COALESCE(o.next_allowed_at, 0) <= ?2
               AND NOT EXISTS (
                   SELECT 1 FROM frontier active
                   WHERE (active.host=f.host OR active.host='www.'||f.host OR f.host='www.'||active.host) AND active.state = 'leased'
                     AND active.lease_until > ?2 AND active.url <> f.url
               )",
            params![url, now],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        ).optional()?;
        let Some((host, depth, attempts)) = selected else {
            tx.commit()?;
            return Ok(None);
        };
        let changed = tx.execute(
            "UPDATE frontier SET state = 'leased', lease_until = ?2, attempts = attempts + 1
             WHERE url = ?1 AND (
                 (state = 'queued' AND next_fetch_at <= ?3)
                 OR (state = 'leased' AND lease_until <= ?3)
             )",
            params![url, lease_until, now],
        )?;
        tx.commit()?;
        if changed != 1 { return Ok(None); }
        Ok(Some(CrawlJob {
            url: url.to_owned(),
            host,
            depth,
            attempts: attempts.saturating_add(1),
            lease_until,
        }))
    }

    /// Persist a bounded robots.txt response so restarts do not silently
    /// forget a site's crawl policy. Parsing and fail-closed decisions belong
    /// to the crawler worker.
    pub fn cache_robots(&mut self, origin: &str, status_code: u16, body: &str, fetched_at: i64) -> Result<()> {
        if origin.is_empty() || origin.len() > 512
            || origin.bytes().any(|byte| byte.is_ascii_control() || byte.is_ascii_whitespace())
            || !(100..=599).contains(&status_code)
            || body.len() > 512 * 1024
            || body.bytes().any(|byte| byte == 0)
        {
            bail!("invalid or oversized robots.txt cache entry");
        }
        self.connection.execute(
            "INSERT INTO robots_cache(origin, robots_body, robots_status, robots_fetched_at)
             VALUES (?1, ?2, ?3, ?4)
             ON CONFLICT(origin) DO UPDATE SET
                 robots_body = excluded.robots_body,
                 robots_status = excluded.robots_status,
                 robots_fetched_at = excluded.robots_fetched_at",
            params![origin, body, i64::from(status_code), fetched_at],
        )?;
        Ok(())
    }

    /// Return a cached robots.txt body for one exact scheme/host/port origin.
    pub fn cached_robots(&self, origin: &str, now: i64, max_age_seconds: i64) -> Result<Option<CachedRobots>> {
        if max_age_seconds < 0 {
            bail!("robots cache age must not be negative");
        }
        let cached: Option<(String, u16, i64)> = self.connection.query_row(
            "SELECT robots_body, robots_status, robots_fetched_at
             FROM robots_cache WHERE origin = ?1",
            params![origin],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        ).optional()?;
        Ok(cached.and_then(|(body, status_code, fetched_at)| {
            let age = now.saturating_sub(fetched_at);
            (age >= 0 && age <= max_age_seconds).then_some(CachedRobots { status_code, body })
        }))
    }

    /// Validators from the last successful representation of a page.
    pub fn page_validators(&self, url: &str) -> Result<Option<PageValidators>> {
        self.connection.query_row(
            "SELECT etag, last_modified FROM page_validators WHERE url = ?1",
            params![url],
            |row| Ok(PageValidators { etag: row.get(0)?, last_modified: row.get(1)? }),
        ).optional().map_err(Into::into)
    }

    /// Replace validators from a fresh successful response. Missing headers
    /// clear old values because the origin may have stopped issuing them.
    pub fn set_page_validators(
        &mut self,
        url: &str,
        etag: Option<&str>,
        last_modified: Option<&str>,
        updated_at: i64,
    ) -> Result<()> {
        if url.is_empty() || url.len() > 2_048
            || etag.is_some_and(|value| value.len() > 4_096)
            || last_modified.is_some_and(|value| value.len() > 256)
        {
            bail!("invalid page validator values");
        }
        self.connection.execute(
            "INSERT INTO page_validators(url, etag, last_modified, updated_at)
             VALUES (?1, ?2, ?3, ?4)
             ON CONFLICT(url) DO UPDATE SET
                 etag = excluded.etag,
                 last_modified = excluded.last_modified,
                 updated_at = excluded.updated_at",
            params![url, etag.filter(|v| !v.is_empty()), last_modified.filter(|v| !v.is_empty()), updated_at],
        )?;
        Ok(())
    }

    /// A 304 may omit validators; retain the values used for the conditional request.
    pub fn refresh_page_validators(
        &mut self,
        url: &str,
        etag: Option<&str>,
        last_modified: Option<&str>,
        updated_at: i64,
    ) -> Result<()> {
        if url.is_empty() || url.len() > 2_048
            || etag.is_some_and(|value| value.len() > 4_096)
            || last_modified.is_some_and(|value| value.len() > 256)
        {
            bail!("invalid page validator values");
        }
        self.connection.execute(
            "INSERT INTO page_validators(url, etag, last_modified, updated_at)
             VALUES (?1, ?2, ?3, ?4)
             ON CONFLICT(url) DO UPDATE SET
                 etag = COALESCE(excluded.etag, page_validators.etag),
                 last_modified = COALESCE(excluded.last_modified, page_validators.last_modified),
                 updated_at = excluded.updated_at",
            params![url, etag.filter(|v| !v.is_empty()), last_modified.filter(|v| !v.is_empty()), updated_at],
        )?;
        Ok(())
    }

    /// Atomically reserve the next request slot for a host. Concurrent workers
    /// receive distinct slots, including requests reached through redirects.
    pub fn reserve_origin_slot(&mut self, host: &str, now: i64, crawl_delay_ms: u64) -> Result<i64> {
        if host.is_empty() || host.len() > MAX_HOST_BYTES
            || host.bytes().any(|byte| byte.is_ascii_control() || byte.is_ascii_whitespace())
            || crawl_delay_ms > 86_400_000
        {
            bail!("invalid origin reservation");
        }
        let delay_seconds = crawl_delay_ms.saturating_add(999) / 1_000;
        let tx = self.connection.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let scheduled: Option<i64> = tx.query_row(
            "SELECT next_allowed_at FROM origin_schedule WHERE host = ?1",
            params![host],
            |row| row.get(0),
        ).optional()?;
        let slot_at = now.max(scheduled.unwrap_or(now));
        let next_allowed_at = slot_at.saturating_add(delay_seconds.min(i64::MAX as u64) as i64);
        tx.execute(
            "INSERT INTO origin_schedule(host, next_allowed_at, crawl_delay_ms)
             VALUES (?1, ?2, ?3)
             ON CONFLICT(host) DO UPDATE SET
                 next_allowed_at = excluded.next_allowed_at,
                 crawl_delay_ms = excluded.crawl_delay_ms",
            params![host, next_allowed_at, crawl_delay_ms as i64],
        )?;
        tx.commit()?;
        Ok(slot_at)
    }

    pub fn origin_schedule(&self, host: &str) -> Result<Option<OriginSchedule>> {
        self.connection.query_row(
            "SELECT host, next_allowed_at, crawl_delay_ms
             FROM origin_schedule WHERE host = ?1",
            params![host],
            |row| Ok(OriginSchedule {
                host: row.get(0)?,
                next_allowed_at: row.get(1)?,
                crawl_delay_ms: row.get(2)?,
            }),
        ).optional().map_err(Into::into)
    }

    pub fn set_origin_schedule(
        &mut self,
        host: &str,
        next_allowed_at: i64,
        crawl_delay_ms: u64,
    ) -> Result<()> {
        if host.is_empty() || host.len() > MAX_HOST_BYTES || crawl_delay_ms > 86_400_000 {
            bail!("invalid origin schedule");
        }
        self.connection.execute(
            "INSERT INTO origin_schedule(host, next_allowed_at, crawl_delay_ms)
             VALUES (?1, ?2, ?3)
             ON CONFLICT(host) DO UPDATE SET
                 next_allowed_at = MAX(origin_schedule.next_allowed_at, excluded.next_allowed_at),
                 crawl_delay_ms = excluded.crawl_delay_ms",
            params![host, next_allowed_at, crawl_delay_ms as i64],
        )?;
        Ok(())
    }

    /// Extend a live lease only if the caller still owns the exact lease
    /// deadline it received. This is a fencing check against stale workers.
    pub fn renew_lease(
        &mut self,
        url: &str,
        expected_lease_until: i64,
        now: i64,
        lease_seconds: i64,
    ) -> Result<Option<i64>> {
        if lease_seconds <= 0 || lease_seconds > MAX_LEASE_SECONDS {
            bail!("lease duration must be between 1 and {MAX_LEASE_SECONDS} seconds");
        }
        let next_lease_until = now.saturating_add(lease_seconds);
        let changed = self.connection.execute(
            "UPDATE frontier SET lease_until = ?3
             WHERE url = ?1 AND state = 'leased'
               AND lease_until = ?2 AND lease_until > ?4",
            params![url, expected_lease_until, next_lease_until, now],
        )?;
        Ok((changed == 1).then_some(next_lease_until))
    }

    /// State transitions are fenced by the exact lease deadline and current
    /// time. An expired worker cannot complete, retry, or fail a reclaimed job.
    pub fn mark_done(&mut self, url: &str, expected_lease_until: i64, now: i64) -> Result<bool> {
        let changed = self.connection.execute(
            "UPDATE frontier SET state = 'done', lease_until = NULL, completed_at = ?3, last_error = NULL
             WHERE url = ?1 AND state = 'leased'
               AND lease_until = ?2 AND lease_until > ?3",
            params![url, expected_lease_until, now],
        )?;
        Ok(changed == 1)
    }

    /// Requeue completed pages whose last successful fetch is older than
    /// max_age_seconds. Work is bounded so a CLI run cannot flood the queue.
    pub fn requeue_stale_done(
        &mut self,
        now: i64,
        max_age_seconds: i64,
        limit: usize,
    ) -> Result<usize> {
        if max_age_seconds <= 0 {
            bail!("recrawl age must be positive");
        }
        if limit == 0 {
            return Ok(0);
        }
        let cutoff = now.saturating_sub(max_age_seconds);
        let limit = limit.min(1_000) as i64;
        let tx = self.connection.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let mut statement = tx.prepare(
            "SELECT url FROM frontier
             WHERE state = 'done' AND completed_at IS NOT NULL AND completed_at <= ?1
             ORDER BY completed_at ASC LIMIT ?2"
        )?;
        let urls = statement.query_map(params![cutoff, limit], |row| row.get::<_, String>(0))?
            .collect::<rusqlite::Result<Vec<_>>>()?;
        drop(statement);
        let mut requeued = 0usize;
        for url in urls {
            requeued += tx.execute(
                "UPDATE frontier
                 SET state = 'queued', next_fetch_at = ?2, lease_until = NULL, last_error = NULL
                 WHERE url = ?1 AND state = 'done'",
                params![url, now],
            )?;
        }
        tx.commit()?;
        Ok(requeued)
    }

    pub fn retry_at(
        &mut self,
        url: &str,
        expected_lease_until: i64,
        now: i64,
        next_fetch_at: i64,
        error: &str,
    ) -> Result<bool> {
        let bounded_error = error.chars().take(512).collect::<String>();
        let changed = self.connection.execute(
            "UPDATE frontier
             SET state = 'queued', next_fetch_at = ?4, lease_until = NULL, last_error = ?5
             WHERE url = ?1 AND state = 'leased'
               AND lease_until = ?2 AND lease_until > ?3",
            params![url, expected_lease_until, now, next_fetch_at, bounded_error],
        )?;
        Ok(changed == 1)
    }

    /// Delay the failing origin and its www alias atomically with a fenced
    /// retry. Healthy hosts remain claimable. Never shorten Retry-After.
    pub fn retry_with_origin_cooldown(
        &mut self, url: &str, expected_lease_until: i64, now: i64,
        next_fetch_at: i64, error: &str,
    ) -> Result<Option<i64>> {
        let tx = self.connection.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let job: Option<(String,u32)> = tx.query_row(
            "SELECT host,attempts FROM frontier WHERE url=?1 AND state='leased'
             AND lease_until=?2 AND lease_until>?3",
            params![url,expected_lease_until,now], |row| Ok((row.get(0)?,row.get(1)?)),
        ).optional()?;
        let Some((host,attempts)) = job else { return Ok(None) };
        let delay = (120i64 * (1i64 << attempts.saturating_sub(1).min(4))).min(1800);
        let until = next_fetch_at.max(now.saturating_add(delay));
        let bounded_error = error.chars().take(512).collect::<String>();
        tx.execute("UPDATE frontier SET state='queued',next_fetch_at=?2,lease_until=NULL,last_error=?3
                    WHERE url=?1", params![url,until,bounded_error])?;
        let base = host.strip_prefix("www.").unwrap_or(&host);
        let alias = format!("www.{base}");
        for key in [base, alias.as_str()] {
            tx.execute("INSERT INTO origin_schedule(host,next_allowed_at,crawl_delay_ms)
                        VALUES (?1,?2,1000) ON CONFLICT(host) DO UPDATE SET
                        next_allowed_at=MAX(origin_schedule.next_allowed_at,excluded.next_allowed_at)",
                       params![key,until])?;
        }
        tx.commit()?;
        Ok(Some(until))
    }

    pub fn mark_failed(
        &mut self,
        url: &str,
        expected_lease_until: i64,
        now: i64,
        error: &str,
    ) -> Result<bool> {
        let bounded_error = error.chars().take(512).collect::<String>();
        let changed = self.connection.execute(
            "UPDATE frontier
             SET state = 'failed', lease_until = NULL, last_error = ?4
             WHERE url = ?1 AND state = 'leased'
               AND lease_until = ?2 AND lease_until > ?3",
            params![url, expected_lease_until, now, bounded_error],
        )?;
        Ok(changed == 1)
    }

    pub fn counts(&self) -> Result<(u64, u64, u64, u64)> {
        let mut statement = self.connection.prepare(
            "SELECT
                SUM(CASE WHEN state = 'queued' THEN 1 ELSE 0 END),
                SUM(CASE WHEN state = 'leased' THEN 1 ELSE 0 END),
                SUM(CASE WHEN state = 'done' THEN 1 ELSE 0 END),
                SUM(CASE WHEN state = 'failed' THEN 1 ELSE 0 END)
             FROM frontier"
        )?;
        let counts = statement.query_row([], |row| {
            Ok((
                row.get::<_, Option<u64>>(0)?.unwrap_or(0),
                row.get::<_, Option<u64>>(1)?.unwrap_or(0),
                row.get::<_, Option<u64>>(2)?.unwrap_or(0),
                row.get::<_, Option<u64>>(3)?.unwrap_or(0),
            ))
        })?;
        Ok(counts)
    }
}

fn validate_key(url: &str, host: &str, depth: u32) -> Result<()> {
    if url.is_empty() || url.len() > MAX_URL_BYTES || url.bytes().any(|b| b.is_ascii_control()) {
        return Err(anyhow!("invalid or oversized frontier URL"));
    }
    if host.is_empty() || host.len() > MAX_HOST_BYTES
        || host.bytes().any(|b| b.is_ascii_control() || b.is_ascii_whitespace())
    {
        return Err(anyhow!("invalid frontier host"));
    }
    let parsed = crate::url_safety::validate_crawl_url(url)
        .context("frontier URL failed crawler safety validation")?;
    let parsed_host = parsed.host_str().ok_or_else(|| anyhow!("frontier URL has no host"))?;
    if parsed.as_str() != url || parsed_host != host {
        return Err(anyhow!("frontier URL and host must be canonical and consistent"));
    }
    if depth > MAX_DEPTH {
        return Err(anyhow!("crawl depth exceeds {MAX_DEPTH}"));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::tempdir;

    #[test]
    fn origin_cooldown_is_fenced_persistent_and_does_not_block_other_hosts() {
        let dir=tempdir().unwrap();
        let path=dir.path().join("frontier.sqlite");
        let mut f=Frontier::open(&path).unwrap();
        let a="https://example.org/watch/a";
        let b="https://www.example.org/watch/b";
        let other="https://other.org/watch/a";
        for (url,host) in [(a,"example.org"),(b,"www.example.org"),(other,"other.org")] {
            f.enqueue(url,host,0,10,10).unwrap();
        }
        let job=f.claim_url(a,10,300).unwrap().unwrap();
        assert!(f.claim_url(b,10,300).unwrap().is_none());
        assert_eq!(f.retry_with_origin_cooldown(a,job.lease_until-1,11,20,"stale").unwrap(),None);
        assert_eq!(f.retry_with_origin_cooldown(a,job.lease_until,11,20,"timeout").unwrap(),Some(131));
        drop(f);
        let mut f=Frontier::open(&path).unwrap();
        let due=f.claim_due(20,300,4).unwrap();
        assert_eq!(due.len(),1);
        assert_eq!(due[0].url,other);
        assert!(f.claim_url(b,130,300).unwrap().is_none());
        let job=f.claim_url(a,131,300).unwrap().unwrap();
        assert_eq!(f.retry_with_origin_cooldown(a,job.lease_until,132,1000,"retry-after").unwrap(),Some(1000));
        assert!(f.claim_url(b,999,300).unwrap().is_none());
    }

    #[test]
    fn claim_batch_limits_www_aliases_to_one_worker() {
        let dir=tempdir().unwrap();
        let mut f=Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        f.enqueue("https://example.org/watch/a","example.org",0,10,10).unwrap();
        f.enqueue("https://www.example.org/watch/b","www.example.org",0,10,10).unwrap();
        f.enqueue("https://other.org/watch/a","other.org",0,10,10).unwrap();
        assert_eq!(f.claim_due(10,300,4).unwrap().len(),2);
    }

    #[test]
    fn page_validators_survive_restart_and_fresh_responses_replace_missing_values() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("frontier.sqlite");
        {
            let mut frontier = Frontier::open(&path).unwrap();
            frontier.set_page_validators("https://example.org/a", Some("\"v1\""), Some("Wed, 21 Oct 2015 07:28:00 GMT"), 10).unwrap();
        }
        let mut frontier = Frontier::open(&path).unwrap();
        let saved = frontier.page_validators("https://example.org/a").unwrap().unwrap();
        assert_eq!(saved.etag.as_deref(), Some("\"v1\""));
        assert_eq!(saved.last_modified.as_deref(), Some("Wed, 21 Oct 2015 07:28:00 GMT"));

        // A fresh 200 without Last-Modified must clear the old validator.
        frontier.set_page_validators("https://example.org/a", Some("\"v2\""), None, 20).unwrap();
        let saved = frontier.page_validators("https://example.org/a").unwrap().unwrap();
        assert_eq!(saved.etag.as_deref(), Some("\"v2\""));
        assert_eq!(saved.last_modified, None);

        // A 304 that omits ETag must retain the validator sent on the request.
        frontier.refresh_page_validators("https://example.org/a", None, Some("Fri, 23 Oct 2015 07:28:00 GMT"), 30).unwrap();
        let saved = frontier.page_validators("https://example.org/a").unwrap().unwrap();
        assert_eq!(saved.etag.as_deref(), Some("\"v2\""));
        assert_eq!(saved.last_modified.as_deref(), Some("Fri, 23 Oct 2015 07:28:00 GMT"));

        // A later fresh 200 with neither header clears both validators.
        frontier.set_page_validators("https://example.org/a", None, None, 40).unwrap();
        let saved = frontier.page_validators("https://example.org/a").unwrap().unwrap();
        assert_eq!(saved.etag, None);
        assert_eq!(saved.last_modified, None);
    }

    #[test]
    fn stale_completed_pages_are_requeued_with_a_limit() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        for suffix in ["a", "b", "c"] {
            let url = format!("https://example.org/{suffix}");
            frontier.enqueue(&url, "example.org", 0, 10, 10).unwrap();
            let job = frontier.claim_url(&url, 10, 30).unwrap().unwrap();
            assert!(frontier.mark_done(&url, job.lease_until, 11).unwrap());
        }
        assert_eq!(frontier.requeue_stale_done(100, 50, 2).unwrap(), 2);
        assert_eq!(frontier.counts().unwrap(), (2, 0, 1, 0));
        assert_eq!(frontier.requeue_stale_done(100, 50, 10).unwrap(), 1);
        assert_eq!(frontier.counts().unwrap(), (3, 0, 0, 0));
    }

    #[test]
    fn pages_without_completion_timestamp_are_not_recrawled() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        frontier.enqueue("https://example.org/a", "example.org", 0, 10, 10).unwrap();
        assert_eq!(frontier.requeue_stale_done(100, 50, 10).unwrap(), 0);
    }

    #[test]
    fn enqueue_is_deduplicated_and_respects_host_cap() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        assert!(frontier.enqueue("https://example.org/a", "example.org", 0, 10, 2).unwrap());
        assert!(!frontier.enqueue("https://example.org/a", "example.org", 0, 11, 2).unwrap());
        assert!(frontier.enqueue("https://example.org/b", "example.org", 1, 12, 2).unwrap());
        assert!(!frontier.enqueue("https://example.org/c", "example.org", 1, 13, 2).unwrap());
        assert_eq!(frontier.counts().unwrap(), (2, 0, 0, 0));
    }

    #[test]
    fn reviewed_seed_promotes_discovered_url_without_resetting_state() {
        let dir=tempdir().unwrap();
        let mut f=Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        let url="https://example.org/watch/one";
        f.enqueue(url,"example.org",2,10,10).unwrap();
        assert!(f.claim_due_through_depth(10,30,1,Some(0)).unwrap().is_empty());
        assert!(f.enqueue(url,"example.org",0,20,10).unwrap());
        let jobs=f.claim_due_through_depth(20,30,1,Some(0)).unwrap();
        assert_eq!(jobs.len(),1);
        assert_eq!(jobs[0].depth,0);
        assert!(!f.enqueue(url,"example.org",0,21,10).unwrap());
    }

    #[test]
        fn leases_are_atomic_and_expired_leases_are_recovered() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        frontier.enqueue("https://example.org/a", "example.org", 0, 10, 10).unwrap();

        let first = frontier.claim_due(10, 30, 10).unwrap();
        assert_eq!(first.len(), 1);
        assert_eq!(frontier.claim_due(20, 30, 10).unwrap().len(), 0);

        let recovered = frontier.claim_due(40, 30, 10).unwrap();
        assert_eq!(recovered.len(), 1);
        assert_eq!(recovered[0].attempts, 2);
        assert!(frontier.mark_done(&recovered[0].url, recovered[0].lease_until, 41).unwrap());
        assert_eq!(frontier.counts().unwrap(), (0, 0, 1, 0));
    }

    #[test]
    fn batch_claims_never_lease_two_live_jobs_for_one_origin() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        frontier.enqueue("https://one.example/a", "one.example", 0, 1, 10).unwrap();
        frontier.enqueue("https://one.example/b", "one.example", 0, 1, 10).unwrap();
        frontier.enqueue("https://two.example/a", "two.example", 0, 1, 10).unwrap();
        let jobs = frontier.claim_due(1, 30, 10).unwrap();
        assert_eq!(jobs.len(), 2);
        assert_ne!(jobs[0].host, jobs[1].host);
        assert!(frontier.claim_due(2, 30, 10).unwrap().is_empty());
    }

    #[test]
    fn video_discovery_hints_prioritize_existing_watch_pages() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("frontier.sqlite");
        {
            let mut frontier = Frontier::open(&path).unwrap();
            for (path, depth) in [("news/latest", 1), ("about", 1), ("sitemap.xml", 2), ("video/episode", 3)] {
                frontier.enqueue(&format!("https://example.org/{path}"), "example.org", depth, 1, 10).unwrap();
            }
        }
        let mut frontier = Frontier::open(&path).unwrap();
        for (i, expected) in ["video/episode", "sitemap.xml", "about", "news/latest"].iter().enumerate() {
            let now = 10 + i as i64 * 10;
            let jobs = frontier.claim_due(now, 30, 1).unwrap();
            assert_eq!(jobs[0].url, format!("https://example.org/{expected}"));
            assert!(frontier.mark_done(&jobs[0].url, jobs[0].lease_until, now + 1).unwrap());
        }
    }

    #[test]
    fn single_claim_prefers_least_recently_scheduled_ready_host() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        frontier.enqueue("https://one.example/video/a", "one.example", 0, 1, 10).unwrap();
        frontier.enqueue("https://two.example/talks/b", "two.example", 3, 2, 10).unwrap();
        frontier.set_origin_schedule("one.example", 9, 1000).unwrap();
        let jobs = frontier.claim_due(10, 30, 1).unwrap();
        assert_eq!(jobs[0].host, "two.example");
    }

    #[test]
    fn reviewed_seed_budget_rotates_publishers_across_claims_and_aliases() {
        let dir=tempdir().unwrap();
        let path=dir.path().join("frontier.sqlite");
        let mut f=Frontier::open(&path).unwrap();
        f.enqueue("https://a.example/watch/1","a.example",0,1,10).unwrap();
        f.enqueue("https://www.a.example/watch/2","www.a.example",0,1,10).unwrap();
        f.enqueue("https://b.example/watch-online/1","b.example",0,2,10).unwrap();
        let first=f.claim_due_through_depth(10,30,1,Some(0)).unwrap().remove(0);
        assert_eq!(first.host,"a.example");
        f.mark_done(&first.url,first.lease_until,11).unwrap();
        drop(f);
        let mut f=Frontier::open(&path).unwrap();
        let second=f.claim_due_through_depth(12,30,1,Some(0)).unwrap().remove(0);
        assert_eq!(second.host,"b.example");
    }

    #[test]
    fn seed_only_never_claims_discovered_navigation() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        frontier.enqueue("https://one.example/video/a", "one.example", 2, 1, 10).unwrap();
        frontier.enqueue("https://two.example/talks/b", "two.example", 0, 1, 10).unwrap();
        let jobs = frontier.claim_due_through_depth(10, 30, 2, Some(0)).unwrap();
        assert_eq!(jobs.len(), 1);
        assert_eq!(jobs[0].url, "https://two.example/talks/b");
    }

    #[test]
    fn known_video_beats_unvisited_generic_host() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        frontier.enqueue("https://one.example/video/a", "one.example", 3, 1, 10).unwrap();
        frontier.enqueue("https://two.example/about", "two.example", 0, 2, 10).unwrap();
        frontier.set_origin_schedule("one.example", 9, 1000).unwrap();
        let jobs = frontier.claim_due(10, 30, 1).unwrap();
        assert_eq!(jobs[0].url, "https://one.example/video/a");
    }

    #[test]
    fn claim_url_does_not_lease_an_unrelated_frontier_item() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        frontier.enqueue("https://example.org/first", "example.org", 0, 1, 10).unwrap();
        frontier.enqueue("https://example.org/second", "example.org", 0, 1, 10).unwrap();
        let claimed = frontier.claim_url("https://example.org/second", 1, 30).unwrap().unwrap();
        assert_eq!(claimed.url, "https://example.org/second");
        assert_eq!(frontier.counts().unwrap(), (1, 1, 0, 0));
    }

    #[test]
    fn origin_schedule_delays_due_jobs_and_survives_reopen() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("frontier.sqlite");
        {
            let mut frontier = Frontier::open(&path).unwrap();
            frontier.enqueue("https://example.org/a", "example.org", 0, 1, 10).unwrap();
            frontier.set_origin_schedule("example.org", 100, 5_000).unwrap();
            assert!(frontier.claim_due(99, 30, 10).unwrap().is_empty());
        }
        let mut reopened = Frontier::open(&path).unwrap();
        assert!(reopened.claim_due(99, 30, 10).unwrap().is_empty());
        assert_eq!(reopened.claim_due(100, 30, 10).unwrap().len(), 1);
    }

    #[test]
    fn origin_reservations_serialize_concurrent_request_slots() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("frontier.sqlite");
        let mut first = Frontier::open(&path).unwrap();
        let mut second = Frontier::open(&path).unwrap();

        assert_eq!(first.reserve_origin_slot("example.org", 100, 1_000).unwrap(), 100);
        assert_eq!(second.reserve_origin_slot("example.org", 100, 1_000).unwrap(), 101);
        assert_eq!(first.reserve_origin_slot("other.example", 100, 1_000).unwrap(), 100);
        assert_eq!(first.origin_schedule("example.org").unwrap().unwrap().next_allowed_at, 102);
    }

    #[test]
    fn robots_cache_is_bounded_persistent_and_expires() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("frontier.sqlite");
        {
            let mut frontier = Frontier::open(&path).unwrap();
            frontier.cache_robots("example.org", 200, "User-agent: *\\nDisallow: /private", 100).unwrap();
            assert_eq!(frontier.cached_robots("example.org", 150, 100).unwrap(), Some(CachedRobots { status_code: 200, body: "User-agent: *\\nDisallow: /private".into() }));
            assert!(frontier.cached_robots("example.org", 250, 100).unwrap().is_none());
            assert!(frontier.cache_robots("example.org", 200, &"x".repeat(512 * 1024 + 1), 100).is_err());
        }
        let reopened = Frontier::open(&path).unwrap();
        assert_eq!(reopened.cached_robots("example.org", 150, 100).unwrap(), Some(CachedRobots { status_code: 200, body: "User-agent: *\\nDisallow: /private".into() }));
    }

    #[test]
    fn robots_cache_isolated_by_exact_origin() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        frontier.cache_robots("http://example.org", 200, "Disallow: /http", 100).unwrap();
        frontier.cache_robots("https://example.org", 200, "Disallow: /https", 100).unwrap();
        frontier.cache_robots("https://example.org:8443", 200, "Disallow: /custom", 100).unwrap();

        assert_eq!(frontier.cached_robots("http://example.org", 110, 100).unwrap().unwrap().body, "Disallow: /http");
        assert_eq!(frontier.cached_robots("https://example.org", 110, 100).unwrap().unwrap().body, "Disallow: /https");
        assert_eq!(frontier.cached_robots("https://example.org:8443", 110, 100).unwrap().unwrap().body, "Disallow: /custom");
        assert!(frontier.cached_robots("https://example.org:9443", 110, 100).unwrap().is_none());
    }

    #[test]
    fn enqueue_rejects_unsafe_or_mismatched_url_keys() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        assert!(frontier.enqueue("http://127.0.0.1/private", "127.0.0.1", 0, 1, 10).is_err());
        assert!(frontier.enqueue("https://example.org/a", "other.example", 0, 1, 10).is_err());
        assert!(frontier.enqueue("https://example.org/a#fragment", "example.org", 0, 1, 10).is_err());
    }

    #[test]
    fn invalid_depth_and_lease_are_rejected() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        assert!(frontier.enqueue("https://example.org/a", "example.org", MAX_DEPTH + 1, 0, 10).is_err());
        assert!(frontier.claim_due(0, MAX_LEASE_SECONDS + 1, 10).is_err());
    }

    #[test]
    fn lease_renewal_requires_the_exact_live_lease_deadline() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        frontier.enqueue("https://example.org/a", "example.org", 0, 1, 10).unwrap();
        let job = frontier.claim_url("https://example.org/a", 1, 30).unwrap().unwrap();
        let renewed = frontier.renew_lease(&job.url, job.lease_until, 10, 60).unwrap().unwrap();
        assert_eq!(renewed, 70);
        assert!(frontier.renew_lease(&job.url, job.lease_until, 11, 60).unwrap().is_none());
        assert!(frontier.renew_lease(&job.url, renewed, 71, 60).unwrap().is_none());
    }
 
    #[test]
    fn expired_worker_cannot_transition_a_reclaimed_lease() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        frontier.enqueue("https://example.org/fenced", "example.org", 0, 1, 10).unwrap();

        let old = frontier.claim_url("https://example.org/fenced", 1, 10).unwrap().unwrap();
        let new = frontier.claim_url("https://example.org/fenced", 11, 30).unwrap().unwrap();

        assert!(!frontier.mark_done(&old.url, old.lease_until, 12).unwrap());
        assert!(!frontier.retry_at(&old.url, old.lease_until, 12, 100, "stale retry").unwrap());
        assert!(!frontier.mark_failed(&old.url, old.lease_until, 12, "stale failure").unwrap());
        assert!(frontier.mark_done(&new.url, new.lease_until, 13).unwrap());
        assert_eq!(frontier.counts().unwrap(), (0, 0, 1, 0));
    }

    #[test]
    fn host_link_graph_is_persistent_deduplicated_and_excludes_self_links() {
        let dir = tempdir().unwrap();
        let path = dir.path().join("frontier.sqlite");
        {
            let mut frontier = Frontier::open(&path).unwrap();
            let links = vec![
                "target.example".to_owned(),
                "target.example".to_owned(),
                "source.example".to_owned(),
                "other.example".to_owned(),
            ];
            assert_eq!(frontier.record_host_links("source.example", &links, 10).unwrap(), 2);
            assert_eq!(frontier.record_host_links("source.example", &links, 20).unwrap(), 2);
        }
        let reopened = Frontier::open(&path).unwrap();
        let (edge_count, observations, first_seen, last_seen): (i64, i64, i64, i64) =
            reopened.connection.query_row(
                "SELECT COUNT(*), SUM(observations), MIN(first_seen_at), MAX(last_seen_at)
                 FROM host_link_edges",
                [],
                |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
            ).unwrap();
        assert_eq!(edge_count, 2);
        assert_eq!(observations, 4);
        assert_eq!(first_seen, 10);
        assert_eq!(last_seen, 20);
    }

    #[test]
    fn persisted_host_scores_are_replaced_atomically_and_ranked() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        let mut scores = std::collections::BTreeMap::new();
        scores.insert("a.example".to_owned(), 0.25);
        scores.insert("b.example".to_owned(), 0.75);
        frontier.replace_host_centrality_scores(
            &scores, 100, "sampled-harmonic-v1", 4, 2
        ).unwrap();

        let top = frontier.top_host_centrality_scores(10).unwrap();
        assert_eq!(top.len(), 2);
        assert_eq!(top[0].host, "b.example");
        assert_eq!(top[0].algorithm_version, "sampled-harmonic-v1");
        assert_eq!(top[0].graph_edge_count, 4);

        let replacement = std::collections::BTreeMap::from([
            ("c.example".to_owned(), 0.5),
        ]);
        frontier.replace_host_centrality_scores(
            &replacement, 200, "sampled-harmonic-v1", 1, 1
        ).unwrap();
        let current = frontier.top_host_centrality_scores(10).unwrap();
        assert_eq!(current.len(), 1);
        assert_eq!(current[0].host, "c.example");
        assert_eq!(current[0].computed_at, 200);
    }

    #[test]
    fn host_link_snapshot_is_complete_and_deterministically_ordered() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        frontier.record_host_links(
            "z.example",
            &["b.example".to_owned(), "a.example".to_owned()],
            1,
        ).unwrap();
        frontier.record_host_links("a.example", &["c.example".to_owned()], 2).unwrap();

        let snapshot = frontier.host_link_snapshot().unwrap().unwrap();
        assert_eq!(snapshot, vec![
            ("a.example".to_owned(), "c.example".to_owned()),
            ("z.example".to_owned(), "a.example".to_owned()),
            ("z.example".to_owned(), "b.example".to_owned()),
        ]);
    }

    #[test]
    fn host_link_graph_rejects_invalid_hosts_and_normalizes_nothing_silently() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        assert!(frontier.record_host_links("Source.Example", &[], 1).is_err());
        assert!(frontier.record_host_links("source.example", &["Bad Host".to_owned()], 1).unwrap() == 0);
        assert!(frontier.record_host_links("source.example", &["source.example".to_owned()], 1).unwrap() == 0);
    }

    #[test]
    fn retry_and_failure_only_transition_leased_jobs() {
        let dir = tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        frontier.enqueue("https://example.org/a", "example.org", 0, 1, 10).unwrap();
        assert!(!frontier.mark_done("https://example.org/a", 31, 2).unwrap());
        let job = frontier.claim_due(1, 30, 1).unwrap().pop().unwrap();
        assert!(frontier.retry_at(&job.url, job.lease_until, 2, 500, "temporary").unwrap());
        assert_eq!(frontier.claim_due(499, 30, 1).unwrap().len(), 0);
        let job = frontier.claim_due(500, 30, 1).unwrap().pop().unwrap();
        assert!(frontier.mark_failed(&job.url, job.lease_until, 501, "permanent").unwrap());
        assert_eq!(frontier.counts().unwrap(), (0, 0, 0, 1));
    }
}
