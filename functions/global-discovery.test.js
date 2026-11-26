const test = require("node:test");
const assert = require("node:assert/strict");
const {
  createYouTubeDiscoveryAdapter,
  createGlobalDiscoveryService,
  normalizeSearchRequest
} = require("./global-discovery");

function response(payload, ok = true, status = 200) {
  return { ok, status, json: async () => payload };
}

test("normalizes and bounds global video search inputs", () => {
  assert.deepEqual(normalizeSearchRequest({
    query: "  Indian   railway  ",
    limit: 10,
    regionCode: "in",
    language: "hi"
  }), {
    query: "Indian railway",
    cursor: null,
    limit: 10,
    regionCode: "IN",
    language: "hi"
  });
  assert.throws(() => normalizeSearchRequest({ query: "x" }), error => error.code === "invalid_discovery_query");
  assert.throws(() => normalizeSearchRequest({ query: "video", limit: 21 }), error => error.code === "invalid_discovery_limit");
  assert.throws(() => normalizeSearchRequest({ query: "video", regionCode: "IND" }), error => error.code === "invalid_discovery_region");
});

test("maps supported YouTube search results into provider-neutral content records", async () => {
  let requested;
  const adapter = createYouTubeDiscoveryAdapter({
    apiKey: "test-secret",
    fetchImpl: async url => {
      requested = new URL(url);
      return response({
        nextPageToken: "next-page",
        items: [{
          id: { videoId: "abcdefghijk" },
          snippet: {
            title: "A video",
            description: "Description",
            channelTitle: "Creator",
            channelId: "channel_1",
            publishedAt: "2026-01-01T00:00:00Z",
            liveBroadcastContent: "live",
            thumbnails: { high: { url: "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg" } }
          }
        }]
      });
    }
  });
  const result = await adapter.search({
    query: "live music",
    regionCode: "IN",
    language: "hi",
    limit: 10
  });
  assert.equal(requested.searchParams.get("q"), "live music");
  assert.equal(requested.searchParams.get("regionCode"), "IN");
  assert.equal(requested.searchParams.get("relevanceLanguage"), "hi");
  assert.equal(requested.searchParams.get("key"), "test-secret");
  assert.equal(result.nextCursor, "next-page");
  assert.deepEqual(result.items[0], {
    contentId: "youtube:abcdefghijk",
    providerId: "youtube",
    providerContentId: "abcdefghijk",
    canonicalUrl: "https://www.youtube.com/watch?v=abcdefghijk",
    title: "A video",
    description: "Description",
    creatorName: "Creator",
    creatorId: "channel_1",
    thumbnailUrl: "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg",
    publishedAt: "2026-01-01T00:00:00Z",
    contentType: "live",
    liveState: "live",
    availabilityState: "unknown"
  });
});

test("rejects malformed provider items and unsafe thumbnail hosts", async () => {
  const adapter = createYouTubeDiscoveryAdapter({
    apiKey: "test-secret",
    fetchImpl: async () => response({
      items: [
        { id: { videoId: "abcdefghijk" }, snippet: { title: "Safe", thumbnails: { high: { url: "http://i.ytimg.com/a.jpg" } } } },
        { id: { videoId: "not-a-video-id" }, snippet: { title: "Bad" } },
        { id: { videoId: "lmnopqrstuv" }, snippet: { title: "Unsafe", thumbnails: { high: { url: "https://evil.example/a.jpg" } } } }
      ]
    })
  });
  const result = await adapter.search({ query: "safe videos" });
  assert.equal(result.items.length, 2);
  assert.equal(result.items[0].thumbnailUrl, "");
  assert.equal(result.items[1].thumbnailUrl, "");
});

test("fails closed when provider credentials or API responses are unavailable", async () => {
  const noKey = createYouTubeDiscoveryAdapter({ apiKey: "" });
  await assert.rejects(noKey.search({ query: "public videos" }), error => error.status === 503);

  const failed = createYouTubeDiscoveryAdapter({
    apiKey: "test-secret",
    fetchImpl: async () => response({}, false, 403)
  });
  await assert.rejects(failed.search({ query: "public videos" }), error => error.status === 503);
});

test("global discovery routes through registered supported adapters", async () => {
  let received;
  const service = createGlobalDiscoveryService({
    adapters: [{
      providerId: "youtube",
      search: async input => { received = input; return { providerId: "youtube", items: [], nextCursor: null }; }
    }]
  });
  const result = await service.search({ query: "public videos", limit: 5 });
  assert.equal(received.query, "public videos");
  assert.equal(result.providerId, "youtube");
});
