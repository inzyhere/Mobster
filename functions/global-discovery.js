const { createHash } = require("node:crypto");
const { isIP } = require("node:net");

const YOUTUBE_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search";

function discoveryError(code, message, status = 400) {
  const error = new Error(message);
  error.code = code;
  error.status = status;
  return error;
}

function normalizeSearchRequest({ query, cursor = null, limit = 20, regionCode, language }) {
  if (typeof query !== "string") {
    throw discoveryError("invalid_discovery_query", "Enter a video search query.");
  }
  const normalizedQuery = query.trim().replace(/\s+/g, " ");
  if (normalizedQuery.length < 2 || normalizedQuery.length > 200) {
    throw discoveryError("invalid_discovery_query", "Video search must contain 2–200 characters.");
  }
  if (!Number.isInteger(limit) || limit < 1 || limit > 20) {
    throw discoveryError("invalid_discovery_limit", "Video search page size must be between 1 and 20.");
  }
  if (cursor !== null && (typeof cursor !== "string" || !cursor.trim() || cursor.length > 500)) {
    throw discoveryError("invalid_discovery_cursor", "The video search cursor is invalid.");
  }
  const normalizedRegion = regionCode === undefined ? undefined : String(regionCode).toUpperCase();
  if (normalizedRegion !== undefined && !/^[A-Z]{2}$/.test(normalizedRegion)) {
    throw discoveryError("invalid_discovery_region", "Region must be a two-letter country code.");
  }
  const normalizedLanguage = language === undefined ? undefined : String(language).toLowerCase();
  if (normalizedLanguage !== undefined && !/^[a-z]{2,3}(?:-[a-z]{2})?$/.test(normalizedLanguage)) {
    throw discoveryError("invalid_discovery_language", "Language code is invalid.");
  }
  return {
    query: normalizedQuery,
    cursor: cursor || null,
    limit,
    regionCode: normalizedRegion,
    language: normalizedLanguage
  };
}

function safeThumbnail(value) {
  if (typeof value !== "string") return "";
  try {
    const url = new URL(value);
    return url.protocol === "https:" && url.hostname === "i.ytimg.com" ? url.toString() : "";
  } catch (_) {
    return "";
  }
}

/**
 * First allowlisted global-discovery adapter. This uses YouTube's supported
 * Data API, not page scraping or undocumented endpoints. It returns transient
 * search results; durable canonical indexing is a separate ingestion stage.
 */
function createYouTubeDiscoveryAdapter({
  apiKey = process.env.YOUTUBE_DATA_API_KEY,
  fetchImpl = globalThis.fetch,
  timeoutMs = 5_000
} = {}) {
  function readApiKey() {
    try {
      const value = typeof apiKey === "function" ? apiKey() : apiKey;
      return typeof value === "string" ? value.trim() : "";
    } catch (_) {
      return "";
    }
  }

  return {
    providerId: "youtube",
    capabilities: { search: true, pagination: true, video: true, live: true, shortsClassification: false },
    isConfigured() {
      return Boolean(readApiKey());
    },
    async search(input) {
      const request = normalizeSearchRequest(input);
      const credential = readApiKey();
      if (!credential) {
        throw discoveryError("discovery_unavailable", "Video discovery is not configured yet.", 503);
      }
      if (typeof fetchImpl !== "function") {
        throw discoveryError("discovery_unavailable", "Video discovery is temporarily unavailable.", 503);
      }

      const url = new URL(YOUTUBE_SEARCH_URL);
      url.searchParams.set("part", "snippet");
      url.searchParams.set("type", "video");
      url.searchParams.set("q", request.query);
      url.searchParams.set("maxResults", String(request.limit));
      url.searchParams.set("safeSearch", "moderate");
      url.searchParams.set("key", credential);
      if (request.cursor) url.searchParams.set("pageToken", request.cursor);
      if (request.regionCode) url.searchParams.set("regionCode", request.regionCode);
      if (request.language) url.searchParams.set("relevanceLanguage", request.language);

      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), timeoutMs);
      try {
        const response = await fetchImpl(url, {
          method: "GET",
          headers: { Accept: "application/json" },
          signal: controller.signal
        });
        if (!response.ok) {
          const status = response.status === 403 ? 503 : 502;
          throw discoveryError("provider_search_failed", "YouTube video search is temporarily unavailable.", status);
        }
        const payload = await response.json();
        if (!payload || !Array.isArray(payload.items)) {
          throw discoveryError("invalid_provider_response", "The video provider returned an invalid response.", 502);
        }
        const items = payload.items.flatMap(item => {
          const id = item && item.id && item.id.videoId;
          const snippet = item && item.snippet;
          if (typeof id !== "string" || !/^[A-Za-z0-9_-]{11}$/.test(id) || !snippet) return [];
          const liveState = ["live", "upcoming"].includes(snippet.liveBroadcastContent)
            ? snippet.liveBroadcastContent : "none";
          return [{
            contentId: "youtube:" + id,
            providerId: "youtube",
            providerContentId: id,
            canonicalUrl: "https://www.youtube.com/watch?v=" + id,
            title: typeof snippet.title === "string" ? snippet.title.slice(0, 300) : "",
            description: typeof snippet.description === "string" ? snippet.description.slice(0, 1_000) : "",
            creatorName: typeof snippet.channelTitle === "string" ? snippet.channelTitle.slice(0, 160) : "",
            creatorId: typeof snippet.channelId === "string" ? snippet.channelId.slice(0, 128) : "",
            thumbnailUrl: safeThumbnail(snippet.thumbnails?.high?.url || snippet.thumbnails?.medium?.url || snippet.thumbnails?.default?.url),
            publishedAt: typeof snippet.publishedAt === "string" ? snippet.publishedAt : null,
            // Search results do not expose enough metadata to distinguish Shorts from long-form videos.
            contentType: liveState === "live" || liveState === "upcoming" ? "live" : "video",
            liveState,
            availabilityState: "unknown"
          }];
        });
        return {
          providerId: "youtube",
          items,
          nextCursor: typeof payload.nextPageToken === "string" ? payload.nextPageToken : null
        };
      } catch (error) {
        if (error && error.code) throw error;
        throw discoveryError(
          "provider_search_failed",
          "Video search could not reach the provider. Try again shortly.",
          502
        );
      } finally {
        clearTimeout(timeout);
      }
    }
  };
}

/**
 * Public Internet Archive moving-image catalogue. No paid credential required.
 */
function createInternetArchiveDiscoveryAdapter({ fetchImpl = globalThis.fetch, timeoutMs = 7_000 } = {}) {
  return {
    providerId: "internet_archive",
    capabilities: { search: true, pagination: true, video: true, live: false, shortsClassification: false },
    isConfigured() { return typeof fetchImpl === "function"; },
    async search(input) {
      const request = normalizeSearchRequest(input);
      const page = request.cursor ? Number(request.cursor) : 1;
      if (!Number.isSafeInteger(page) || page < 1 || page > 10_000) {
        throw discoveryError("invalid_discovery_cursor", "The Internet Archive search cursor is invalid.");
      }
      const url = new URL("https://archive.org/advancedsearch.php");
      const escaped = request.query.replace(/[+\-&|!(){}[\]^"~*?:\\]/g, "\\$&");
      url.searchParams.set("q", "mediatype:movies AND (" + escaped + ")");
      for (const field of ["identifier", "title", "description", "creator", "date"]) {
        url.searchParams.append("fl[]", field);
      }
      url.searchParams.set("rows", String(request.limit));
      url.searchParams.set("page", String(page));
      url.searchParams.set("output", "json");
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), timeoutMs);
      try {
        const response = await fetchImpl(url, {
          method: "GET", headers: { Accept: "application/json" }, signal: controller.signal
        });
        if (!response.ok) throw discoveryError("provider_search_failed", "Internet Archive search is temporarily unavailable.", 502);
        const payload = await response.json();
        const docs = payload?.response?.docs;
        if (!Array.isArray(docs)) throw discoveryError("invalid_provider_response", "Internet Archive returned an invalid response.", 502);
        const items = docs.flatMap(doc => {
          const identifier = typeof doc?.identifier === "string" ? doc.identifier : "";
          if (!/^[A-Za-z0-9._-]{1,160}$/.test(identifier)) return [];
          const creator = Array.isArray(doc.creator) ? doc.creator.join(", ") : doc.creator;
          return [{
            contentId: "internet_archive:" + identifier,
            providerId: "internet_archive",
            providerContentId: identifier,
            canonicalUrl: "https://archive.org/details/" + encodeURIComponent(identifier),
            title: typeof doc.title === "string" ? doc.title.slice(0, 300) : identifier,
            description: typeof doc.description === "string" ? doc.description.slice(0, 1_000) : "",
            creatorName: typeof creator === "string" ? creator.slice(0, 160) : "",
            creatorId: "",
            thumbnailUrl: "https://archive.org/services/img/" + encodeURIComponent(identifier),
            publishedAt: typeof doc.date === "string" ? doc.date : null,
            contentType: "video", liveState: "none", availabilityState: "unknown"
          }];
        });
        const total = Number(payload?.response?.numFound || 0);
        return { providerId: "internet_archive", items, nextCursor: page * request.limit < total ? String(page + 1) : null };
      } catch (error) {
        if (error && error.code) throw error;
        throw discoveryError("provider_search_failed", "Internet Archive search could not reach the provider.", 502);
      } finally {
        clearTimeout(timeout);
      }
    }
  };
}


/**
 * Federated PeerTube search through Sepia Search. Only explicitly public
 * records with a reusable licence are eligible for this discovery surface.
 */
function createPeerTubeDiscoveryAdapter({ fetchImpl = globalThis.fetch, timeoutMs = 5_000 } = {}) {
  function safePublicHttpsUrl(value) {
    if (typeof value !== "string" || !value.trim()) return "";
    try {
      const url = new URL(value);
      const host = url.hostname.toLowerCase();
      if (url.protocol !== "https:" || !host || url.username || url.password ||
          (url.port && url.port !== "443") ||
          host === "localhost" || host.endsWith(".localhost") ||
          host.endsWith(".local") || host.endsWith(".internal") ||
          host.endsWith(".test") || host.endsWith(".invalid")) return "";
      return url.toString();
    } catch (_) {
      return "";
    }
  }

  function safeCreativeCommonsLicenseUrl(value) {
    const safe = safePublicHttpsUrl(value);
    if (!safe) return "";
    try { return new URL(safe).hostname.toLowerCase() === "creativecommons.org" ? safe : ""; }
    catch (_) { return ""; }
  }

  function reusableLicense(label) {
    const normalized = String(label || "").trim().toLowerCase()
      .replace(/[-_]/g, " ").replace(/\s+/g, " ");
    if (!normalized || normalized.includes("non commercial") ||
        normalized.includes("noncommercial")) return false;
    return normalized.includes("attribution") ||
      normalized.includes("public domain") ||
      ["cc0", "cc zero", "creative commons zero"].includes(normalized);
  }

  return {
    providerId: "peertube",
    capabilities: { search: true, pagination: true, video: true, live: false, shortsClassification: false },
    isConfigured() { return typeof fetchImpl === "function"; },
    async search(input) {
      const request = normalizeSearchRequest(input);
      const offset = request.cursor ? Number(request.cursor) : 0;
      if (!Number.isSafeInteger(offset) || offset < 0 || offset > 1_000_000) {
        throw discoveryError("invalid_discovery_cursor", "The PeerTube search cursor is invalid.");
      }
      const url = new URL("https://sepiasearch.org/api/v1/search/videos");
      url.searchParams.set("search", request.query);
      url.searchParams.set("start", String(offset));
      url.searchParams.set("count", String(Math.min(30, request.limit)));
      url.searchParams.set("sort", "-match");
      url.searchParams.set("nsfw", "false");
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), timeoutMs);
      try {
        const response = await fetchImpl(url, {
          method: "GET",
          headers: {
            Accept: "application/json",
            "User-Agent": "Mobster/1.0 (federated public video discovery)"
          },
          signal: controller.signal
        });
        if (!response.ok) {
          throw discoveryError("provider_search_failed", "PeerTube search is temporarily unavailable.", 502);
        }
        const payload = await response.json();
        if (!payload || !Array.isArray(payload.data)) {
          throw discoveryError("invalid_provider_response", "PeerTube returned an invalid response.", 502);
        }
        const seen = new Set();
        const items = payload.data.flatMap(item => {
          if (!item || typeof item !== "object") return [];
          const privacy = item.privacy;
          const isPublic = privacy && typeof privacy === "object"
            ? privacy.id === 1 || String(privacy.label || "").trim().toLowerCase() === "public"
            : privacy === 1;
          if (!isPublic) return [];
          const license = item.licence || item.license || {};
          const licenseLabel = typeof license === "string"
            ? license : String(license.label || "");
          if (!reusableLicense(licenseLabel)) return [];
          const pageUrl = safePublicHttpsUrl(item.url);
          if (!pageUrl || seen.has(pageUrl)) return [];
          seen.add(pageUrl);
          const account = item.account && typeof item.account === "object" ? item.account : {};
          const channel = item.channel && typeof item.channel === "object" ? item.channel : {};
          const thumbnailValue = item.thumbnailUrl || item.thumbnail ||
            (typeof item.thumbnailPath === "string" && item.thumbnailPath.startsWith("/")
              ? new URL(item.thumbnailPath, pageUrl).toString()
              : typeof item.previewPath === "string" && item.previewPath.startsWith("/")
                ? new URL(item.previewPath, pageUrl).toString() : "");
          const thumbnailUrl = safePublicHttpsUrl(thumbnailValue);
          const liveStatus = String(item.liveStatus || item.live_status || "").trim().toLowerCase();
          const isLive = item.isLive === true || item.is_live === true || liveStatus === "is_live";
          const uuid = typeof item.uuid === "string" ? item.uuid.slice(0, 160) : "";
          const instanceHost = new URL(pageUrl).hostname.toLowerCase();
          const providerContentId = (instanceHost + ":" + (uuid || pageUrl)).slice(0, 320);
          const duration = Number(item.duration);
          return [{
            contentId: "peertube:" + createHash("sha256").update(providerContentId).digest("hex"),
            providerId: "peertube",
            providerContentId,
            canonicalUrl: pageUrl,
            title: String(item.name || item.title || "PeerTube video").slice(0, 300),
            description: String(item.description || "").slice(0, 1_000),
            creatorName: String(account.displayName || account.name ||
              channel.displayName || channel.name || "").slice(0, 160),
            creatorId: String(account.id || channel.id || "").slice(0, 128),
            thumbnailUrl,
            publishedAt: typeof item.publishedAt === "string" ? item.publishedAt :
              typeof item.createdAt === "string" ? item.createdAt : null,
            contentType: isLive ? "live" : "video",
            liveState: isLive ? "live" : "none",
            availabilityState: "unknown",
            durationSeconds: Number.isFinite(duration) && duration >= 0 ? Math.floor(duration) : null,
            license: licenseLabel.slice(0, 120),
            licenseUrl: safeCreativeCommonsLicenseUrl(license.url || item.licenseUrl || item.licenceUrl),
            language: String(item.language?.id || "").slice(0, 16)
          }];
        });
        const hasMore = payload.total !== undefined
          ? offset + request.limit < Number(payload.total)
          : payload.data.length >= request.limit;
        return {
          providerId: "peertube",
          items,
          nextCursor: hasMore ? String(offset + request.limit) : null
        };
      } catch (error) {
        if (error && error.code) throw error;
        throw discoveryError("provider_search_failed", "PeerTube search could not reach the public index.", 502);
      } finally {
        clearTimeout(timeout);
      }
    }
  };
}


/**
 * Wikimedia Commons discovery adapter. Searches file namespace entries,
 * resolves videoinfo derivatives, and only surfaces explicitly reusable
 * public-domain / Creative Commons records.
 */
function createWikimediaCommonsDiscoveryAdapter({ fetchImpl = globalThis.fetch, timeoutMs = 7_000 } = {}) {
  function safeCommonsUrl(value) {
    if (typeof value !== "string" || !value.trim()) return "";
    try {
      const url = new URL(value);
      if (url.protocol !== "https:" ||
          !["upload.wikimedia.org", "commons.wikimedia.org"].includes(url.hostname.toLowerCase()) ||
          url.username || url.password || (url.port && url.port !== "443")) return "";
      return url.toString();
    } catch (_) {
      return "";
    }
  }

  function allowedLicense(shortName, licenseUrl) {
    const short = String(shortName || "").trim().toLowerCase();
    if (!licenseUrl) return short.includes("public domain");
    try {
      const url = new URL(licenseUrl);
      if (url.protocol !== "https:" || url.hostname.toLowerCase() !== "creativecommons.org" ||
          url.username || url.password || (url.port && url.port !== "443")) return false;
      const path = url.pathname.toLowerCase().replace(/\/+$/, "") + "/";
      if (path.startsWith("/publicdomain/") || path.startsWith("/zero/")) return true;
      if (path.startsWith("/licenses/by/") || path.startsWith("/licenses/by-sa/")) {
        return !short.includes("non commercial") && !short.includes("noncommercial") &&
          !/\bnc\b/.test(short);
      }
      return false;
    } catch (_) {
      return false;
    }
  }

  function plainText(value, maxLength) {
    return String(value || "").replace(/<[^>]*>/g, " ")
      .replace(/&nbsp;/gi, " ").replace(/&amp;/gi, "&")
      .replace(/&quot;/gi, '"').replace(/&#39;|&apos;/gi, "'")
      .replace(/\s+/g, " ").trim().slice(0, maxLength);
  }

  function metadataValue(metadata, key) {
    const value = metadata && metadata[key];
    return value && typeof value === "object" ? value.value : value;
  }

  return {
    providerId: "wikimedia_commons",
    capabilities: { search: true, pagination: true, video: true, live: false, shortsClassification: false },
    isConfigured() { return typeof fetchImpl === "function"; },
    async search(input) {
      const request = normalizeSearchRequest(input);
      const offset = request.cursor ? Number(request.cursor) : 0;
      if (!Number.isSafeInteger(offset) || offset < 0 || offset > 1_000_000) {
        throw discoveryError("invalid_discovery_cursor", "The Wikimedia Commons search cursor is invalid.");
      }
      const searchUrl = new URL("https://commons.wikimedia.org/w/api.php");
      searchUrl.search = new URLSearchParams({
        action: "query",
        list: "search",
        srsearch: request.query,
        srnamespace: "6",
        srlimit: String(Math.min(50, Math.max(request.limit * 3, request.limit))),
        sroffset: String(offset),
        srprop: "timestamp",
        format: "json",
        formatversion: "2"
      }).toString();

      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), timeoutMs);
      try {
        const headers = {
          Accept: "application/json",
          "User-Agent": "Mobster/1.0 (public video discovery; https://github.com/inzyhere/UniversalVideoExtractor)"
        };
        const searchResponse = await fetchImpl(searchUrl, { method: "GET", headers, signal: controller.signal });
        if (!searchResponse.ok) {
          throw discoveryError("provider_search_failed", "Wikimedia Commons search is temporarily unavailable.", 502);
        }
        const searchPayload = await searchResponse.json();
        const searchRows = searchPayload?.query?.search;
        if (!Array.isArray(searchRows)) {
          throw discoveryError("invalid_provider_response", "Wikimedia Commons returned an invalid search response.", 502);
        }
        const candidates = [];
        const timestamps = new Map();
        for (const row of searchRows) {
          const title = typeof row?.title === "string" ? row.title.trim() : "";
          if (!title.startsWith("File:") || timestamps.has(title)) continue;
          timestamps.set(title, typeof row.timestamp === "string" ? row.timestamp : null);
          candidates.push(title);
        }
        if (!candidates.length) {
          const nextOffset = Number(searchPayload?.continue?.sroffset);
          return {
            providerId: "wikimedia_commons",
            items: [],
            nextCursor: Number.isSafeInteger(nextOffset) && nextOffset > offset ? String(nextOffset) : null
          };
        }

        const infoUrl = new URL("https://commons.wikimedia.org/w/api.php");
        infoUrl.search = new URLSearchParams({
          action: "query",
          prop: "videoinfo",
          titles: candidates.slice(0, 50).join("|"),
          viprop: "url|size|mime|mediatype|extmetadata|derivatives|thumburls",
          viextmetadatalanguage: "en",
          viextmetadatafilter: "LicenseShortName|LicenseUrl|Artist|ImageDescription|ObjectName",
          viurlwidth: "640",
          format: "json",
          formatversion: "2"
        }).toString();
        const infoResponse = await fetchImpl(infoUrl, { method: "GET", headers, signal: controller.signal });
        if (!infoResponse.ok) {
          throw discoveryError("provider_search_failed", "Wikimedia Commons video details are temporarily unavailable.", 502);
        }
        const infoPayload = await infoResponse.json();
        let pages = infoPayload?.query?.pages;
        if (pages && !Array.isArray(pages) && typeof pages === "object") pages = Object.values(pages);
        if (!Array.isArray(pages)) {
          throw discoveryError("invalid_provider_response", "Wikimedia Commons returned invalid video details.", 502);
        }

        const extensionRank = { ".mp4": 0, ".m4v": 0, ".mov": 1, ".webm": 2, ".m3u8": 4, ".mpd": 4 };
        const items = [];
        const seen = new Set();
        for (const page of pages) {
          if (!page || typeof page !== "object") continue;
          const title = typeof page.title === "string" ? page.title : "";
          const info = Array.isArray(page.videoinfo) ? page.videoinfo[0] : null;
          if (!info || typeof info !== "object") continue;
          const mime = String(info.mime || "").toLowerCase();
          const mediaType = String(info.mediatype || "").toUpperCase();
          if (!mime.startsWith("video/") && mediaType !== "VIDEO") continue;

          const derivatives = Array.isArray(info.derivatives) ? info.derivatives : [];
          const mediaCandidates = [];
          for (const derivative of derivatives) {
            if (!derivative || typeof derivative !== "object") continue;
            const mediaUrl = safeCommonsUrl(derivative.src);
            if (!mediaUrl) continue;
            const derivativeType = String(derivative.type || "").toLowerCase();
            const extension = new URL(mediaUrl).pathname.toLowerCase().match(/\.[a-z0-9]+$/)?.[0] || "";
            if (extensionRank[extension] === undefined ||
                !(derivativeType.startsWith("video/") ||
                  ["application/dash+xml", "application/vnd.apple.mpegurl", "application/x-mpegurl"].includes(derivativeType))) continue;
            const height = Number(derivative.height) || 0;
            const bandwidth = Number(derivative.bandwidth) || 0;
            const codecText = (derivativeType + " " + String(derivative.transcodekey || "")).toLowerCase();
            const codecRank = /avc|h264/.test(codecText) ? 0 : /mpeg4|mp4v/.test(codecText) ? 1 :
              /vp9|vp8/.test(codecText) ? 3 : 2;
            mediaCandidates.push({
              url: mediaUrl, type: derivativeType,
              height, width: Number(derivative.width) || 0, bandwidth,
              rank: [extension === ".m3u8" || extension === ".mpd" ? 1 : 0,
                height > 1080 ? 1 : 0, codecRank, -height, -bandwidth]
            });
          }
          const originalUrl = safeCommonsUrl(info.url);
          if (originalUrl && mime.startsWith("video/")) {
            const extension = new URL(originalUrl).pathname.toLowerCase().match(/\.[a-z0-9]+$/)?.[0] || "";
            if (extensionRank[extension] !== undefined) {
              mediaCandidates.push({ url: originalUrl, type: mime, height: 0, width: 0, bandwidth: 0,
                rank: [0, 0, 2, 0, 0] });
            }
          }
          mediaCandidates.sort((a, b) => {
            for (let index = 0; index < a.rank.length; index += 1) {
              if (a.rank[index] !== b.rank[index]) return a.rank[index] - b.rank[index];
            }
            return a.url.localeCompare(b.url);
          });
          const selected = mediaCandidates[0];
          if (!selected) continue;

          const metadata = info.extmetadata && typeof info.extmetadata === "object" ? info.extmetadata : {};
          const license = plainText(metadataValue(metadata, "LicenseShortName"), 100);
          const rawLicenseUrl = String(metadataValue(metadata, "LicenseUrl") || "").trim();
          if (!allowedLicense(license, rawLicenseUrl)) continue;
          let licenseUrl = "";
          try {
            const parsedLicense = new URL(rawLicenseUrl);
            if (parsedLicense.protocol === "https:" &&
                parsedLicense.hostname.toLowerCase() === "creativecommons.org" &&
                !parsedLicense.username && !parsedLicense.password &&
                (!parsedLicense.port || parsedLicense.port === "443")) licenseUrl = parsedLicense.toString();
          } catch (_) {}
          const pageId = String(page.pageid || title).slice(0, 200);
          if (seen.has(pageId)) continue;
          seen.add(pageId);
          const sourceUrl = "https://commons.wikimedia.org/wiki/" + encodeURIComponent(title.replace(/ /g, "_"));
          const thumburls = Array.isArray(info.thumburls) ? info.thumburls : [];
          const thumbnailUrl = thumburls.map(item => safeCommonsUrl(item?.thumburl || item?.url))
            .find(Boolean) || "";
          items.push({
            contentId: "wikimedia_commons:" + createHash("sha256").update(pageId).digest("hex"),
            providerId: "wikimedia_commons",
            providerContentId: pageId,
            canonicalUrl: selected.url,
            sourceUrl,
            title: plainText(metadataValue(metadata, "ObjectName"), 240) || title.replace(/^File:/, "").slice(0, 240),
            description: plainText(metadataValue(metadata, "ImageDescription"), 1_000),
            creatorName: plainText(metadataValue(metadata, "Artist"), 160),
            creatorId: "",
            thumbnailUrl,
            publishedAt: timestamps.get(title) || null,
            contentType: "video",
            liveState: "none",
            availabilityState: "unknown",
            durationSeconds: Number.isFinite(Number(info.duration)) && Number(info.duration) >= 0
              ? Math.floor(Number(info.duration)) : null,
            license,
            licenseUrl,
            mimeType: selected.type,
            width: selected.width,
            height: selected.height
          });
          if (items.length >= request.limit) break;
        }
        const nextOffset = Number(searchPayload?.continue?.sroffset);
        return {
          providerId: "wikimedia_commons",
          items,
          nextCursor: Number.isSafeInteger(nextOffset) && nextOffset > offset ? String(nextOffset) : null
        };
      } catch (error) {
        if (error && error.code) throw error;
        throw discoveryError("provider_search_failed", "Wikimedia Commons search could not reach the public catalogue.", 502);
      } finally {
        clearTimeout(timeout);
      }
    }
  };
}

const GLOBAL_DAILY_SEARCH_BUDGET = 70;
const USER_DAILY_SEARCH_LIMIT = 20;
const USER_MINUTE_SEARCH_LIMIT = 5;

function youtubeQuotaDayKey(timestampMs) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", {
      timeZone: "America/Los_Angeles",
      year: "numeric",
      month: "2-digit",
      day: "2-digit"
    }).formatToParts(new Date(timestampMs)).map(part => [part.type, part.value])
  );
  return parts.year + "-" + parts.month + "-" + parts.day;
}

function searchContextKey(request) {
  const context = JSON.stringify({
    query: request.query,
    limit: request.limit,
    regionCode: request.regionCode || null,
    language: request.language || null
  });
  return createHash("sha256").update(context).digest("base64url");
}

function encodeProviderCursor(cursors, request) {
  return "g1." + Buffer.from(JSON.stringify({
    ...cursors,
    __context: searchContextKey(request)
  }), "utf8").toString("base64url");
}

function decodeProviderCursor(cursor, request) {
  if (!cursor) return {};
  try {
    if (cursor.startsWith("g1.")) {
      const parsed = JSON.parse(Buffer.from(cursor.slice(3), "base64url").toString("utf8"));
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("invalid");
      if (parsed.__context !== undefined && parsed.__context !== searchContextKey(request)) throw new Error("context mismatch");
      return Object.fromEntries(Object.entries(parsed).filter(([key, value]) =>
        key !== "__context" && /^[a-z_]{2,32}$/.test(key) && typeof value === "string" && value.length <= 200
      ));
    }
    return { youtube: cursor };
  } catch (_) {
    throw discoveryError("invalid_discovery_cursor", "The video search cursor is invalid.");
  }
}

function isPublicDiscoveryHost(hostname) {
  const host = String(hostname || "").toLowerCase().replace(/^\[|\]$/g, "");
  if (!host || host === "localhost" || host.endsWith(".localhost") ||
      host.endsWith(".local") || host.endsWith(".internal") ||
      host.endsWith(".test") || host.endsWith(".invalid")) return false;
  const ipVersion = isIP(host);
  if (ipVersion === 4) {
    const octets = host.split(".").map(Number);
    const [a, b] = octets;
    if (a === 0 || a === 10 || a === 127 || a >= 224 ||
        (a === 100 && b >= 64 && b <= 127) ||
        (a === 169 && b === 254) ||
        (a === 172 && b >= 16 && b <= 31) ||
        (a === 192 && (b === 0 || b === 168)) ||
        (a === 198 && (b === 18 || b === 19))) return false;
  } else if (ipVersion === 6) {
    if (host === "::" || host === "::1" ||
        /^(?:fc|fd|fe[89ab])/i.test(host)) return false;
    const mapped = host.match(/::ffff:(\d+\.\d+\.\d+\.\d+)$/i);
    if (mapped && !isPublicDiscoveryHost(mapped[1])) return false;
  }
  return true;
}

function canonicalDiscoveryUrl(raw) {
  if (typeof raw !== "string" || !raw.trim() || raw.length > 2_048) return null;
  try {
    const url = new URL(raw);
    if (!["http:", "https:"].includes(url.protocol) || !isPublicDiscoveryHost(url.hostname) ||
        url.username || url.password ||
        (url.port && !((url.protocol === "https:" && url.port === "443") ||
          (url.protocol === "http:" && url.port === "80")))) return null;
    url.hash = "";
    for (const key of [...url.searchParams.keys()]) {
      const normalized = key.toLowerCase();
      if (normalized.startsWith("utm_") ||
          ["fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "ref_src"].includes(normalized)) {
        url.searchParams.delete(key);
      }
    }
    if (url.pathname.length > 1) url.pathname = url.pathname.replace(/\/+$/, "");
    return url.toString();
  } catch (_) {
    return null;
  }
}

function mergeProviderResults(successful, limit) {
  const merged = new Map();
  const maxRows = Math.max(...successful.map(item => item.result.items.length), 0);
  for (let index = 0; index < maxRows; index += 1) {
    for (const outcome of successful) {
      const item = outcome.result.items[index];
      if (!item || typeof item !== "object") continue;
      const providerId = outcome.providerId;
      const canonicalUrl = item.canonicalUrl === undefined
        ? null : canonicalDiscoveryUrl(item.canonicalUrl);
      // A provider-supplied URL must pass validation. Records without a URL
      // remain supported for provider-specific identifiers and test adapters.
      if (item.canonicalUrl !== undefined && !canonicalUrl) continue;
      const key = canonicalUrl ? "url:" + canonicalUrl :
        typeof item.contentId === "string" && item.contentId
          ? "id:" + providerId + ":" + item.contentId : null;
      if (!key) {
        if (merged.size < limit) {
          merged.set("anonymous:" + providerId + ":" + index, {
            ...item,
            sourceProviders: [providerId],
            sourceRecords: [{
              providerId,
              providerContentId: item.providerContentId || null,
              sourceUrl: item.sourceUrl || item.canonicalUrl || null,
              license: item.license || null,
              licenseUrl: item.licenseUrl || null
            }]
          });
        }
        continue;
      }
      const existing = merged.get(key);
      const providerRecord = Array.isArray(item.sourceRecords)
        ? item.sourceRecords.find(record => record?.providerId === providerId) : null;
      const sourceRecord = {
        providerId,
        providerContentId: item.providerContentId || providerRecord?.providerContentId || null,
        sourceUrl: item.sourceUrl || providerRecord?.sourceUrl || item.canonicalUrl || null,
        license: item.license || providerRecord?.license || null,
        licenseUrl: item.licenseUrl || providerRecord?.licenseUrl || null
      };
      if (existing) {
        if (!existing.sourceProviders.includes(providerId)) existing.sourceProviders.push(providerId);
        if (!existing.sourceRecords.some(record =>
          record.providerId === sourceRecord.providerId &&
          record.providerContentId === sourceRecord.providerContentId &&
          record.sourceUrl === sourceRecord.sourceUrl
        )) existing.sourceRecords.push(sourceRecord);
        // Preserve useful licensing/attribution metadata even when the first
        // provider's record did not include it.
        if (!existing.license && (item.license || sourceRecord.license)) {
          existing.license = item.license || sourceRecord.license;
        }
        if (!existing.licenseUrl && (item.licenseUrl || sourceRecord.licenseUrl)) {
          existing.licenseUrl = item.licenseUrl || sourceRecord.licenseUrl;
        }
        if (!existing.sourceUrl && item.sourceUrl) existing.sourceUrl = item.sourceUrl;
        continue;
      }
      if (merged.size >= limit) continue;
      merged.set(key, {
        ...item,
        ...(canonicalUrl ? { canonicalUrl } : {}),
        sourceProviders: [providerId],
        sourceRecords: [sourceRecord],
        license: item.license || sourceRecord.license || null,
        licenseUrl: item.licenseUrl || sourceRecord.licenseUrl || null
      });
    }
  }
  return [...merged.values()];
}

function discoverySearchTokens(item) {
  const text = [item?.title, item?.description, item?.creatorName]
    .filter(value => typeof value === "string").join(" ").toLowerCase();
  return [...new Set(text.normalize("NFKC").match(/[\p{L}\p{N}]{2,}/gu) || [])].slice(0, 30);
}

function querySearchTokens(query) {
  return [...new Set(query.toLowerCase().normalize("NFKC")
    .match(/[\p{L}\p{N}]{2,}/gu) || [])].slice(0, 10);
}

function scoreIndexedCandidate(item, tokens, query) {
  const title = String(item.title || "").toLowerCase().normalize("NFKC");
  const description = String(item.description || "").toLowerCase().normalize("NFKC");
  const creator = String(item.creatorName || "").toLowerCase().normalize("NFKC");
  const matched = tokens.filter(token =>
    title.includes(token) || description.includes(token) || creator.includes(token));
  const titleMatches = tokens.filter(token => title.includes(token)).length;
  const exactTitle = title.trim() === query.toLowerCase().trim() ? 100 : 0;
  const phrase = title.includes(query.toLowerCase().trim()) ? 35 : 0;
  return exactTitle + phrase + titleMatches * 8 + matched.length * 3;
}

async function retrieveCanonicalCandidates(db, query, limit = 20, clock = () => Date.now()) {
  if (!db || typeof db.collection !== "function") return [];
  const tokens = querySearchTokens(query);
  if (!tokens.length) return [];
  try {
    const snapshot = await db.collection("globalDiscoveryContent")
      .where("searchTokens", "array-contains-any", tokens)
      .limit(80)
      .get();
    const now = clock();
    const candidates = (snapshot.docs || []).map(doc => ({
      id: doc.id,
      ...(doc.data() || {})
    })).filter(item => {
      if (!canonicalDiscoveryUrl(item.canonicalUrl)) return false;
      const observedAt = item.lastObservedAt && typeof item.lastObservedAt.toMillis === "function"
        ? item.lastObservedAt.toMillis()
        : Date.parse(item.lastObservedAt || "");
      const ageMs = Number.isFinite(observedAt) ? Math.max(0, now - observedAt) : Infinity;
      // A cached live/upcoming result is not trustworthy after its short observation window.
      if ((item.contentType === "live" || ["live", "upcoming"].includes(item.liveState)) &&
          ageMs > LIVE_DISCOVERY_FRESHNESS_MS) return false;
      return true;
    });
    candidates.sort((a, b) =>
      scoreIndexedCandidate(b, tokens, query) - scoreIndexedCandidate(a, tokens, query));
    const selected = candidates.slice(0, Math.min(limit, 20));
    return await Promise.all(selected.map(async item => {
      let sourceRecords = [];
      try {
        const sourceSnapshot = await db.collection("globalDiscoveryContent").doc(item.id)
          .collection("sources").limit(8).get();
        sourceRecords = (sourceSnapshot.docs || []).map(sourceDoc => {
          const source = sourceDoc.data() || {};
          return {
            providerId: /^[a-z0-9_]{2,32}$/.test(source.providerId || "") ? source.providerId : null,
            providerContentId: safeIndexText(source.providerContentId, 320) || null,
            sourceUrl: canonicalDiscoveryUrl(source.sourceUrl),
            lastSeenAt: source.lastSeenAt && typeof source.lastSeenAt.toDate === "function"
              ? source.lastSeenAt.toDate().toISOString()
              : source.lastSeenAt instanceof Date ? source.lastSeenAt.toISOString()
                : typeof source.lastSeenAt === "string" ? source.lastSeenAt : null,
            license: safeIndexText(source.license, 120) || null,
            licenseUrl: safeIndexText(source.licenseUrl, 2_048) || null
          };
        }).filter(source => source.providerId);
      } catch (_) {}
      const sourceProviders = [...new Set([
        ...(Array.isArray(item.sourceProviders) ? item.sourceProviders : []),
        ...sourceRecords.map(source => source.providerId)
      ].filter(providerId => typeof providerId === "string" && /^[a-z0-9_]{2,32}$/.test(providerId)))];
      return {
        contentId: "index:" + item.id,
        canonicalUrl: canonicalDiscoveryUrl(item.canonicalUrl),
        sourceUrl: sourceRecords.find(source => source.sourceUrl)?.sourceUrl || item.canonicalUrl,
        license: sourceRecords.find(source => source.license)?.license || null,
        licenseUrl: sourceRecords.find(source => source.licenseUrl)?.licenseUrl || null,
        title: safeIndexText(item.title, 300),
        description: safeIndexText(item.description, 1_000),
        creatorName: safeIndexText(item.creatorName, 160),
        creatorId: safeIndexText(item.creatorId, 128),
        thumbnailUrl: safeIndexText(item.thumbnailUrl, 2_048),
        publishedAt: item.publishedAt || null,
        contentType: item.contentType || "video",
        liveState: item.liveState || "none",
        availabilityState: (() => {
          const observedAt = item.lastObservedAt && typeof item.lastObservedAt.toMillis === "function"
            ? item.lastObservedAt.toMillis()
            : Date.parse(item.lastObservedAt || "");
          return !Number.isFinite(observedAt) || clock() - observedAt > VIDEO_DISCOVERY_FRESHNESS_MS
            ? "unknown" : item.availabilityState || "unknown";
        })(),
        lastObservedAt: Number.isFinite(item.lastObservedAt && item.lastObservedAt.toMillis
          ? item.lastObservedAt.toMillis() : Date.parse(item.lastObservedAt || ""))
          ? new Date(item.lastObservedAt && item.lastObservedAt.toMillis
            ? item.lastObservedAt.toMillis() : Date.parse(item.lastObservedAt)).toISOString() : null,
        durationSeconds: Number.isFinite(item.durationSeconds) ? item.durationSeconds : null,
        mimeType: item.mimeType || "",
        width: item.width || null,
        height: item.height || null,
        sourceProviders,
        sourceRecords
      };
    }));
  } catch (_) {
    // An absent composite/index configuration or transient Firestore failure
    // must never take down upstream provider search.
    return [];
  }
}

function mergeIndexedAndProviderResults(providerItems, indexedItems, limit) {
  const merged = new Map();
  for (const item of [...providerItems, ...indexedItems]) {
    const canonicalUrl = canonicalDiscoveryUrl(item?.canonicalUrl);
    const key = canonicalUrl || (item?.contentId
      ? "provider:" + (item.providerId || "unknown") + ":" + item.contentId : null);
    if (!key) continue;
    const existing = merged.get(key);
    if (!existing) {
      merged.set(key, { ...item, ...(canonicalUrl ? { canonicalUrl } : {}) });
      continue;
    }
    const sourceRecords = Array.isArray(item.sourceRecords) ? item.sourceRecords : [];
    const existingRecords = Array.isArray(existing.sourceRecords) ? existing.sourceRecords : [];
    for (const source of sourceRecords) {
      if (!existingRecords.some(record =>
        record.providerId === source.providerId &&
        record.providerContentId === source.providerContentId &&
        record.sourceUrl === source.sourceUrl)) existingRecords.push(source);
    }
    existing.sourceRecords = existingRecords;
    existing.sourceProviders = [...new Set([
      ...(existing.sourceProviders || []),
      ...(item.sourceProviders || []),
      ...sourceRecords.map(source => source.providerId).filter(Boolean)
    ])];
    for (const field of ["license", "licenseUrl", "sourceUrl", "thumbnailUrl", "description", "creatorName"]) {
      if (!existing[field] && item[field]) existing[field] = item[field];
    }
  }
  return [...merged.values()].slice(0, limit);
}

function canonicalContentId(canonicalUrl) {
  return createHash("sha256").update(canonicalUrl).digest("hex");
}

function safeIndexText(value, maxLength) {
  return typeof value === "string" ? value.slice(0, maxLength) : "";
}

const LIVE_DISCOVERY_FRESHNESS_MS = 15 * 60 * 1000;
const VIDEO_DISCOVERY_FRESHNESS_MS = 30 * 24 * 60 * 60 * 1000;

async function persistCanonicalResults(db, items, clock = () => Date.now()) {
  if (!db || typeof db.batch !== "function" || !Array.isArray(items) || !items.length) {
    return { status: "disabled", indexedCount: 0 };
  }
  const batch = db.batch();
  let indexedCount = 0;
  for (const item of items) {
    const canonicalUrl = canonicalDiscoveryUrl(item?.canonicalUrl);
    if (!canonicalUrl) continue;
    const contentId = canonicalContentId(canonicalUrl);
    const contentRef = db.collection("globalDiscoveryContent").doc(contentId);
    const now = new Date(clock());
    const content = { canonicalUrl, updatedAt: now, lastObservedAt: now };
    // Provider membership is derived from source documents at read time. Do not
    // overwrite the full set when a later search observes only one provider.
    const searchTokens = discoverySearchTokens(item);
    if (searchTokens.length) content.searchTokens = searchTokens;
    for (const [field, maxLength] of [
      ["title", 300], ["description", 1_000], ["creatorName", 160],
      ["creatorId", 128], ["thumbnailUrl", 2_048], ["mimeType", 100]
    ]) {
      const value = safeIndexText(item[field], maxLength);
      if (value) content[field] = value;
    }
    if (typeof item.publishedAt === "string" && item.publishedAt) {
      content.publishedAt = item.publishedAt.slice(0, 64);
    }
    if (["live", "short"].includes(item.contentType)) content.contentType = item.contentType;
    if (["none", "live", "upcoming"].includes(item.liveState)) content.liveState = item.liveState;
    if (["available", "unavailable"].includes(item.availabilityState)) {
      content.availabilityState = item.availabilityState;
    }
    if (Number.isFinite(item.durationSeconds) && item.durationSeconds >= 0) {
      content.durationSeconds = Math.floor(item.durationSeconds);
    }
    if (Number.isInteger(item.width) && item.width > 0) content.width = Math.min(item.width, 100_000);
    if (Number.isInteger(item.height) && item.height > 0) content.height = Math.min(item.height, 100_000);
    batch.set(contentRef, content, { merge: true });

    const sourceRecords = Array.isArray(item.sourceRecords) ? item.sourceRecords : [];
    for (const source of sourceRecords) {
      const providerId = typeof source?.providerId === "string" &&
        /^[a-z0-9_]{2,32}$/.test(source.providerId) ? source.providerId : "";
      if (!providerId) continue;
      const providerContentId = safeIndexText(source.providerContentId, 320);
      const sourceUrl = canonicalDiscoveryUrl(source.sourceUrl);
      const sourceKey = createHash("sha256")
        .update(providerId + "\n" + (providerContentId || sourceUrl || canonicalUrl))
        .digest("hex");
      const sourceRef = contentRef.collection("sources").doc(sourceKey);
      const sourceData = {
        providerId, updatedAt: now, lastSeenAt: now, observationState: "observed"
      };
      if (providerContentId) sourceData.providerContentId = providerContentId;
      if (sourceUrl) sourceData.sourceUrl = sourceUrl;
      const license = safeIndexText(source.license, 120);
      const licenseUrl = safeIndexText(source.licenseUrl, 2_048);
      if (license) sourceData.license = license;
      if (licenseUrl) sourceData.licenseUrl = licenseUrl;
      batch.set(sourceRef, sourceData, { merge: true });
    }
    indexedCount += 1;
  }
  if (!indexedCount) return { status: "skipped", indexedCount: 0 };
  await batch.commit();
  return { status: "stored", indexedCount };
}

function createGlobalDiscoveryService({
  adapters = [], db = null, clock = () => Date.now(),
  globalDailyLimit = GLOBAL_DAILY_SEARCH_BUDGET,
  userDailyLimit = USER_DAILY_SEARCH_LIMIT,
  userMinuteLimit = USER_MINUTE_SEARCH_LIMIT
} = {}) {
  const registry = new Map();
  const health = new Map();
  for (const adapter of adapters) {
    if (!adapter || typeof adapter.providerId !== "string" ||
        !/^[a-z0-9_]{2,32}$/.test(adapter.providerId) ||
        typeof adapter.search !== "function" || registry.has(adapter.providerId)) {
      throw new TypeError("Discovery adapters require unique provider IDs and a search function.");
    }
    registry.set(adapter.providerId, adapter);
    health.set(adapter.providerId, {
      consecutiveFailures: 0, successCount: 0, failureCount: 0,
      lastSuccessAt: null, lastFailureAt: null, lastErrorCode: null
    });
  }

  function sourceStatus(adapter) {
    const state = health.get(adapter.providerId);
    let configured = false;
    try {
      configured = typeof adapter.isConfigured !== "function" || Boolean(adapter.isConfigured());
    } catch (_) {}
    return {
      providerId: adapter.providerId,
      configured,
      status: !configured ? "unconfigured" :
        state.consecutiveFailures >= 2 ? "degraded" :
          state.consecutiveFailures === 1 ? "unstable" :
            state.successCount === 0 ? "unknown" : "available",
      capabilities: { ...(adapter.capabilities || { search: true, pagination: false, video: true }) },
      successCount: state.successCount,
      failureCount: state.failureCount,
      consecutiveFailures: state.consecutiveFailures,
      lastSuccessAt: state.lastSuccessAt,
      lastFailureAt: state.lastFailureAt,
      lastErrorCode: state.lastErrorCode
    };
  }

  function recordSourceOutcome(providerId, error = null) {
    const state = health.get(providerId);
    if (!state) return;
    if (error) {
      state.failureCount += 1;
      state.consecutiveFailures += 1;
      state.lastFailureAt = new Date(clock()).toISOString();
      state.lastErrorCode = error.code || "provider_search_failed";
      return;
    }
    state.successCount += 1;
    state.consecutiveFailures = 0;
    state.lastSuccessAt = new Date(clock()).toISOString();
    state.lastErrorCode = null;
  }

  async function consumeQuota(uid) {
    if (!db) return;
    if (typeof uid !== "string" || !uid || uid.length > 128 || uid.includes("/")) {
      throw discoveryError("unauthenticated", "Sign in before searching videos.", 401);
    }
    const now = clock();
    const dayKey = youtubeQuotaDayKey(now);
    const minuteStart = Math.floor(now / 60_000) * 60_000;
    const globalRef = db.collection("globalDiscoveryQuota").doc(dayKey);
    const userRef = db.collection("globalDiscoveryRateLimits").doc(uid);
    await db.runTransaction(async transaction => {
      const [globalSnapshot, userSnapshot] = await Promise.all([transaction.get(globalRef), transaction.get(userRef)]);
      const globalCount = globalSnapshot.exists ? Number(globalSnapshot.data().requestCount || 0) : 0;
      const userData = userSnapshot.exists ? userSnapshot.data() : {};
      const userDayCount = userData.dayKey === dayKey ? Number(userData.dayCount || 0) : 0;
      const userMinuteCount = userData.minuteStart === minuteStart ? Number(userData.minuteCount || 0) : 0;
      if (globalCount >= globalDailyLimit) {
        throw discoveryError("discovery_quota_exhausted", "Today's shared YouTube search quota is exhausted. Other public catalogues may still return results.", 429);
      }
      if (userDayCount >= userDailyLimit || userMinuteCount >= userMinuteLimit) {
        throw discoveryError("discovery_rate_limited", "You're searching too quickly. Wait a little and try again.", 429);
      }
      transaction.set(globalRef, { requestCount: globalCount + 1, updatedAt: new Date(now) }, { merge: true });
      transaction.set(userRef, {
        dayKey, dayCount: userDayCount + 1, minuteStart,
        minuteCount: userMinuteCount + 1, updatedAt: new Date(now)
      }, { merge: true });
    });
  }

  return {
    getSources() {
      return Array.from(registry.values()).map(sourceStatus);
    },
    async search({ uid, query, cursor = null, limit = 20, regionCode, language }) {
      const request = normalizeSearchRequest({ query, cursor, limit, regionCode, language });
      const cursors = decodeProviderCursor(request.cursor, request);
      const indexQueried = Boolean(db && !request.cursor);
      const indexedItems = indexQueried
        ? await retrieveCanonicalCandidates(db, request.query, request.limit, clock) : [];
      const active = Array.from(registry.values()).filter(adapter => sourceStatus(adapter).configured);
      if (!active.length && !indexedItems.length) {
        throw discoveryError("discovery_unavailable", "No supported video discovery provider or indexed result is currently available.", 503);
      }
      let available = active;
      if (active.some(adapter => adapter.providerId === "youtube")) {
        try {
          await consumeQuota(uid);
        } catch (error) {
          // YouTube's daily API quota is independent of the public Archive
          // catalogue. Exhausting one provider must not hide the other.
          if (error.code !== "discovery_quota_exhausted") throw error;
          available = active.filter(adapter => adapter.providerId !== "youtube");
        }
      }
      if (!available.length && !indexedItems.length) {
        throw discoveryError("discovery_quota_exhausted", "Today's YouTube search quota is exhausted and no other public catalogue or indexed result is available.", 429);
      }
      const perProviderLimit = Math.max(1, Math.ceil(request.limit / available.length));
      const outcomes = await Promise.all(available.map(async adapter => {
        if (cursors[adapter.providerId] === "!") {
          return { providerId: adapter.providerId, skipped: true };
        }
        try {
          const result = await adapter.search({
            ...request, cursor: cursors[adapter.providerId] || null, limit: perProviderLimit
          });
          recordSourceOutcome(adapter.providerId);
          return { providerId: adapter.providerId, result };
        } catch (error) {
          recordSourceOutcome(adapter.providerId, error);
          return { providerId: adapter.providerId, error };
        }
      }));
      const successful = outcomes.filter(item => item.result);
      if (!successful.length && !indexedItems.length) {
        const firstError = outcomes.find(item => item.error)?.error;
        throw firstError || discoveryError("discovery_unavailable", "All video search providers are unavailable.", 503);
      }
      const nextCursors = {};
      const hasSuccessfulMore = successful.some(item => item.result.nextCursor);
      for (const outcome of outcomes) {
        if (outcome.result?.nextCursor) nextCursors[outcome.providerId] = outcome.result.nextCursor;
        else if (hasSuccessfulMore && outcome.error) {
          nextCursors[outcome.providerId] = cursors[outcome.providerId] || "!";
        }
        else if (hasSuccessfulMore && outcome.skipped) nextCursors[outcome.providerId] = "!";
      }
      const providerItems = successful.length ? mergeProviderResults(successful, request.limit) : [];
      const items = mergeIndexedAndProviderResults(providerItems, indexedItems, request.limit);
      let indexing = { status: "disabled", indexedCount: 0 };
      if (db && providerItems.length) {
        try {
          indexing = await persistCanonicalResults(db, providerItems, clock);
        } catch (_) {
          // Search remains useful during an indexing outage; the next search
          // can retry the canonical upsert without losing provider results.
          indexing = { status: "unavailable", indexedCount: 0 };
        }
      }
      return {
        providerId: successful.length === 1 ? successful[0].providerId : successful.length ? "multi" : "index",
        providerIds: successful.map(item => item.providerId),
        items,
        nextCursor: Object.keys(nextCursors).length ? encodeProviderCursor(nextCursors, request) : null,
        providerErrors: outcomes.filter(item => item.error).map(item => ({
          providerId: item.providerId, code: item.error.code || "provider_search_failed"
        })),
        sources: Array.from(registry.values()).map(sourceStatus),
        indexing,
        index: { queried: indexQueried, candidateLimit: 80, returnedCount: indexedItems.length }
      };
    }
  };
}

module.exports = {
  createYouTubeDiscoveryAdapter,
  createInternetArchiveDiscoveryAdapter,
  createPeerTubeDiscoveryAdapter,
  createWikimediaCommonsDiscoveryAdapter,
  createGlobalDiscoveryService,
  normalizeSearchRequest,
  youtubeQuotaDayKey
};
