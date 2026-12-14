# Retired: general web directory rollout

The Tavily document-search adapter and Android experimental Mwmbl fallback are removed by PR #34. Do not provision or configure these providers for Mobster search. The legacy /v1/search?kind=web contract is retained only as an alias for video search. The replacement architecture, validation gates and deployment notes are in [MOBSTER_VIDEO_SEARCH_REPLACEMENT.md](MOBSTER_VIDEO_SEARCH_REPLACEMENT.md).

The previously deployed Tavily environment key is not read by the replacement code. Remove it from the live service only after the replacement is verified and deployed; never print or commit it.
