package com.inzyhere.universalvideoextractor

internal object MobsterYouTubeEmbedContract {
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
            allow="autoplay; encrypted-media; fullscreen; picture-in-picture" allowfullscreen></iframe>
            <script>
            var player, timer;
            function send(type, value) {
              if (window.MobsterPlayerEvents) {
                MobsterPlayerEvents.postMessage(JSON.stringify({type:type,value:value}));
              }
            }
            function report() {
              if (player && player.getCurrentTime) {
                send('progress', [player.getCurrentTime() || 0, player.getDuration() || 0]);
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
                    send('state',e.data);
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

