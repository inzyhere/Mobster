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

  let overlayHost = null;
  let overlayButton = null;
  let overlayCandidate = { pageUrl: "", mediaUrl: "", title: "" };

  function hideDownloadOverlay() {
    if (overlayHost && overlayHost.isConnected) overlayHost.remove();
    overlayHost = null;
    overlayButton = null;
  }

  function showDownloadOverlay(pageUrl, mediaUrl, title) {
    if (!document.documentElement) return;
    overlayCandidate = { pageUrl, mediaUrl, title };
    if (overlayHost && overlayHost.isConnected) return;

    overlayHost = document.createElement("div");
    overlayHost.setAttribute("data-mobster-bridge", "true");
    const shadow = overlayHost.attachShadow({ mode: "closed" });
    const style = document.createElement("style");
    style.textContent = `
      :host { all: initial; position: fixed; right: 16px;
        bottom: calc(18px + env(safe-area-inset-bottom, 0px));
        z-index: 2147483647; contain: layout style; }
      button { all: initial; box-sizing: border-box; display: flex;
        align-items: center; gap: 7px; min-height: 46px; padding: 0 16px;
        border-radius: 24px; color: #fff; background: #fa233b;
        box-shadow: 0 5px 22px rgba(0,0,0,.34);
        font: 600 14px/1 system-ui, sans-serif; cursor: pointer;
        -webkit-tap-highlight-color: transparent; }
      button:active { transform: scale(.97); }
      .arrow { font-size: 19px; line-height: 1; }
    `;
    overlayButton = document.createElement("button");
    overlayButton.type = "button";
    overlayButton.setAttribute("aria-label", "Analyze playing media in Mobster");
    overlayButton.innerHTML = '<span class="arrow" aria-hidden="true">↓</span><span>Mobster</span>';
    overlayButton.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      const candidate = overlayCandidate;
      if (!candidate.pageUrl) return;
      const deepLink = new URL("mobster://capture");
      deepLink.searchParams.set("url", candidate.pageUrl);
      if (candidate.mediaUrl) deepLink.searchParams.set("media", candidate.mediaUrl);
      if (candidate.title) deepLink.searchParams.set("title", candidate.title.slice(0, 180));
      window.location.assign(deepLink.toString());
    });
    shadow.append(style, overlayButton);
    document.documentElement.appendChild(overlayHost);
  }

  function reportPlayback() {
    if (document.visibilityState === "hidden") return;
    const videos = [];
    collectVideos(document, videos, 0);

    const activeVideo = videos
      .filter((video) => !video.paused && !video.ended && video.readyState >= 2)
      .sort((a, b) => (b.videoWidth * b.videoHeight) - (a.videoWidth * a.videoHeight))[0];

    if (!activeVideo) {
      hideDownloadOverlay();
      return;
    }
    scanPerformanceEntries();

    const pageUrl = httpUrl(location.href);
    if (!pageUrl) return;

    const rawCurrentSource = activeVideo.currentSrc || activeVideo.src || "";
    const directSource = httpUrl(rawCurrentSource);
    const manifestSource = [...resourceCandidates].reverse().find((item) =>
      /\.(?:m3u8|mpd)(?:$|[?#])/i.test(item)
    ) || "";
    const mediaUrl = directSource || manifestSource;
    showDownloadOverlay(pageUrl, mediaUrl, document.title || "");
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
