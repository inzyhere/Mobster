/* Detect actual playback or a likely media resource; never auto-open Mobster. */
(() => {
  "use strict";

  if (window.__mobsterMediaBridgeInstalled) return;
  window.__mobsterMediaBridgeInstalled = true;

  const api = globalThis.browser;
  if (!api || !api.runtime || !api.runtime.sendMessage) return;

  const mediaFilePattern = /\.(?:m3u8|mpd|mp4|m4v|webm|mov|mp3|m4a|aac|ogg)(?:$|[?#])/i;
  const maxResourceEntries = 250;
  let lastKey = "";
  let lastSentAt = 0;
  let resourceCandidates = [];

  function httpUrl(value) {
    if (typeof value !== "string" || !value || value.length > 8192) return "";
    try {
      const url = new URL(value, location.href);
      return (url.protocol === "http:" || url.protocol === "https:") ? url.href : "";
    } catch (_error) {
      return "";
    }
  }

  function isMediaResource(value) {
    const url = httpUrl(value);
    if (!url) return false;
    try {
      const parsed = new URL(url);
      const pathAndQuery = parsed.pathname + parsed.search;
      return mediaFilePattern.test(pathAndQuery) ||
        /(?:[?&]mime=audio(?:%2f|\/)|[?&]mime=video(?:%2f|\/))/i.test(parsed.search);
    } catch (_error) {
      return false;
    }
  }

  function collectVideos(root, output, depth) {
    if (!root || depth > 8 || output.length > 80) return;
    try {
      if (root.querySelectorAll) {
        for (const video of root.querySelectorAll("video")) output.push(video);
        for (const element of root.querySelectorAll("*")) {
          if (element.shadowRoot) collectVideos(element.shadowRoot, output, depth + 1);
        }
      }
    } catch (_error) {
      // A detached or restricted subtree must not interrupt the scan.
    }
  }

  function rememberResource(value) {
    if (!isMediaResource(value)) return;
    const url = httpUrl(value);
    if (!url || resourceCandidates.includes(url)) return;
    resourceCandidates.push(url);
    if (resourceCandidates.length > maxResourceEntries) {
      resourceCandidates = resourceCandidates.slice(-maxResourceEntries);
    }
  }

  function scanPerformanceEntries() {
    try {
      const entries = performance.getEntriesByType("resource");
      for (const entry of entries.slice(-maxResourceEntries)) rememberResource(entry.name);
    } catch (_error) {
      // Resource Timing can be unavailable in restricted documents.
    }
  }

  function reportPlayback() {
    if (document.visibilityState === "hidden") return;
    const videos = [];
    collectVideos(document, videos, 0);

    const activeVideo = videos
      .filter((video) => !video.paused && !video.ended && video.readyState >= 2)
      .sort((a, b) => (b.videoWidth * b.videoHeight) - (a.videoWidth * a.videoHeight))[0];

    if (!activeVideo) return;
    scanPerformanceEntries();

    const pageUrl = httpUrl(location.href);
    if (!pageUrl) return;

    const rawCurrentSource = activeVideo.currentSrc || activeVideo.src || "";
    const directSource = httpUrl(rawCurrentSource);
    const manifestSource = [...resourceCandidates].reverse().find((item) =>
      /\.(?:m3u8|mpd)(?:$|[?#])/i.test(item)
    ) || "";
    const mediaUrl = directSource || manifestSource;
    const key = pageUrl + "|" + mediaUrl + "|" + rawCurrentSource.slice(0, 240);
    const now = Date.now();

    if (key === lastKey && now - lastSentAt < 45000) return;
    lastKey = key;
    lastSentAt = now;

    try {
      const pending = api.runtime.sendMessage({
        type: "mobster-media-candidate",
        pageUrl,
        mediaUrl,
        title: document.title || "",
        observedAt: now
      });
      if (pending && typeof pending.catch === "function") pending.catch(() => {});
    } catch (_error) {
      // The extension background may be asleep or the frame may be unloading.
    }
  }

  document.addEventListener("play", () => window.setTimeout(reportPlayback, 700), true);
  document.addEventListener("loadedmetadata", () => window.setTimeout(reportPlayback, 900), true);

  try {
    const observer = new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) rememberResource(entry.name);
      reportPlayback();
    });
    observer.observe({ type: "resource", buffered: true });
  } catch (_error) {
    // Older Gecko builds fall back to periodic scanning.
  }

  window.setInterval(reportPlayback, 1800);
  window.setTimeout(reportPlayback, 2200);
})();
