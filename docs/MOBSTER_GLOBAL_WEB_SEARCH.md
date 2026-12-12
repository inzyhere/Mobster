# Global web directory rollout

The existing /v1/search route now supports a server-only Tavily basic general-web adapter with the unchanged directory result shape. No embedded search UI, SDK, API key in Android, generated answers, or raw page content. The existing local Rust node route remains available when configured. The separate directory service is a peer registry, not a search node.

## Activation
- Create a Tavily Researcher (free, no billing) account at https://app.tavily.com/.
- In existing mobster-platform-api Render service set MOBSTER_TAVILY_API_KEY to the key (secret), and MOBSTER_SEARCH_GATEWAY_ENABLED=true. Never commit the key. Do not enable pay-as-you-go.
- Existing shared database rate limiting must work. Gateway reserves at most 30 upstream attempts per UTC day (maximum 930 in a 31-day month), no retries, one basic search per explicit request. Other consumers of the same Tavily account reduce the available allowance.
- Android default search origin now points to the platform API; existing Gradle override remains.
- Test /v1/search?q=example&kind=web&page=0&limit=10 after deployment. Validate actual nonempty listings for representative terms and check browser opening, empty/error and quota states.

Tavily basic search returns a bounded initial result set; no fabricated pagination. Local node pagination and automatic Android lookahead remain. Suggestions use the existing local index only, which requires a co-located search node; cached titles/history still work without it. The current free quota is for a limited pilot, not mass-market scale. Google's Custom Search JSON API is closed to new customers and scheduled to end January 1 2027. Mwmbl's result licence includes noncommercial restrictions; do not enable its experimental debug adapter in a production app. Verify provider terms and underlying source rights before commercial launch. No provider account/key, deployment, or live results verified in this commit.
