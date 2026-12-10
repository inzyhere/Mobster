use anyhow::{Result, bail};
use url::Url;

const MAX_ROBOTS_BYTES: usize = 512 * 1024;
const PRODUCT_TOKEN: &str = "mobsterbot";
const MAX_ROBOTS_RULES: usize = 128;
const MAX_RULE_PATTERN_BYTES: usize = 512;
const MAX_RULE_WILDCARDS: usize = 32;

#[derive(Debug, Clone, PartialEq, Eq)]
struct Rule {
    allow: bool,
    pattern: String,
    specificity: usize,
}

#[derive(Debug, Clone, Default)]
struct Group {
    agents: Vec<String>,
    rules: Vec<Rule>,
    crawl_delay_ms: Option<u64>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RobotsDecision {
    Allow,
    Disallow,
}

#[derive(Debug, Clone, Default)]
pub struct RobotsPolicy {
    rules: Vec<Rule>,
    crawl_delay_ms: Option<u64>,
    deny_all: bool,
}

impl RobotsPolicy {
    /// Parse a bounded robots.txt document for the MobsterBot product token.
    /// This implements user-agent groups, Allow/Disallow precedence, '*' and
    /// terminal '$' matching. Unknown directives are ignored.
    pub fn parse(body: &str) -> Result<Self> {
        if body.len() > MAX_ROBOTS_BYTES || body.contains('\0') {
            bail!("robots.txt is oversized or contains NUL");
        }

        let mut groups = Vec::<Group>::new();
        let mut current = Group::default();
        let mut total_rules = 0usize;

        for raw_line in body.lines() {
            let line = raw_line.split('#').next().unwrap_or("").trim();
            if line.is_empty() {
                if !current.agents.is_empty() && (!current.rules.is_empty() || current.crawl_delay_ms.is_some()) {
                    groups.push(current);
                    current = Group::default();
                }
                continue;
            }

            let Some((name, value)) = line.split_once(':') else { continue };
            let name = name.trim().to_ascii_lowercase();
            let value = value.trim();
            if name == "user-agent" {
                if !current.agents.is_empty() && (!current.rules.is_empty() || current.crawl_delay_ms.is_some()) {
                    groups.push(current);
                    current = Group::default();
                }
                if !value.is_empty() {
                    current.agents.push(value.to_ascii_lowercase());
                }
            } else if name == "allow" || name == "disallow" {
                // Rules before the first User-agent belong to no group.
                if current.agents.is_empty() || value.is_empty() { continue; }
                let wildcards = value.bytes().filter(|byte| *byte == b'*').count();
                if value.len() > MAX_RULE_PATTERN_BYTES
                    || total_rules >= MAX_ROBOTS_RULES
                    || wildcards > MAX_RULE_WILDCARDS
                {
                    bail!("robots.txt contains an oversized or excessive rule");
                }
                total_rules += 1;
                let specificity = value.chars().filter(|ch| *ch != '*').count();
                current.rules.push(Rule {
                    allow: name == "allow",
                    pattern: value.to_owned(),
                    specificity,
                });
            } else if name == "crawl-delay" {
                if current.agents.is_empty() { continue; }
                if let Ok(seconds) = value.parse::<f64>() {
                    if seconds.is_finite() && seconds >= 0.0 && seconds <= 86_400.0 {
                        current.crawl_delay_ms = Some((seconds * 1_000.0).round() as u64);
                    }
                }
            }
        }
        if !current.agents.is_empty() {
            groups.push(current);
        }

        let has_product_group = groups.iter().any(|group| {
            group.agents.iter().any(|agent| agent.contains(PRODUCT_TOKEN))
        });
        let has_wildcard_group = groups.iter().any(|group| {
            group.agents.iter().any(|agent| agent == "*")
        });
        if !has_product_group && !has_wildcard_group {
            return Ok(Self::default());
        }

        let mut policy = Self::default();
        for group in groups {
            let matches = group.agents.iter().any(|agent| {
                if has_product_group {
                    agent != "*" && agent.contains(PRODUCT_TOKEN)
                } else {
                    agent == "*"
                }
            });
            if matches {
                policy.rules.extend(group.rules);
                if let Some(delay) = group.crawl_delay_ms {
                    policy.crawl_delay_ms = Some(policy.crawl_delay_ms.map_or(delay, |old| old.max(delay)));
                }
            }
        }
        Ok(policy)
    }

    /// Apply conservative status handling: unavailable robots (404) permits
    /// crawling, explicit authorization denial and server failures do not.
    pub fn from_http(status: u16, body: &str) -> Result<Self> {
        match status {
            200..=299 => Self::parse(body),
            404 => Ok(Self::default()),
            401 | 403 => Ok(Self { deny_all: true, ..Self::default() }),
            429 | 500..=599 => Ok(Self { deny_all: true, ..Self::default() }),
            _ => Ok(Self { deny_all: true, ..Self::default() }),
        }
    }

    pub fn decision(&self, target: &Url) -> RobotsDecision {
        if self.deny_all { return RobotsDecision::Disallow; }
        let mut path = target.path().to_owned();
        if let Some(query) = target.query() {
            path.push('?');
            path.push_str(query);
        }

        let mut winner: Option<&Rule> = None;
        for rule in &self.rules {
            if robots_pattern_matches(&rule.pattern, &path) {
                let replace = winner.is_none_or(|current| {
                    rule.specificity > current.specificity
                        || (rule.specificity == current.specificity && rule.allow && !current.allow)
                });
                if replace { winner = Some(rule); }
            }
        }
        match winner {
            Some(rule) if !rule.allow => RobotsDecision::Disallow,
            _ => RobotsDecision::Allow,
        }
    }

    pub fn crawl_delay_ms(&self) -> Option<u64> {
        self.crawl_delay_ms
    }
}

fn robots_pattern_matches(pattern: &str, path: &str) -> bool {
    let (pattern, anchored) = pattern.strip_suffix('$')
        .map_or((pattern, false), |value| (value, true));
    wildcard_prefix_match(pattern.as_bytes(), path.as_bytes(), anchored)
}

fn wildcard_prefix_match(pattern: &[u8], path: &[u8], anchored: bool) -> bool {
    // '*' is the only metacharacter here. Splitting into literal runs avoids
    // regex backtracking and bounds matching work by the number of runs.
    let parts = pattern.split(|byte| *byte == b'*').collect::<Vec<_>>();
    let leading_star = pattern.first() == Some(&b'*');
    let trailing_star = pattern.last() == Some(&b'*');
    let last = parts.len().saturating_sub(1);
    let mut cursor = 0usize;

    for (index, part) in parts.iter().enumerate() {
        if part.is_empty() { continue; }
        if index == 0 && !leading_star {
            if !path.starts_with(part) { return false; }
            cursor = part.len();
        } else if index == last && anchored && !trailing_star {
            if part.len() > path.len() { return false; }
            let suffix_start = path.len() - part.len();
            if suffix_start < cursor || &path[suffix_start..] != *part {
                return false;
            }
            cursor = path.len();
        } else {
            let Some(relative) = path.get(cursor..)
                .and_then(|remaining| remaining.windows(part.len()).position(|window| window == *part))
            else {
                return false;
            };
            cursor = cursor.saturating_add(relative).saturating_add(part.len());
        }
    }

    if anchored && !trailing_star {
        cursor == path.len()
    } else {
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn url(path: &str) -> Url {
        Url::parse(&format!("https://example.org{path}")).unwrap()
    }

    #[test]
    fn parses_agent_groups_and_uses_most_specific_match() {
        let policy = RobotsPolicy::parse(
            "User-agent: *\nDisallow: /private\n\nUser-agent: MobsterBot\nAllow: /private/public\nDisallow: /private\n"
        ).unwrap();
        assert_eq!(policy.decision(&url("/private/secret")), RobotsDecision::Disallow);
        assert_eq!(policy.decision(&url("/private/public")), RobotsDecision::Allow);
        assert_eq!(policy.decision(&url("/open")), RobotsDecision::Allow);
    }

    #[test]
    fn directives_before_first_user_agent_are_ignored() {
        let policy = RobotsPolicy::parse(
            "Disallow: /orphan\\nCrawl-delay: 99\\nUser-agent: MobsterBot\\nAllow: /public"
        ).unwrap();
        assert_eq!(policy.decision(&url("/orphan")), RobotsDecision::Allow);
        assert_eq!(policy.decision(&url("/public")), RobotsDecision::Allow);
        assert_eq!(policy.crawl_delay_ms(), None);
    }

    #[test]
    fn all_matching_product_token_groups_are_combined() {
        let policy = RobotsPolicy::parse(
            "User-agent: MobsterBot/1.0\nDisallow: /versioned\n\nUser-agent: MobsterBot\nDisallow: /base"
        ).unwrap();
        assert_eq!(policy.decision(&url("/versioned/page")), RobotsDecision::Disallow);
        assert_eq!(policy.decision(&url("/base/page")), RobotsDecision::Disallow);
        assert_eq!(policy.decision(&url("/public")), RobotsDecision::Allow);
    }

    #[test]
    fn partial_user_agent_prefix_does_not_override_wildcard_group() {
        let policy = RobotsPolicy::parse(
            "User-agent: *\nDisallow: /private\n\nUser-agent: Mob\nDisallow: /secret"
        ).unwrap();
        assert_eq!(policy.decision(&url("/private/page")), RobotsDecision::Disallow);
        assert_eq!(policy.decision(&url("/secret/page")), RobotsDecision::Allow);
    }

    #[test]
    fn versioned_mobsterbot_user_agent_matches_product_token() {
        let policy = RobotsPolicy::parse(
            "User-agent: MobsterBot/1.0\nDisallow: /private"
        ).unwrap();
        assert_eq!(policy.decision(&url("/private/page")), RobotsDecision::Disallow);
    }

    #[test]
    fn allow_wins_equal_length_tie_and_longer_rule_wins() {
        let policy = RobotsPolicy::parse(
            "User-agent: *\nDisallow: /docs\nAllow: /docs/public\nDisallow: /docs/public/private"
        ).unwrap();
        assert_eq!(policy.decision(&url("/docs/private")), RobotsDecision::Disallow);
        assert_eq!(policy.decision(&url("/docs/public/page")), RobotsDecision::Allow);
        assert_eq!(policy.decision(&url("/docs/public/private")), RobotsDecision::Disallow);
    }

    #[test]
    fn wildcard_end_anchor_and_query_are_considered() {
        let policy = RobotsPolicy::parse(
            "User-agent: *\nDisallow: /search?*secret=1$\nDisallow: /files/*.zip$"
        ).unwrap();
        assert_eq!(policy.decision(&url("/search?q=secret=1")), RobotsDecision::Disallow);
        assert_eq!(policy.decision(&url("/search?q=secret=10")), RobotsDecision::Allow);
        assert_eq!(policy.decision(&url("/files/a/b.zip")), RobotsDecision::Disallow);
    }

    #[test]
    fn status_handling_fails_closed_on_auth_and_server_errors() {
        assert_eq!(RobotsPolicy::from_http(404, "").unwrap().decision(&url("/any")), RobotsDecision::Allow);
        assert_eq!(RobotsPolicy::from_http(403, "").unwrap().decision(&url("/any")), RobotsDecision::Disallow);
        assert_eq!(RobotsPolicy::from_http(503, "").unwrap().decision(&url("/any")), RobotsDecision::Disallow);
        assert_eq!(RobotsPolicy::from_http(429, "").unwrap().decision(&url("/any")), RobotsDecision::Disallow);
    }

    #[test]
    fn crawl_delay_is_bounded_and_selected() {
        let policy = RobotsPolicy::parse(
            "User-agent: *\nCrawl-delay: 2.5\nDisallow: /x"
        ).unwrap();
        assert_eq!(policy.crawl_delay_ms(), Some(2_500));
        assert!(RobotsPolicy::parse(&format!("User-agent: *\n{}", "x".repeat(MAX_ROBOTS_BYTES + 1))).is_err());
    }
}
