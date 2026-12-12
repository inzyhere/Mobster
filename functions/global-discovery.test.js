const test = require("node:test");
const assert = require("node:assert/strict");
const {
  createYouTubeDiscoveryAdapter,
  createInternetArchiveDiscoveryAdapter,
  createPeerTubeDiscoveryAdapter,
  createWikimediaCommonsDiscoveryAdapter,
  createGlobalDiscoveryService,
  normalizeSearchRequest,
  youtubeQuotaDayKey
} = require("./global-discovery");

function response(payload, ok = true, status = 200) {
  return { ok, status, json: async () => payload };
}

test("aligns discovery quota day boundaries with YouTube Pacific Time reset", () => {
  assert.equal(youtubeQuotaDayKey(Date.parse("2026-11-26T07:59:00Z")), "2026-11-25");
  assert.equal(youtubeQuotaDayKey(Date.parse("2026-11-26T08:01:00Z")), "2026-11-26");
});

test("normalizes and bounds global video search inputs", () => {
  assert.deepEqual(normalizeSearchRequest({
    query: "  Indian   railway\n\t stations  ",
    limit: 10,
    regionCode: "in",
    language: "hi"
  }), {
    query: "Indian railway stations",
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
  assert.equal(result.items[0].contentType, "video");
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


function fakeFirestore() {
  const documents = new Map();
  const db = {
    collection(name) {
      return {
        doc(id) { return { key: name + "/" + id }; }
      };
    },
    async runTransaction(callback) {
      return callback({
        async get(reference) {
          const value = documents.get(reference.key);
          return { exists: value !== undefined, data: () => value };
        },
        set(reference, value, options = {}) {
          const previous = options.merge ? documents.get(reference.key) || {} : {};
          documents.set(reference.key, { ...previous, ...value });
        }
      });
    }
  };
  return { db, documents };
}

test("invalid search input does not consume the provider quota", async () => {
  const { db } = fakeFirestore();
  let providerCalls = 0;
  const service = createGlobalDiscoveryService({
    db,
    clock: () => Date.UTC(2026, 10, 26, 12, 0, 0),
    globalDailyLimit: 1,
    adapters: [{
      providerId: "youtube",
      search: async () => { providerCalls += 1; return { items: [] }; }
    }]
  });
  await assert.rejects(
    service.search({ uid: "viewer-1", query: "x" }),
    error => error.code === "invalid_discovery_query"
  );
  await service.search({ uid: "viewer-1", query: "valid query" });
  assert.equal(providerCalls, 1);
});

test("global discovery enforces per-user minute limits before provider requests", async () => {
  const { db } = fakeFirestore();
  let providerCalls = 0;
  const service = createGlobalDiscoveryService({
    db,
    clock: () => Date.UTC(2026, 10, 26, 12, 0, 0),
    userMinuteLimit: 1,
    adapters: [{
      providerId: "youtube",
      search: async () => { providerCalls += 1; return { items: [] }; }
    }]
  });
  await service.search({ uid: "viewer-1", query: "first query" });
  await assert.rejects(
    service.search({ uid: "viewer-1", query: "second query" }),
    error => error.status === 429 && error.code === "discovery_rate_limited"
  );
  assert.equal(providerCalls, 1);
});

test("global discovery enforces a shared daily provider budget across accounts", async () => {
  const { db } = fakeFirestore();
  let providerCalls = 0;
  const service = createGlobalDiscoveryService({
    db,
    clock: () => Date.UTC(2026, 10, 26, 12, 0, 0),
    globalDailyLimit: 1,
    userMinuteLimit: 10,
    adapters: [{
      providerId: "youtube",
      search: async () => { providerCalls += 1; return { items: [] }; }
    }]
  });
  await service.search({ uid: "viewer-1", query: "first query" });
  await assert.rejects(
    service.search({ uid: "viewer-2", query: "second query" }),
    error => error.status === 429 && error.code === "discovery_quota_exhausted"
  );
  assert.equal(providerCalls, 1);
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


test("missing provider credentials do not consume the shared search quota", async () => {
  const { db, documents } = fakeFirestore();
  const adapter = createYouTubeDiscoveryAdapter({
    apiKey: "",
    fetchImpl: async () => {
      throw new Error("The provider must not be called without credentials.");
    }
  });
  const service = createGlobalDiscoveryService({
    db,
    globalDailyLimit: 1,
    adapters: [adapter]
  });
  await assert.rejects(
    service.search({ uid: "viewer-1", query: "valid query" }),
    error => error.status === 503 && error.code === "discovery_unavailable"
  );
  assert.equal(documents.size, 0);
});


test("Internet Archive adapter returns safe public moving-image records and paginates", async () => {
  let requested;
  const adapter = createInternetArchiveDiscoveryAdapter({
    fetchImpl: async url => {
      requested = new URL(url);
      return response({
        response: {
          numFound: 25,
          docs: [{
            identifier: "public-film_01",
            title: "Public Film",
            description: "A public domain film",
            creator: ["Archive Creator"],
            date: "1940"
          }, {
            identifier: "../unsafe",
            title: "Unsafe identifier"
          }]
        }
      });
    }
  });
  const result = await adapter.search({ query: "public film", limit: 10 });
  assert.equal(requested.hostname, "archive.org");
  assert.match(requested.searchParams.get("q"), /mediatype:movies/);
  assert.equal(requested.searchParams.get("rows"), "10");
  assert.equal(result.items.length, 1);
  assert.equal(result.items[0].providerId, "internet_archive");
  assert.equal(result.items[0].canonicalUrl, "https://archive.org/details/public-film_01");
  assert.equal(result.items[0].creatorName, "Archive Creator");
  assert.equal(result.nextCursor, "2");
});

test("global discovery merges independent providers and carries provider-specific cursors", async () => {
  const received = [];
  const service = createGlobalDiscoveryService({
    adapters: [
      {
        providerId: "youtube",
        search: async input => {
          received.push({ provider: "youtube", cursor: input.cursor, limit: input.limit });
          return {
            providerId: "youtube",
            items: [{ contentId: "yt:1" }, { contentId: "yt:2" }],
            nextCursor: "youtube-next"
          };
        }
      },
      {
        providerId: "internet_archive",
        search: async input => {
          received.push({ provider: "internet_archive", cursor: input.cursor, limit: input.limit });
          return {
            providerId: "internet_archive",
            items: [{ contentId: "ia:1" }, { contentId: "ia:2" }],
            nextCursor: "2"
          };
        }
      }
    ]
  });
  const first = await service.search({ query: "public films", limit: 4 });
  assert.deepEqual(first.items.map(item => item.contentId), ["yt:1", "ia:1", "yt:2", "ia:2"]);
  assert.equal(first.providerId, "multi");
  assert.ok(first.nextCursor.startsWith("g1."));
  await service.search({ query: "public films", limit: 4, cursor: first.nextCursor });
  await assert.rejects(
    service.search({ query: "different search", limit: 4, cursor: first.nextCursor }),
    error => error.code === "invalid_discovery_cursor"
  );
  await assert.rejects(
    service.search({ query: "public films", limit: 4, regionCode: "IN", cursor: first.nextCursor }),
    error => error.code === "invalid_discovery_cursor"
  );
  assert.deepEqual(received.slice(2), [
    { provider: "youtube", cursor: "youtube-next", limit: 2 },
    { provider: "internet_archive", cursor: "2", limit: 2 }
  ]);
});

test("Internet Archive results survive an unavailable YouTube provider", async () => {
  const service = createGlobalDiscoveryService({
    adapters: [
      {
        providerId: "youtube",
        search: async () => { throw Object.assign(new Error("offline"), { code: "provider_search_failed" }); }
      },
      {
        providerId: "internet_archive",
        search: async () => ({
          providerId: "internet_archive",
          items: [{ contentId: "ia:available" }],
          nextCursor: null
        })
      }
    ]
  });
  const result = await service.search({ query: "public films", limit: 10 });
  assert.equal(result.items.length, 1);
  assert.equal(result.items[0].contentId, "ia:available");
  assert.deepEqual(result.providerErrors, [{ providerId: "youtube", code: "provider_search_failed" }]);
});


test("Internet Archive remains searchable after the shared YouTube daily quota is exhausted", async () => {
  const { db } = fakeFirestore();
  const service = createGlobalDiscoveryService({
    db,
    globalDailyLimit: 0,
    adapters: [
      { providerId: "youtube", search: async () => { throw new Error("YouTube should be skipped"); } },
      {
        providerId: "internet_archive",
        search: async () => ({
          providerId: "internet_archive",
          items: [{ contentId: "ia:quota-independent" }],
          nextCursor: null
        })
      }
    ]
  });
  const result = await service.search({ uid: "viewer-1", query: "public films", limit: 10 });
  assert.deepEqual(result.providerIds, ["internet_archive"]);
  assert.deepEqual(result.items.map(item => item.contentId), ["ia:quota-independent"]);
});


test("PeerTube adapter returns only explicit public reusable-licence videos and paginates", async () => {
  let requested;
  const adapter = createPeerTubeDiscoveryAdapter({
    fetchImpl: async url => {
      requested = new URL(url);
      return response({
        total: 45,
        data: [
          {
            uuid: "video-public-1",
            url: "https://tube.example/videos/watch/video-public-1",
            name: "Public federated video",
            description: "Openly reusable video",
            privacy: { id: 1, label: "Public" },
            licence: { label: "Attribution - Share Alike", url: "https://creativecommons.org/licenses/by-sa/4.0/" },
            account: { displayName: "Creator" },
            thumbnailPath: "/lazy-static/thumbnails/1.jpg",
            duration: 90,
            publishedAt: "2026-01-01T00:00:00Z"
          },
          {
            uuid: "video-private",
            url: "https://tube.example/videos/watch/video-private",
            privacy: { id: 2, label: "Private" },
            licence: { label: "Attribution" }
          },
          {
            uuid: "video-nc",
            url: "https://tube.example/videos/watch/video-nc",
            privacy: 1,
            licence: { label: "Attribution - Non Commercial" }
          },
          {
            uuid: "video-unknown",
            url: "https://tube.example/videos/watch/video-unknown",
            privacy: 1,
            licence: {}
          },
          {
            uuid: "video-unsafe",
            url: "http://127.0.0.1/videos/watch/video-unsafe",
            privacy: 1,
            licence: { label: "Attribution" }
          }
        ]
      });
    }
  });
  const result = await adapter.search({ query: "public films", limit: 10 });
  assert.equal(requested.hostname, "sepiasearch.org");
  assert.equal(requested.searchParams.get("search"), "public films");
  assert.equal(requested.searchParams.get("start"), "0");
  assert.equal(requested.searchParams.get("count"), "10");
  assert.equal(requested.searchParams.get("nsfw"), "false");
  assert.equal(result.items.length, 1);
  assert.equal(result.items[0].providerId, "peertube");
  assert.match(result.items[0].contentId, /^peertube:[a-f0-9]{64}$/);
  assert.equal(result.items[0].providerContentId, "tube.example:video-public-1");
  assert.equal(result.items[0].creatorName, "Creator");
  assert.equal(result.items[0].thumbnailUrl, "https://tube.example/lazy-static/thumbnails/1.jpg");
  assert.equal(result.items[0].license, "Attribution - Share Alike");
  assert.equal(result.items[0].licenseUrl, "https://creativecommons.org/licenses/by-sa/4.0/");
  assert.equal(result.nextCursor, "10");
});

test("PeerTube adapter validates pagination cursors and isolates provider failures", async () => {
  const adapter = createPeerTubeDiscoveryAdapter({
    fetchImpl: async () => response({ total: 30, data: [] })
  });
  await assert.rejects(
    adapter.search({ query: "public films", cursor: "-1" }),
    error => error.code === "invalid_discovery_cursor"
  );
  const result = await adapter.search({ query: "public films", cursor: "20", limit: 10 });
  assert.equal(result.nextCursor, null);

  const unavailable = createPeerTubeDiscoveryAdapter({
    fetchImpl: async () => response({}, false, 503)
  });
  await assert.rejects(
    unavailable.search({ query: "public films" }),
    error => error.code === "provider_search_failed" && error.status === 502
  );
});

test("global discovery keeps PeerTube results when YouTube is unavailable", async () => {
  const service = createGlobalDiscoveryService({
    adapters: [
      {
        providerId: "youtube",
        search: async () => { throw Object.assign(new Error("offline"), { code: "provider_search_failed" }); }
      },
      {
        providerId: "peertube",
        search: async () => ({
          providerId: "peertube",
          items: [{ contentId: "peertube:available" }],
          nextCursor: null
        })
      }
    ]
  });
  const result = await service.search({ query: "public videos", limit: 10 });
  assert.deepEqual(result.providerIds, ["peertube"]);
  assert.deepEqual(result.items.map(item => item.contentId), ["peertube:available"]);
  assert.deepEqual(result.providerErrors, [{ providerId: "youtube", code: "provider_search_failed" }]);
});


test("Wikimedia Commons adapter resolves public videos and enforces reusable licences", async () => {
  const requested = [];
  const adapter = createWikimediaCommonsDiscoveryAdapter({
    fetchImpl: async url => {
      const parsed = new URL(url);
      requested.push(parsed);
      if (parsed.searchParams.get("list") === "search") {
        return response({
          continue: { sroffset: 20, continue: "-||" },
          query: { search: [
            { pageid: 101, title: "File:Open film.mp4", timestamp: "2026-01-01T00:00:00Z" },
            { pageid: 102, title: "File:Noncommercial film.mp4", timestamp: "2026-01-02T00:00:00Z" },
            { pageid: 103, title: "File:Unknown licence.mp4", timestamp: "2026-01-03T00:00:00Z" },
            { pageid: 104, title: "File:Unsafe media.mp4", timestamp: "2026-01-04T00:00:00Z" }
          ] }
        });
      }
      return response({
        query: { pages: [
          {
            pageid: 101,
            title: "File:Open film.mp4",
            videoinfo: [{
              mime: "video/webm",
              mediatype: "VIDEO",
              duration: 125,
              extmetadata: {
                LicenseShortName: { value: "CC BY-SA 4.0" },
                LicenseUrl: { value: "https://creativecommons.org/licenses/by-sa/4.0/" },
                Artist: { value: "Open Creator" },
                ObjectName: { value: "Open Film" },
                ImageDescription: { value: "A reusable film" }
              },
              derivatives: [
                { src: "https://upload.wikimedia.org/wikipedia/commons/transcoded/a/a1/Open.webm/Open.webm.720p.vp9.webm", type: "video/webm", height: 720, width: 1280, bandwidth: 800000, transcodekey: "vp9" },
                { src: "https://upload.wikimedia.org/wikipedia/commons/transcoded/a/a1/Open.webm/Open.webm.720p.h264.mp4", type: "video/mp4", height: 720, width: 1280, bandwidth: 700000, transcodekey: "h264" }
              ],
              thumburls: [{ thumburl: "https://upload.wikimedia.org/wikipedia/commons/thumb/a/a1/Open.jpg" }]
            }]
          },
          {
            pageid: 102,
            title: "File:Noncommercial film.mp4",
            videoinfo: [{
              mime: "video/mp4", mediatype: "VIDEO",
              extmetadata: {
                LicenseShortName: { value: "CC BY-NC 4.0" },
                LicenseUrl: { value: "https://creativecommons.org/licenses/by-nc/4.0/" }
              },
              url: "https://upload.wikimedia.org/wikipedia/commons/a/a1/nc.mp4"
            }]
          },
          {
            pageid: 103,
            title: "File:Unknown licence.mp4",
            videoinfo: [{
              mime: "video/mp4", mediatype: "VIDEO",
              extmetadata: { LicenseShortName: { value: "Unknown" } },
              url: "https://upload.wikimedia.org/wikipedia/commons/a/a1/unknown.mp4"
            }]
          },
          {
            pageid: 104,
            title: "File:Unsafe media.mp4",
            videoinfo: [{
              mime: "video/mp4", mediatype: "VIDEO",
              extmetadata: {
                LicenseShortName: { value: "Public domain" },
                LicenseUrl: { value: "" }
              },
              url: "https://evil.example/unsafe.mp4"
            }]
          }
        ] }
      });
    }
  });
  const result = await adapter.search({ query: "open film", limit: 8 });
  assert.equal(requested.length, 2);
  assert.equal(requested[0].hostname, "commons.wikimedia.org");
  assert.equal(requested[0].searchParams.get("srnamespace"), "6");
  assert.equal(requested[1].searchParams.get("prop"), "videoinfo");
  assert.equal(result.items.length, 1);
  const item = result.items[0];
  assert.equal(item.providerId, "wikimedia_commons");
  assert.equal(item.providerContentId, "101");
  assert.equal(item.title, "Open Film");
  assert.equal(item.creatorName, "Open Creator");
  assert.equal(item.canonicalUrl, "https://upload.wikimedia.org/wikipedia/commons/transcoded/a/a1/Open.webm/Open.webm.720p.h264.mp4");
  assert.equal(item.sourceUrl, "https://commons.wikimedia.org/wiki/File%3AOpen_film.mp4");
  assert.equal(item.license, "CC BY-SA 4.0");
  assert.equal(item.licenseUrl, "https://creativecommons.org/licenses/by-sa/4.0/");
  assert.equal(item.durationSeconds, 125);
  assert.equal(result.nextCursor, "20");
});

test("Wikimedia Commons adapter rejects invalid cursors, unsupported licences and unsafe media hosts", async () => {
  const adapter = createWikimediaCommonsDiscoveryAdapter({
    fetchImpl: async () => response({ query: { search: [] } })
  });
  await assert.rejects(
    adapter.search({ query: "public film", cursor: "-1" }),
    error => error.code === "invalid_discovery_cursor"
  );
  const result = await adapter.search({ query: "public film", cursor: "20" });
  assert.deepEqual(result.items, []);
  assert.equal(result.nextCursor, null);

  const unavailable = createWikimediaCommonsDiscoveryAdapter({
    fetchImpl: async () => response({}, false, 503)
  });
  await assert.rejects(
    unavailable.search({ query: "public film" }),
    error => error.code === "provider_search_failed" && error.status === 502
  );
});

test("global discovery keeps Wikimedia Commons results when other providers fail", async () => {
  const service = createGlobalDiscoveryService({
    adapters: [
      {
        providerId: "youtube",
        search: async () => { throw Object.assign(new Error("offline"), { code: "provider_search_failed" }); }
      },
      {
        providerId: "wikimedia_commons",
        search: async () => ({
          providerId: "wikimedia_commons",
          items: [{ contentId: "wikimedia_commons:open" }],
          nextCursor: null
        })
      }
    ]
  });
  const result = await service.search({ query: "public films", limit: 10 });
  assert.deepEqual(result.providerIds, ["wikimedia_commons"]);
  assert.deepEqual(result.items.map(item => item.contentId), ["wikimedia_commons:open"]);
  assert.deepEqual(result.providerErrors, [{ providerId: "youtube", code: "provider_search_failed" }]);
});


test("global discovery deduplicates cross-provider canonical URLs and preserves source attribution", async () => {
  const service = createGlobalDiscoveryService({
    adapters: [
      {
        providerId: "youtube",
        search: async () => ({
          providerId: "youtube",
          items: [
            {
              contentId: "youtube:abcdefghijk",
              providerContentId: "abcdefghijk",
              canonicalUrl: "https://www.youtube.com/watch?v=abcdefghijk&utm_source=feed#comments",
              title: "Same public film",
              creatorName: "Original creator",
              thumbnailUrl: "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg"
            },
            {
              contentId: "youtube:unrelated",
              canonicalUrl: "https://www.youtube.com/watch?v=lmnopqrstuv",
              title: "Same title, different video"
            }
          ],
          nextCursor: "yt-next"
        })
      },
      {
        providerId: "internet_archive",
        search: async () => ({
          providerId: "internet_archive",
          items: [
            {
              contentId: "internet_archive:archive-copy",
              providerContentId: "archive-copy",
              canonicalUrl: "https://www.youtube.com/watch?v=abcdefghijk&fbclid=tracking",
              title: "Same public film - archive listing",
              sourceUrl: "https://archive.org/details/archive-copy",
              license: "Public Domain",
              licenseUrl: "https://creativecommons.org/publicdomain/mark/1.0/"
            }
          ],
          nextCursor: null
        })
      }
    ]
  });
  const result = await service.search({ query: "same public film", limit: 10 });
  assert.equal(result.items.length, 2);
  const duplicate = result.items.find(item => item.canonicalUrl === "https://www.youtube.com/watch?v=abcdefghijk");
  assert.ok(duplicate);
  assert.deepEqual(duplicate.sourceProviders, ["youtube", "internet_archive"]);
  assert.equal(duplicate.license, "Public Domain");
  assert.equal(duplicate.sourceUrl, "https://archive.org/details/archive-copy");
  assert.deepEqual(duplicate.sourceRecords.map(item => item.providerId), ["youtube", "internet_archive"]);
  assert.equal(duplicate.sourceRecords[1].licenseUrl, "https://creativecommons.org/publicdomain/mark/1.0/");
});

test("global discovery rejects invalid provider result URLs without dropping valid provider results", async () => {
  const service = createGlobalDiscoveryService({
    adapters: [{
      providerId: "peertube",
      search: async () => ({
        providerId: "peertube",
        items: [
          { contentId: "unsafe", canonicalUrl: "http://127.0.0.1/private", title: "Unsafe" },
          { contentId: "private-ipv4", canonicalUrl: "https://192.168.1.20/private", title: "Private IPv4" },
          { contentId: "private-ipv6", canonicalUrl: "https://[::1]/private", title: "Private IPv6" },
          { contentId: "javascript", canonicalUrl: "javascript:alert(1)", title: "Invalid" },
          { contentId: "safe", canonicalUrl: "https://tube.example/videos/watch/123", title: "Safe" }
        ],
        nextCursor: null
      })
    }]
  });
  const result = await service.search({ query: "public videos", limit: 10 });
  assert.deepEqual(result.items.map(item => item.contentId), ["safe"]);
});

test("global discovery does not merge different URLs merely because titles match", async () => {
  const service = createGlobalDiscoveryService({
    adapters: [{
      providerId: "youtube",
      search: async () => ({
        providerId: "youtube",
        items: [
          { contentId: "one", canonicalUrl: "https://video.example/one", title: "Identical title" },
          { contentId: "two", canonicalUrl: "https://video.example/two", title: "Identical title" }
        ],
        nextCursor: null
      })
    }]
  });
  const result = await service.search({ query: "identical title", limit: 10 });
  assert.equal(result.items.length, 2);
  assert.deepEqual(result.items.map(item => item.sourceProviders), [["youtube"], ["youtube"]]);
});


test("source registry exposes declared capabilities and starts configured sources as available", () => {
  const service = createGlobalDiscoveryService({
    adapters: [
      {
        providerId: "youtube",
        capabilities: { search: true, pagination: true, video: true, live: true, shortsClassification: false },
        isConfigured: () => true,
        search: async () => ({ items: [], nextCursor: null })
      },
      {
        providerId: "archive_test",
        capabilities: { search: true, pagination: true, video: true, live: false },
        isConfigured: () => false,
        search: async () => ({ items: [], nextCursor: null })
      }
    ]
  });
  const sources = service.getSources();
  assert.equal(sources.length, 2);
  assert.deepEqual(sources[0].capabilities, {
    search: true, pagination: true, video: true, live: true, shortsClassification: false
  });
  assert.equal(sources[0].status, "unknown");
  assert.equal(sources[1].status, "unconfigured");
});

test("source health degrades after repeated failures and recovers after a successful search", async () => {
  let now = Date.parse("2026-12-08T00:00:00Z");
  let shouldFail = true;
  const service = createGlobalDiscoveryService({
    clock: () => now,
    adapters: [{
      providerId: "peertube",
      capabilities: { search: true, pagination: true, video: true, live: false },
      search: async () => {
        if (shouldFail) {
          const error = new Error("temporary provider outage");
          error.code = "provider_search_failed";
          throw error;
        }
        return { items: [], nextCursor: null };
      }
    }]
  });

  await assert.rejects(service.search({ query: "public videos" }));
  assert.equal(service.getSources()[0].status, "unstable");
  now += 1_000;
  await assert.rejects(service.search({ query: "public videos" }));
  let source = service.getSources()[0];
  assert.equal(source.status, "degraded");
  assert.equal(source.failureCount, 2);
  assert.equal(source.consecutiveFailures, 2);
  assert.equal(source.lastErrorCode, "provider_search_failed");

  shouldFail = false;
  now += 1_000;
  await service.search({ query: "public videos" });
  source = service.getSources()[0];
  assert.equal(source.status, "available");
  assert.equal(source.successCount, 1);
  assert.equal(source.consecutiveFailures, 0);
  assert.equal(source.lastErrorCode, null);
  assert.equal(source.lastSuccessAt, new Date(now).toISOString());
});

test("source registry rejects duplicate or malformed provider IDs", () => {
  const adapter = { providerId: "youtube", search: async () => ({ items: [], nextCursor: null }) };
  assert.throws(() => createGlobalDiscoveryService({ adapters: [adapter, adapter] }), /unique provider IDs/);
  assert.throws(() => createGlobalDiscoveryService({
    adapters: [{ providerId: "Bad Provider", search: async () => ({ items: [] }) }]
  }), /unique provider IDs/);
});


function createMemoryDiscoveryDb({ failCommit = false } = {}) {
  const documents = new Map();
  const writes = [];
  function makeRef(path) {
    return {
      path,
      collection(name) {
        return { doc: id => makeRef(path + "/" + name + "/" + id) };
      }
    };
  }
  return {
    documents,
    writes,
    collection(name) {
      return { doc: id => makeRef(name + "/" + id) };
    },
    async runTransaction(callback) {
      return callback({
        async get() { return { exists: false, data: () => ({}) }; },
        set() {}
      });
    },
    batch() {
      const pending = [];
      return {
        set(ref, value, options) { pending.push({ path: ref.path, value, options }); },
        async commit() {
          if (failCommit) throw new Error("simulated Firestore outage");
          for (const write of pending) {
            writes.push(write);
            documents.set(write.path, {
              ...(write.options?.merge ? documents.get(write.path) || {} : {}),
              ...write.value
            });
          }
        }
      };
    }
  };
}

test("global discovery persists one canonical record with separate provider source records", async () => {
  const db = createMemoryDiscoveryDb();
  const service = createGlobalDiscoveryService({
    db,
    adapters: [
      {
        providerId: "youtube",
        search: async () => ({
          items: [{
            contentId: "youtube:abcdefghijk",
            providerContentId: "abcdefghijk",
            canonicalUrl: "https://video.example/watch/123?utm_source=search#player",
            title: "Public film",
            contentType: "video",
            sourceRecords: [{
              providerId: "youtube",
              providerContentId: "abcdefghijk",
              sourceUrl: "https://video.example/watch/123",
              license: null
            }]
          }],
          nextCursor: null
        })
      },
      {
        providerId: "peertube",
        search: async () => ({
          items: [{
            contentId: "peertube:copy",
            providerContentId: "tube.example:uuid",
            canonicalUrl: "https://video.example/watch/123",
            title: "Public film mirror",
            sourceRecords: [{
              providerId: "peertube",
              providerContentId: "tube.example:uuid",
              sourceUrl: "https://tube.example/videos/watch/uuid",
              license: "CC BY",
              licenseUrl: "https://creativecommons.org/licenses/by/4.0/"
            }]
          }],
          nextCursor: null
        })
      }
    ]
  });
  const result = await service.search({ uid: "test-user", query: "public film", limit: 10 });
  assert.equal(result.items.length, 1);
  assert.deepEqual(result.indexing, { status: "stored", indexedCount: 1 });
  const contentWrites = db.writes.filter(write => write.path.startsWith("globalDiscoveryContent/") && write.path.split("/").length === 2);
  const sourceWrites = db.writes.filter(write => write.path.includes("/sources/"));
  assert.equal(contentWrites.length, 1);
  assert.equal(sourceWrites.length, 2);
  assert.equal(contentWrites[0].value.canonicalUrl, "https://video.example/watch/123");
  assert.deepEqual(contentWrites[0].value.searchTokens, ["public", "film"]);
  assert.equal(sourceWrites.map(write => write.value.providerId).sort().join(","), "peertube,youtube");
  assert.equal(sourceWrites.find(write => write.value.providerId === "peertube").value.license, "CC BY");
});

test("global discovery returns search results when canonical indexing fails", async () => {
  const db = createMemoryDiscoveryDb({ failCommit: true });
  const service = createGlobalDiscoveryService({
    db,
    adapters: [{
      providerId: "internet_archive",
      search: async () => ({
        items: [{
          contentId: "internet_archive:film",
          canonicalUrl: "https://archive.org/details/film",
          title: "Public film"
        }],
        nextCursor: null
      })
    }]
  });
  const result = await service.search({ query: "public film", limit: 10 });
  assert.equal(result.items.length, 1);
  assert.deepEqual(result.indexing, { status: "unavailable", indexedCount: 0 });
});


test("global discovery retrieves ranked cached candidates with a strict query bound", async () => {
  let whereField;
  let whereOperator;
  let whereTokens;
  let candidateLimit;
  const indexedDocs = [
    {
      id: "less-relevant",
      data: () => ({
        canonicalUrl: "https://archive.example/film-2",
        title: "Film about public transport",
        description: "A documentary",
        searchTokens: ["film", "public", "transport"],
        contentType: "video"
      })
    },
    {
      id: "exact",
      data: () => ({
        canonicalUrl: "https://archive.example/public-film",
        title: "Public Film",
        description: "A documentary",
        searchTokens: ["public", "film", "documentary"],
        contentType: "video"
      })
    }
  ];
  const db = {
    collection(name) {
      assert.equal(name, "globalDiscoveryContent");
      return {
        where(field, operator, tokens) {
          whereField = field;
          whereOperator = operator;
          whereTokens = tokens;
          return {
            limit(value) {
              candidateLimit = value;
              return {
                async get() { return { docs: indexedDocs }; }
              };
            }
          };
        },
        doc() {
          return {
            collection(name) {
              assert.equal(name, "sources");
              return {
                limit(value) {
                  assert.equal(value, 8);
                  return { async get() { return { docs: [] }; } };
                }
              };
            }
          };
        }
      };
    }
  };
  const service = createGlobalDiscoveryService({ db, adapters: [] });
  const result = await service.search({ query: "public film", limit: 10 });
  assert.equal(whereField, "searchTokens");
  assert.equal(whereOperator, "array-contains-any");
  assert.deepEqual(whereTokens, ["public", "film"]);
  assert.equal(candidateLimit, 80);
  assert.equal(result.providerId, "index");
  assert.deepEqual(result.items.map(item => item.title), ["Public Film", "Film about public transport"]);
  assert.equal(result.index.returnedCount, 2);
});

test("global discovery does not re-query the canonical index on continuation pages", async () => {
  let indexQueries = 0;
  const db = {
    collection() {
      return {
        where() {
          indexQueries += 1;
          return { limit() { return { async get() { return { docs: [] }; } }; } };
        }
      };
    }
  };
  const service = createGlobalDiscoveryService({
    db,
    adapters: [{
      providerId: "archive_test",
      search: async () => ({ items: [], nextCursor: null })
    }]
  });
  await service.search({ query: "public film", cursor: "opaque-cursor", limit: 10 });
  assert.equal(indexQueries, 0);
});


test("canonical index upserts do not erase stronger metadata with empty provider fields", async () => {
  const db = createMemoryDiscoveryDb();
  let weakMetadata = false;
  const service = createGlobalDiscoveryService({
    db,
    adapters: [{
      providerId: "archive_test",
      search: async () => ({
        items: [{
          contentId: "archive_test:one",
          canonicalUrl: "https://archive.example/film",
          title: weakMetadata ? "" : "Known film title",
          description: weakMetadata ? "" : "Useful description",
          creatorName: weakMetadata ? "" : "Known creator"
        }],
        nextCursor: null
      })
    }]
  });
  await service.search({ query: "known film", limit: 10 });
  const contentPath = db.writes.find(write =>
    write.path.startsWith("globalDiscoveryContent/") && write.path.split("/").length === 2
  ).path;
  weakMetadata = true;
  await service.search({ query: "known film", limit: 10 });
  const stored = db.documents.get(contentPath);
  assert.equal(stored.title, "Known film title");
  assert.equal(stored.description, "Useful description");
  assert.equal(stored.creatorName, "Known creator");
});


test("canonical index tracks source observations without deleting sources not seen on a later search", async () => {
  const db = createMemoryDiscoveryDb();
  let providerId = "youtube";
  const service = createGlobalDiscoveryService({
    db,
    clock: () => Date.parse("2026-12-08T03:00:00Z"),
    adapters: [{
      providerId: "youtube",
      search: async () => ({
        items: [{
          contentId: providerId + ":same",
          canonicalUrl: "https://archive.example/shared-film",
          title: "Shared film",
          sourceRecords: [{
            providerId,
            providerContentId: providerId + "-id",
            sourceUrl: "https://archive.example/shared-film"
          }]
        }],
        nextCursor: null
      })
    }]
  });

  await service.search({ uid: "test-user", query: "shared film", limit: 10 });
  const sourcePathsAfterFirst = db.writes
    .filter(write => write.path.includes("/sources/"))
    .map(write => write.path);
  assert.equal(sourcePathsAfterFirst.length, 1);
  const sourceRecord = db.documents.get(sourcePathsAfterFirst[0]);
  assert.equal(sourceRecord.observationState, "observed");
  assert.equal(sourceRecord.lastSeenAt.toISOString(), "2026-12-08T03:00:00.000Z");

  // A later observation from another provider adds a separate source record;
  // it must not delete or overwrite the first provider's identity.
  const secondService = createGlobalDiscoveryService({
    db,
    clock: () => Date.parse("2026-12-08T03:05:00Z"),
    adapters: [{
      providerId: "peertube",
      search: async () => ({
        items: [{
          contentId: "peertube:shared",
          canonicalUrl: "https://archive.example/shared-film",
          title: "Shared film",
          sourceRecords: [{
            providerId: "peertube",
            providerContentId: "peertube-id",
            sourceUrl: "https://tube.example/videos/watch/shared"
          }]
        }],
        nextCursor: null
      })
    }]
  });
  await secondService.search({ query: "shared film", limit: 10 });
  const sourceWrites = db.writes.filter(write => write.path.includes("/sources/"));
  assert.equal(sourceWrites.length, 2);
  assert.deepEqual(
    sourceWrites.map(write => write.value.providerId).sort(),
    ["peertube", "youtube"]
  );
  assert.equal(
    db.documents.get(sourcePathsAfterFirst[0]).lastSeenAt.toISOString(),
    "2026-12-08T03:00:00.000Z"
  );
});

test("cached live entries expire quickly and old video availability becomes unknown", async () => {
  const now = Date.parse("2026-12-08T04:00:00Z");
  const observedRecently = new Date(now - 5 * 60 * 1000);
  const observedLongAgo = new Date(now - 45 * 24 * 60 * 60 * 1000);
  const indexedDocs = [
    {
      id: "stale-live",
      data: () => ({
        canonicalUrl: "https://video.example/live",
        title: "Live event",
        searchTokens: ["live", "event"],
        contentType: "live",
        liveState: "live",
        lastObservedAt: observedLongAgo,
        availabilityState: "available"
      })
    },
    {
      id: "stale-video",
      data: () => ({
        canonicalUrl: "https://video.example/old-film",
        title: "Old film",
        searchTokens: ["old", "film"],
        contentType: "video",
        liveState: "none",
        lastObservedAt: observedLongAgo,
        availabilityState: "available"
      })
    },
    {
      id: "legacy-video",
      data: () => ({
        canonicalUrl: "https://video.example/legacy-film",
        title: "Legacy video",
        searchTokens: ["legacy", "video"],
        contentType: "video",
        liveState: "none",
        availabilityState: "available"
      })
    },
    {
      id: "fresh-live",
      data: () => ({
        canonicalUrl: "https://video.example/current-live",
        title: "Current live event",
        searchTokens: ["current", "live", "event"],
        contentType: "live",
        liveState: "live",
        lastObservedAt: observedRecently,
        availabilityState: "unknown"
      })
    }
  ];
  const db = {
    collection(name) {
      assert.equal(name, "globalDiscoveryContent");
      return {
        where() {
          return { limit() { return { async get() { return { docs: indexedDocs }; } }; } };
        },
        doc(id) {
          return {
            collection(name) {
              assert.equal(name, "sources");
              return {
                limit() {
                  return { async get() {
                    return { docs: [{
                      data: () => ({
                        providerId: "archive_test",
                        sourceUrl: "https://source.example/item",
                        lastSeenAt: observedRecently
                      })
                    }] };
                  } };
                }
              };
            }
          };
        }
      };
    }
  };
  const service = createGlobalDiscoveryService({ db, clock: () => now, adapters: [] });
  const result = await service.search({ query: "live event", limit: 10 });
  assert.deepEqual(result.items.map(item => item.contentId), [
    "index:fresh-live", "index:stale-video", "index:legacy-video"
  ]);
  const staleVideo = result.items.find(item => item.contentId === "index:stale-video");
  assert.equal(staleVideo.availabilityState, "unknown");
  assert.equal(staleVideo.lastObservedAt, observedLongAgo.toISOString());
  assert.equal(result.items.find(item => item.contentId === "index:legacy-video").availabilityState, "unknown");
  assert.equal(result.items.some(item => item.contentId === "index:stale-live"), false);
  assert.equal(result.items[0].sourceRecords[0].lastSeenAt, observedRecently.toISOString());
});
