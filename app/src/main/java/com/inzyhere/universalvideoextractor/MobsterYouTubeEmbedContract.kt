package com.inzyhere.universalvideoextractor

internal object MobsterYouTubeEmbedContract {
    private val VALID_ID = Regex("[A-Za-z0-9_-]{11}")
    private val YOUTUBE_HOSTS = setOf("youtube.com", "www.youtube.com", "m.youtube.com",
        "music.youtube.com", "youtu.be", "youtube-nocookie.com", "www.youtube-nocookie.com")

    /** Extract a public video identity only, never an audiovisual stream. */
    fun videoId(raw: String): String? {
        val uri = runCatching { java.net.URI(raw) }.getOrNull() ?: return null
        val scheme = uri.scheme?.lowercase(java.util.Locale.ROOT)
        val host = uri.host?.lowercase(java.util.Locale.ROOT)?.trimEnd('.') ?: return null
        if (scheme !in setOf("http", "https") || host !in YOUTUBE_HOSTS ||
            uri.rawUserInfo != null || uri.port !in setOf(-1, if (scheme == "https") 443 else 80)) return null
        val path = uri.rawPath.orEmpty().trimEnd('/')
        val segments = path.removePrefix("/").split("/")
        val id = when {
            host == "youtu.be" && segments.size == 1 -> segments.first()
            path == "/watch" && host != "youtu.be" -> uri.rawQuery.orEmpty().split("&")
                .filter { it.substringBefore("=") == "v" }.singleOrNull()?.substringAfter("=", "")
            segments.size == 2 && segments[0] in setOf("shorts", "live", "embed") -> segments[1]
            else -> null
        }
        return id?.takeIf(VALID_ID::matches)
    }

    fun canMount(width: Float, height: Float): Boolean =
        width.isFinite() && height.isFinite() && width >= 200f && height >= 200f

    // Official iframe controls remain usable only with the provider's minimum
    // viewport. Keep the draggable Mobster header outside this viewport.
    const val COMPACT_HEADER_HEIGHT = 48f

    fun compactViewport(availableWidth: Float, availableHeight: Float, large: Boolean): MobsterVideoMiniSize? {
        val videoHeight = availableHeight - COMPACT_HEADER_HEIGHT
        if (!canMount(availableWidth, videoHeight)) return null
        val width = minOf(availableWidth, if (large) 320f else 240f)
        val height = minOf(videoHeight, maxOf(200f, width * 9f / 16f))
        return MobsterVideoMiniSize(width, height)
    }

    fun shouldMountWatch(expansion: Float, compactFits: Boolean, commentsOpen: Boolean): Boolean =
        !commentsOpen && (compactFits || expansion >= .99f)

    fun origin(packageName: String): String {
        require(packageName.matches(Regex("[a-zA-Z0-9]+(?:\\.[a-zA-Z0-9]+)+")))
        return "https://" + packageName.lowercase(java.util.Locale.ROOT)
    }

    fun html(videoId: String, origin: String, startMs: Long, autoplay: Boolean, muted: Boolean, fullscreen: Boolean = false): String {
        require(videoId.matches(Regex("[A-Za-z0-9_-]{11}")))
        require(origin.matches(Regex("https://[a-z0-9]+(?:\\.[a-z0-9]+)+")))
        val startSeconds = startMs.coerceIn(0L, 604800000L) / 1000
        val fs = if (fullscreen) 1 else 0
        val encodedOrigin = java.net.URLEncoder.encode(origin, "UTF-8")
        // YouTube owns all controls, branding, ads and playability decisions.
        return """
            <!doctype html><html><head>
            <meta name="viewport" content="width=device-width,initial-scale=1">
            <meta name="referrer" content="strict-origin-when-cross-origin">
            <style>
            html,body{width:100%;height:100%;margin:0;background:#000;overflow:hidden}
            iframe#player{position:absolute;inset:0;display:block;width:100%;height:100%;border:0}
            </style>
            </head><body><iframe id="player" title="YouTube video player"
            src="https://www.youtube.com/embed/$videoId?enablejsapi=1&amp;origin=$encodedOrigin&amp;playsinline=1&amp;controls=1&amp;fs=$fs&amp;rel=0&amp;start=$startSeconds"
            allow="autoplay; encrypted-media; fullscreen" allowfullscreen></iframe>
            <script>
            var player, timer;
            function send(type, value) {
              if (window.MobsterPlayerEvents) {
                MobsterPlayerEvents.postMessage(JSON.stringify({type:type,value:value}));
              }
            }
            function report() {
              if (player && player.getCurrentTime) {
                var actual=player.getVideoUrl && player.getVideoUrl();
                send('progress', [player.getCurrentTime() || 0, player.getDuration() || 0, actual || '']);
              }
            }
            function onYouTubeIframeAPIReady() {
              player = new YT.Player('player', {
                events:{
                  onReady:function(){
                    send('ready',1);
                    if ($muted) player.mute();
                    if ($autoplay && document.visibilityState === 'visible') player.playVideo();
                  },
                  onStateChange:function(e){
                    clearInterval(timer);
                    report();
                    var actual=player.getVideoUrl && player.getVideoUrl();
                    send('state',[e.data,actual || '']);
                    if(e.data===1) timer=setInterval(report,5000);
                  },
                  onError:function(e){clearInterval(timer);send('error',e.data);},
                  onAutoplayBlocked:function(){send('autoplayBlocked',1);}
                }
              });
            }
            document.addEventListener('visibilitychange',function(){
              if(document.hidden && player && player.pauseVideo){report();player.pauseVideo();}
            });
            </script><script src="https://www.youtube.com/iframe_api"></script></body></html>
        """.trimIndent()
    }

    fun errorMessage(code: Int): String = when (code) {
        100 -> "This video is unavailable on YouTube."
        101, 150 -> "The video owner does not allow embedded playback."
        153 -> "YouTube could not verify this app's player identity."
        -2 -> "The video player did not load. Retry or open in YouTube."
        -3 -> "The video renderer stopped. Retry or open in YouTube."
        else -> "YouTube could not play this video here."
    }
}
