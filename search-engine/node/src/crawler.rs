use anyhow::{Context, Result, anyhow};
use std::{
    collections::HashSet,
    path::Path,
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use url::Url;

use crate::{
    archive,
    fetch::{self, FetchedResponse},
    frontier::{CrawlJob, Frontier},
    robots::{RobotsDecision, RobotsPolicy},
};

const ROBOTS_CACHE_MAX_AGE_SECONDS: i64 = 86_400;
const ROBOTS_RETRY_SECONDS: i64 = 60;
const MAX_REDIRECTS: usize = 5;
const LEASE_RENEWAL_SECONDS: i64 = 3_600;

#[derive(Debug, Clone)]
enum RobotsLoad {
    Ready(RobotsPolicy),
    Deferred(i64),
    Rejected(&'static str),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum CrawlOutcome {
    Archived { url: String, status_code: u16, body_bytes: usize, redirects: usize, discovered_links: usize },
    Disallowed { url: String },
    Rejected { url: String, reason: &'static str },
    NotModified { url: String },
    Deferred { url: String, retry_at: i64 },
}

fn unix_now() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH)
        .unwrap_or_default().as_secs().min(i64::MAX as u64) as i64
}

fn complete_job(frontier: &mut Frontier, job: &CrawlJob) -> Result<()> {
    if !frontier.mark_done(&job.url, job.lease_until, unix_now())? {
        return Err(anyhow!("crawl lease lost before job completion"));
    }
    Ok(())
}

fn retry_job(frontier: &mut Frontier, job: &CrawlJob, retry_at: i64, error: &str) -> Result<()> {
    let Some(until)=frontier.retry_with_origin_cooldown(&job.url,job.lease_until,unix_now(),retry_at,error)? else {
        return Err(anyhow!("crawl lease lost before scheduling retry"));
    };
    tracing::info!(host=%job.host, cooldown_until=until, "publisher temporarily deferred");
    Ok(())
}

fn fail_job(frontier: &mut Frontier, job: &CrawlJob, error: &str) -> Result<()> {
    if !frontier.mark_failed(&job.url, job.lease_until, unix_now(), error)? {
        return Err(anyhow!("crawl lease lost before marking job failed"));
    }
    Ok(())
}

// A remote policy violation is terminal for this URL, not the crawl batch.
fn reject_job(frontier: &mut Frontier, job: &CrawlJob, reason: &'static str) -> Result<CrawlOutcome> {
    fail_job(frontier, job, reason)?;
    Ok(CrawlOutcome::Rejected { url: job.url.clone(), reason })
}

fn has_conditional_validators(validators: Option<&crate::frontier::PageValidators>) -> bool {
    validators.is_some_and(|saved| {
        saved.etag.as_deref().is_some_and(|value| !value.is_empty() && value.len() <= 4_096)
            || saved.last_modified.as_deref().is_some_and(|value| !value.is_empty() && value.len() <= 256)
    })
}

fn polite_delay_ms(policy: &RobotsPolicy) -> u64 {
    policy.crawl_delay_ms().unwrap_or(1_000).max(1_000)
}

fn delay_seconds(delay_ms: u64) -> i64 {
    let seconds = delay_ms.saturating_add(999) / 1_000;
    seconds.min(i64::MAX as u64) as i64
}

async fn wait_with_lease(frontier: &mut Frontier, job: &mut CrawlJob, delay_ms: u64) -> Result<()> {
    let mut remaining = delay_seconds(delay_ms).max(0) as u64;
    while remaining > 0 {
        let chunk = remaining.min(30);
        tokio::time::sleep(Duration::from_secs(chunk)).await;
        remaining -= chunk;
        if remaining > 0 {
            let now = unix_now();
            let Some(next_lease_until) = frontier.renew_lease(
                &job.url,
                job.lease_until,
                now,
                LEASE_RENEWAL_SECONDS,
            )? else {
                return Err(anyhow!("crawl lease was lost while waiting for origin politeness delay"));
            };
            job.lease_until = next_lease_until;
        }
    }
    Ok(())
}

async fn reserve_origin_request(
    frontier: &mut Frontier,
    job: &mut CrawlJob,
    host: &str,
    delay_ms: u64,
) -> Result<()> {
    let slot_at = frontier.reserve_origin_slot(host, unix_now(), delay_ms)?;
    let wait_seconds = slot_at.saturating_sub(unix_now()).max(0) as u64;
    wait_with_lease(frontier, job, wait_seconds.saturating_mul(1_000)).await
}

fn enqueue_robots_sitemaps(frontier: &mut Frontier, body: &str, depth: u32) -> Result<usize> {
    const MAX_ROBOTS_SITEMAPS: usize = 20;
    if depth >= crate::frontier::MAX_DEPTH { return Ok(0); }
    let now = unix_now();
    let mut accepted = 0usize;
    for line in body.lines().take(4_096) {
        let Some((name, value)) = line.split_once(':') else { continue };
        if !name.trim().eq_ignore_ascii_case("sitemap") { continue; }
        let raw = value.trim();
        if raw.is_empty() || raw.len() > 2_048 { continue; }
        let Ok(parsed) = crate::url_safety::canonicalize_discovery_url(raw) else { continue };
        let Some(host) = parsed.host_str() else { continue };
        let path = parsed.path().to_ascii_lowercase();
        if [".m3u8", ".mpd", ".mp4", ".webm", ".mp3", ".m4a", ".jpg", ".png", ".pdf", ".zip"]
            .iter().any(|suffix| path.ends_with(*suffix))
            || path.split('/').any(|part| matches!(part,
                "signup" | "sign-up" | "login" | "logout" | "subscribe" | "unsubscribe" | "optin"))
        {
            continue;
        }
        if frontier.enqueue(
            parsed.as_str(),
            &host.to_ascii_lowercase(),
            depth + 1,
            now,
            1_000,
        )? {
            accepted += 1;
            if accepted >= MAX_ROBOTS_SITEMAPS { break; }
        }
    }
    Ok(accepted)
}

/// Load and cache robots policy for one origin. If a robots request is needed,
/// wait out the origin's minimum delay before allowing the page request.
async fn ensure_robots(
    frontier: &mut Frontier,
    job: &mut CrawlJob,
    target: &Url,
) -> Result<RobotsLoad> {
    let robots_origin = target.origin().ascii_serialization();
    let now = unix_now();

    if let Some(cached) = frontier.cached_robots(&robots_origin, now, ROBOTS_CACHE_MAX_AGE_SECONDS)? {
        if cached.status_code == 429 || (500..=599).contains(&cached.status_code) {
            let retry_at = now.saturating_add(ROBOTS_RETRY_SECONDS);
            retry_job(frontier, job, retry_at, "robots endpoint temporarily unavailable")?;
            return Ok(RobotsLoad::Deferred(retry_at));
        }
        let policy = RobotsPolicy::from_http(cached.status_code, &cached.body)
            .context("parse cached robots policy")?;
        enqueue_robots_sitemaps(frontier, &cached.body, job.depth)?;
        return Ok(RobotsLoad::Ready(policy));
    }

    let mut robots_url = target.clone();
    robots_url.set_path("/robots.txt");
    robots_url.set_query(None);
    robots_url.set_fragment(None);

    let mut visited_robots = HashSet::new();
    let mut fetched = None;
    for _ in 0..=MAX_REDIRECTS {
        if !visited_robots.insert(robots_url.as_str().to_owned()) {
            break;
        }
        let robots_host = robots_url.host_str()
            .ok_or_else(|| anyhow!("robots URL has no host"))?
            .to_ascii_lowercase();
        reserve_origin_request(frontier, job, &robots_host, 1_000).await?;
        let response = match fetch::fetch_public(robots_url.as_str()).await {
            Ok(response) => response,
            Err(error) => {
                let retry_at = unix_now().saturating_add(ROBOTS_RETRY_SECONDS);
                retry_job(frontier, job, retry_at, &format!("robots fetch failed: {error}"))?;
                return Ok(RobotsLoad::Deferred(retry_at));
            }
        };
        if fetch::is_redirect_status(response.status_code) {
            let Some(location) = header_value(&response, "location") else { break };
            robots_url = match fetch::redirect_target(&robots_url, location) {
                Ok(next) => next,
                Err(_) => {
                    let reason = "unsafe robots redirect target";
                    fail_job(frontier, job, reason)?;
                    return Ok(RobotsLoad::Rejected(reason));
                }
            };
            continue;
        }
        fetched = Some(response);
        break;
    }

    let Some(response) = fetched else {
        let reason = "invalid robots redirect chain";
        fail_job(frontier, job, reason)?;
        return Ok(RobotsLoad::Rejected(reason));
    };

    if response.status_code == 429 || (500..=599).contains(&response.status_code) {
        let retry_at = unix_now().saturating_add(retry_after_seconds(&response, 1));
        retry_job(frontier, job, retry_at, "robots endpoint temporarily unavailable")?;
        return Ok(RobotsLoad::Deferred(retry_at));
    }
    if (200..=299).contains(&response.status_code) && response.body.len() > 512 * 1024 {
        let retry_at = unix_now().saturating_add(ROBOTS_RETRY_SECONDS);
        retry_job(frontier, job, retry_at, "robots response exceeds 512 KiB")?;
        return Ok(RobotsLoad::Deferred(retry_at));
    }

    let body = if (200..=299).contains(&response.status_code) {
        match String::from_utf8(response.body.clone()) {
            Ok(body) => body,
            Err(error) => {
                let retry_at = unix_now().saturating_add(ROBOTS_RETRY_SECONDS);
                retry_job(frontier, job, retry_at, &format!("robots.txt is not valid UTF-8: {error}"))?;
                return Ok(RobotsLoad::Deferred(retry_at));
            }
        }
    } else {
        String::new()
    };

    let policy = match RobotsPolicy::from_http(response.status_code, &body) {
        Ok(policy) => policy,
        Err(error) => {
            let retry_at = unix_now().saturating_add(ROBOTS_RETRY_SECONDS);
            retry_job(frontier, job, retry_at, &format!("robots parse failed: {error}"))?;
            return Ok(RobotsLoad::Deferred(retry_at));
        }
    };

    frontier.cache_robots(&robots_origin, response.status_code, &body, unix_now())?;
    enqueue_robots_sitemaps(frontier, &body, job.depth)?;
    Ok(RobotsLoad::Ready(policy))
}

fn header_value<'a>(response: &'a FetchedResponse, name: &str) -> Option<&'a str> {
    response.headers.iter()
        .find(|(key, _)| key.eq_ignore_ascii_case(name))
        .map(|(_, value)| value.as_str())
}

fn extract_xml_feed_urls(input: &str, base_url: &str) -> Vec<String> {
    const MAX_FEED_URLS: usize = 1_000;
    let Ok(base) = crate::url_safety::validate_crawl_url(base_url) else { return Vec::new() };
    let lower = input.to_ascii_lowercase();
    let mut found = Vec::new();
    let mut seen = HashSet::new();

    for tag_name in ["loc", "link"] {
        let opening = format!("<{tag_name}");
        let closing = format!("</{tag_name}>");
        let mut position = 0usize;
        while found.len() < MAX_FEED_URLS {
            let Some(relative) = lower.get(position..).and_then(|tail| tail.find(&opening)) else { break };
            let start = position + relative;
            let after_name = start + opening.len();
            let boundary = lower.as_bytes().get(after_name).copied();
            if !matches!(boundary, Some(b'>') | Some(b'/') | Some(b' ') | Some(b'\t') | Some(b'\r') | Some(b'\n')) {
                position = after_name;
                continue;
            }
            let Some(open_end) = lower[start..].find('>').map(|offset| start + offset) else { break };
            let tag = &input[start..=open_end];
            let content_start = open_end + 1;
            let element_text = || {
                lower.get(content_start..)
                    .and_then(|tail| tail.find(&closing).map(|offset| content_start + offset))
                    .map(|content_end| input[content_start..content_end].to_owned())
            };
            let raw_value = if tag_name == "link" {
                crate::html_attribute(tag, "href").map(str::to_owned).or_else(element_text)
            } else {
                element_text()
            };
            position = open_end + 1;
            let Some(raw_value) = raw_value else { continue };
            let candidate = html_escape::decode_html_entities(raw_value.trim())
                .trim().trim_start_matches("<![CDATA[").trim_end_matches("]]>").trim().to_owned();
            if candidate.is_empty() { continue; }
            let Ok(joined) = base.join(&candidate) else { continue };
            let Ok(normalized) = crate::url_safety::canonicalize_discovery_url(joined.as_str()) else { continue };
            if normalized.as_str().len() <= 2_048 && seen.insert(normalized.as_str().to_owned()) {
                found.push(normalized.to_string());
            }
        }
    }
    found
}

fn is_feed_content_type(content_type: &str) -> bool {
    !crate::is_html_content_type(content_type)
        && crate::is_xml_content_type(content_type)
}

fn enqueue_discovered_links(
    frontier: &mut Frontier,
    response: &FetchedResponse,
    depth: u32,
) -> Result<usize> {
    if depth >= crate::frontier::MAX_DEPTH { return Ok(0); }
    let Some(content_type) = crate::unique_content_type(&response.headers) else {
        return Ok(0);
    };
    let content_type = content_type.to_ascii_lowercase();
    let is_html = crate::is_html_content_type(&content_type);
    let is_feed = is_feed_content_type(&content_type);
    if !(is_html || is_feed)
        || crate::header_has_nofollow(&response.headers)
        || !(200..=299).contains(&response.status_code)
    {
        return Ok(0);
    }
    let Some(document) = crate::decode_response_text(&content_type, &response.body) else {
        return Ok(0);
    };
    let page_links = if is_html {
        crate::extract_html_links(&document, &response.final_url)
    } else {
        Vec::new()
    };
    let mut links = page_links.clone();
    if is_html {
        links.extend(crate::extract_html_sitemap_links(&document, &response.final_url));
    } else {
        links.extend(extract_xml_feed_urls(&document, &response.final_url));
    }

    // Only ordinary HTML hyperlinks contribute to the host graph. Sitemap and
    // feed entries remain crawl discoveries, but are not treated as page links.
    if is_html {
        if let Ok(source_url) = crate::url_safety::validate_crawl_url(&response.final_url) {
            if let Some(source_host) = source_url.host_str() {
                let source_host = source_host.to_ascii_lowercase();
                let mut destination_hosts = Vec::new();
                for link in &page_links {
                    let Ok(parsed) = crate::url_safety::canonicalize_discovery_url(link) else { continue };
                    if let Some(host) = parsed.host_str() {
                        destination_hosts.push(host.trim_end_matches('.').to_ascii_lowercase());
                    }
                }
                frontier.record_host_links(&source_host, &destination_hosts, unix_now())?;
            }
        }
    }

    // Do not spend frontier space on direct media payloads or account/
    // subscription actions. Watch pages and sitemaps remain discoverable.
    let mut accepted = 0usize;
    let now = unix_now();
    for link in links {
        let Ok(parsed) = crate::url_safety::canonicalize_discovery_url(&link) else { continue };
        if crate::video_navigation_url(&parsed) { continue; }
        let Some(host) = parsed.host_str() else { continue };
        let path = parsed.path().to_ascii_lowercase();
        if [".m3u8", ".mpd", ".mp4", ".webm", ".mp3", ".m4a", ".jpg", ".png", ".pdf", ".zip"]
            .iter().any(|suffix| path.ends_with(*suffix))
            || path.split('/').any(|part| matches!(part,
                "signup" | "sign-up" | "login" | "logout" | "subscribe" | "unsubscribe" | "optin"))
        {
            continue;
        }
        if frontier.enqueue(
            parsed.as_str(),
            &host.to_ascii_lowercase(),
            depth.saturating_add(1),
            now,
            1_000,
        )? {
            accepted += 1;
        }
    }
    Ok(accepted)
}

fn retry_after_seconds(response: &FetchedResponse, attempts: u32) -> i64 {
    let Some(value) = header_value(response, "retry-after").map(str::trim) else {
        return retry_backoff(attempts);
    };
    if let Ok(seconds) = value.parse::<u64>() {
        return seconds.clamp(1, 3_600) as i64;
    }
    if let Ok(retry_at) = httpdate::parse_http_date(value) {
        let remaining = retry_at.duration_since(SystemTime::now())
            .unwrap_or_default().as_secs();
        return remaining.clamp(1, 3_600) as i64;
    }
    retry_backoff(attempts)
}

fn retry_backoff(attempts: u32) -> i64 {
    let exponent = attempts.saturating_sub(1).min(5);
    30i64.saturating_mul(1i64 << exponent).min(900)
}

/// Crawl one leased frontier item. Every redirect destination receives its
/// own robots check and DNS-pinned request. Successful responses are written
/// to WARC before the frontier lease is completed.
pub async fn crawl_one(
    frontier: &mut Frontier,
    job: &mut CrawlJob,
    archive_path: &Path,
) -> Result<CrawlOutcome> {
    let mut current = crate::url_safety::validate_crawl_url(&job.url)
        .context("frontier job URL failed crawler safety policy")?;
    let original_host = current.host_str().ok_or_else(|| anyhow!("job URL has no host"))?.to_ascii_lowercase();
    if original_host != job.host.to_ascii_lowercase() {
        fail_job(frontier, job, "frontier URL host does not match stored host")?;
        return Err(anyhow!("frontier URL host mismatch"));
    }

    let mut visited = HashSet::new();
    let mut redirects = 0usize;

    loop {
        if !visited.insert(current.as_str().to_owned()) {
            return reject_job(frontier, job, "redirect loop detected");
        }

        let policy = match ensure_robots(frontier, job, &current).await? {
            RobotsLoad::Ready(policy) => policy,
            RobotsLoad::Rejected(reason) => {
                return Ok(CrawlOutcome::Rejected { url: job.url.clone(), reason });
            }
            RobotsLoad::Deferred(retry_at) => {
                return Ok(CrawlOutcome::Deferred { url: job.url.clone(), retry_at });
            }
        };

        if policy.decision(&current) == RobotsDecision::Disallow {
            complete_job(frontier, job)?;
            return Ok(CrawlOutcome::Disallowed { url: current.to_string() });
        }

        let host = current.host_str().unwrap_or_default().to_ascii_lowercase();
        let delay_ms = polite_delay_ms(&policy);
        reserve_origin_request(frontier, job, &host, delay_ms).await?;

        let validators = frontier.page_validators(current.as_str())?;
        let response = match fetch::fetch_public_conditional(
            current.as_str(),
            validators.as_ref().and_then(|saved| saved.etag.as_deref()),
            validators.as_ref().and_then(|saved| saved.last_modified.as_deref()),
        ).await {
            Ok(response) => response,
            Err(error) => {
                let now = unix_now();
                let retry_at = unix_now().saturating_add(retry_backoff(job.attempts));
                retry_job(frontier, job, retry_at, &format!("HTTP fetch failed: {error}"))?;
                return Ok(CrawlOutcome::Deferred { url: job.url.clone(), retry_at });
            }
        };

        if response.status_code == 304 {
            if !has_conditional_validators(validators.as_ref()) {
                let retry_at = unix_now().saturating_add(retry_backoff(job.attempts));
                retry_job(
                    frontier,
                    job,
                    retry_at,
                    "origin returned HTTP 304 without cached conditional validators",
                )?;
                return Ok(CrawlOutcome::Deferred { url: job.url.clone(), retry_at });
            }
            frontier.refresh_page_validators(
                current.as_str(),
                header_value(&response, "etag"),
                header_value(&response, "last-modified"),
                unix_now(),
            )?;
            complete_job(frontier, job)?;
            return Ok(CrawlOutcome::NotModified { url: current.to_string() });
        }

        if response.status_code == 429 || (500..=599).contains(&response.status_code) {
            let now = unix_now();
            let retry_at = unix_now().saturating_add(retry_after_seconds(&response, job.attempts));
            retry_job(frontier, job, retry_at, &format!("origin returned HTTP {}", response.status_code))?;
            return Ok(CrawlOutcome::Deferred { url: job.url.clone(), retry_at });
        }

        if fetch::is_redirect_status(response.status_code) {
            let Some(location) = header_value(&response, "location") else {
                archive::append_response(
                    archive_path, &response.final_url, &response.status_line,
                    &response.headers, &response.body,
                )?;
                complete_job(frontier, job)?;
                return Ok(CrawlOutcome::Archived {
                    url: response.final_url,
                    status_code: response.status_code,
                    body_bytes: response.body.len(),
                    redirects,
                    discovered_links: 0,
                });
            };
            archive::append_response(
                archive_path, &response.final_url, &response.status_line,
                &response.headers, &response.body,
            )?;
            if redirects >= MAX_REDIRECTS {
                return reject_job(frontier, job, "maximum redirect count exceeded");
            }
            let next = match fetch::redirect_target(&current, location) {
                Ok(next) => next,
                Err(_) => {
                    return reject_job(frontier, job, "unsafe page redirect target");
                }
            };
            redirects += 1;
            current = next;
            continue;
        }

        archive::append_response(
            archive_path, &response.final_url, &response.status_line,
            &response.headers, &response.body,
        )?;
        if (200..=299).contains(&response.status_code) {
            frontier.set_page_validators(
                &response.final_url,
                header_value(&response, "etag"),
                header_value(&response, "last-modified"),
                unix_now(),
            )?;
        }
        let discovered_links = enqueue_discovered_links(frontier, &response, job.depth)?;
        complete_job(frontier, job)?;
        return Ok(CrawlOutcome::Archived {
            url: response.final_url,
            status_code: response.status_code,
            body_bytes: response.body.len(),
            redirects,
            discovered_links,
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unsafe_redirect_rejection_does_not_stop_other_frontier_jobs() {
        let dir = tempfile::tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        let bad = "https://example.org/watch/bad";
        let good = "https://other.org/watch/good";
        let now = unix_now();
        frontier.enqueue(bad, "example.org", 0, now, 1000).unwrap();
        frontier.enqueue(good, "other.org", 0, now, 1000).unwrap();
        let job = frontier.claim_url(bad, now, 300).unwrap().unwrap();
        let current = Url::parse(bad).unwrap();
        assert!(fetch::redirect_target(&current, "http://example.org/watch/bad").is_err());
        let outcome = reject_job(&mut frontier, &job, "unsafe page redirect target").unwrap();
        assert_eq!(outcome, CrawlOutcome::Rejected { url: bad.to_owned(), reason: "unsafe page redirect target" });
        assert!(frontier.claim_url(bad, now, 300).unwrap().is_none());
        assert!(frontier.claim_url(good, now, 300).unwrap().is_some());
    }

    #[test]
    fn feed_content_type_requires_a_real_xml_media_type() {
        for value in [
            "application/xml",
            "text/xml; charset=utf-8",
            "application/rss+xml",
            "application/atom+xml; charset=utf-8",
            "application/vnd.example.feed+xml",
        ] {
            assert!(is_feed_content_type(value), "{value}");
        }
        for value in [
            "application/notxml",
            "application/xml-dtd",
            "text/plain",
            "text/html",
            "application/xhtml+xml",
        ] {
            assert!(!is_feed_content_type(value), "{value}");
        }
    }

    #[test]
    fn xhtml_is_classified_as_html_not_as_a_feed() {
        assert!(crate::is_html_content_type("application/xhtml+xml; charset=utf-8"));
        assert!(!is_feed_content_type("application/xhtml+xml; charset=utf-8"));
        assert!(is_feed_content_type("application/xml; charset=utf-8"));
    }

    #[test]
    fn unsolicited_not_modified_response_is_not_treated_as_cached_content() {
        assert!(!has_conditional_validators(None));
        assert!(!has_conditional_validators(Some(&crate::frontier::PageValidators {
            etag: None,
            last_modified: None,
        })));
        assert!(has_conditional_validators(Some(&crate::frontier::PageValidators {
            etag: Some("\"v1\"".to_owned()),
            last_modified: None,
        })));
        assert!(has_conditional_validators(Some(&crate::frontier::PageValidators {
            etag: None,
            last_modified: Some("Wed, 21 Oct 2015 07:28:00 GMT".to_owned()),
        })));
        assert!(!has_conditional_validators(Some(&crate::frontier::PageValidators {
            etag: Some("x".repeat(4_097)),
            last_modified: Some("x".repeat(257)),
        })));
        assert!(has_conditional_validators(Some(&crate::frontier::PageValidators {
            etag: Some("x".repeat(4_097)),
            last_modified: Some("Wed, 21 Oct 2015 07:28:00 GMT".to_owned()),
        })));
    }

    #[test]
    fn robots_sitemaps_are_discoveries_not_explicit_seeds() {
        let dir = tempfile::tempdir().unwrap();
        let mut frontier = Frontier::open(&dir.path().join("frontier.sqlite")).unwrap();
        let body = "User-agent: *\nSitemap: https://example.org/sitemap.xml\n";
        assert_eq!(enqueue_robots_sitemaps(&mut frontier, body, 0).unwrap(), 1);
        assert!(frontier.claim_due_through_depth(unix_now(), 30, 1, Some(0)).unwrap().is_empty());
        assert_eq!(frontier.claim_due(unix_now(), 30, 1).unwrap()[0].depth, 1);
        assert_eq!(enqueue_robots_sitemaps(&mut frontier, body, crate::frontier::MAX_DEPTH).unwrap(), 0);
    }

    #[test]
    fn robots_sitemap_directives_are_extracted_without_accepting_unsafe_targets() {
        let body = "User-agent: *\nDisallow: /private\nSitemap: https://example.org/sitemap.xml\nSitemap: file:///etc/passwd\n";
        let urls = body.lines()
            .filter_map(|line| line.split_once(':'))
            .filter(|(name, _)| name.trim().eq_ignore_ascii_case("sitemap"))
            .filter_map(|(_, value)| crate::url_safety::validate_crawl_url(value.trim()).ok())
            .map(|url| url.to_string())
            .collect::<Vec<_>>();
        assert_eq!(urls, vec!["https://example.org/sitemap.xml"]);
    }

    #[test]
    fn sitemap_and_rss_urls_are_extracted_with_bounds_and_validation() {
        let sitemap = r#"<urlset><url><loc>https://example.org/video/1</loc></url><url><loc>http://127.0.0.1/private</loc></url></urlset>"#;
        assert_eq!(
            extract_xml_feed_urls(sitemap, "https://example.org/sitemap.xml"),
            vec!["https://example.org/video/1"]
        );
        let rss = r#"<rss><channel><item><link>https://example.org/watch/2</link></item></channel></rss>"#;
        assert_eq!(
            extract_xml_feed_urls(rss, "https://example.org/feed.xml"),
            vec!["https://example.org/watch/2"]
        );
        let atom = r#"<feed><entry><link href="https://example.org/watch/3"/></entry></feed>"#;
        assert_eq!(
            extract_xml_feed_urls(atom, "https://example.org/feed.atom"),
            vec!["https://example.org/watch/3"]
        );
    }

    #[test]
    fn politeness_delay_has_a_one_second_floor_and_rounds_up() {
        let policy = RobotsPolicy::parse("User-agent: *\nCrawl-delay: 2.5").unwrap();
        assert_eq!(polite_delay_ms(&policy), 2_500);
        assert_eq!(delay_seconds(2_500), 3);
        assert_eq!(delay_seconds(0), 0);
    }

    #[test]
    fn numeric_retry_after_is_bounded_and_takes_precedence() {
        let response = FetchedResponse {
            final_url: "https://example.org/".into(),
            status_code: 429,
            status_line: "HTTP/1.1 429 Too Many Requests".into(),
            headers: vec![("Retry-After".into(), "120".into())],
            body: Vec::new(),
        };
        assert_eq!(retry_after_seconds(&response, 1), 120);
        let excessive = FetchedResponse {
            headers: vec![("Retry-After".into(), "999999".into())],
            ..response.clone()
        };
        assert_eq!(retry_after_seconds(&excessive, 1), 3_600);
        let invalid = FetchedResponse {
            headers: vec![("Retry-After".into(), "tomorrow".into())],
            ..response
        };
        assert_eq!(retry_after_seconds(&invalid, 2), 60);
    }

    #[test]
    fn http_date_retry_after_is_parsed_and_bounded() {
        let retry_at = SystemTime::now() + Duration::from_secs(1_800);
        let response = FetchedResponse {
            final_url: "https://example.org/".into(),
            status_code: 503,
            status_line: "HTTP/1.1 503 Service Unavailable".into(),
            headers: vec![("Retry-After".into(), httpdate::fmt_http_date(retry_at))],
            body: Vec::new(),
        };
        let delay = retry_after_seconds(&response, 1);
        assert!((1_790..=1_800).contains(&delay));

        let expired = FetchedResponse {
            headers: vec![("Retry-After".into(), httpdate::fmt_http_date(SystemTime::UNIX_EPOCH))],
            ..response.clone()
        };
        assert_eq!(retry_after_seconds(&expired, 1), 1);

        let excessive = FetchedResponse {
            headers: vec![("Retry-After".into(), httpdate::fmt_http_date(SystemTime::now() + Duration::from_secs(7_200)))],
            ..response
        };
        assert_eq!(retry_after_seconds(&excessive, 1), 3_600);
    }

    #[test]
    fn retry_backoff_is_bounded() {
        assert_eq!(retry_backoff(1), 30);
        assert_eq!(retry_backoff(2), 60);
        assert_eq!(retry_backoff(99), 900);
    }
}
