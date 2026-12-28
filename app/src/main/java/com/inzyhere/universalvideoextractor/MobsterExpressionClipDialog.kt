package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.media3.common.AudioAttributes
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.datasource.okhttp.OkHttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import androidx.media3.ui.PlayerView
import okhttp3.OkHttpClient
import java.io.IOException
import java.util.concurrent.TimeUnit

/** Tap-to-play response clip. No source resolver, downloader, disk cache,
 * external routing or redirect; media comes directly from the provider. */
private object ExpressionClipTransport {
    val http=OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
        .retryOnConnectionFailure(false).connectTimeout(10,TimeUnit.SECONDS)
        .readTimeout(20,TimeUnit.SECONDS).addInterceptor { chain ->
            val raw=chain.request().url.toString()
            if(!validExpressionUrl("klipy",raw,setOf(".mp4",".webm")))
                throw IOException("Unsupported clip source")
            chain.proceed(chain.request())
        }.build()
}

@Composable
@androidx.annotation.OptIn(markerClass = [androidx.media3.common.util.UnstableApi::class])
internal fun MobsterExpressionClipDialog(owner:String,item:MobsterGif,onLoaded:(()->Unit)?=null,onDismiss:()->Unit) {
    val context=LocalContext.current
    val activeOwner by MobsterSession.accountId.collectAsState()
    val generation by MobsterSession.sessionGeneration.collectAsState()
    val originalGeneration=remember(owner,item.identity) { generation }
    val url=item.clipUrl?.takeIf { item.kind==MobsterExpressionKind.CLIP &&
        validExpressionUrl(item.provider,it,setOf(".mp4",".webm")) }
    if(activeOwner!=owner || generation!=originalGeneration || url==null) {
        LaunchedEffect(activeOwner,generation,url) { onDismiss() }
        return
    }
    val latestLoaded by rememberUpdatedState(onLoaded)
    val lifecycle=LocalLifecycleOwner.current.lifecycle
    var failed by remember(owner,item.identity) { mutableStateOf(false) }
    var retry by remember(owner,item.identity) { mutableIntStateOf(0) }
    val player=remember(context,owner,originalGeneration,url,retry) {
        ExoPlayer.Builder(context.applicationContext).build().apply {
            setAudioAttributes(AudioAttributes.DEFAULT,true)
            setMediaSource(ProgressiveMediaSource.Factory(OkHttpDataSource.Factory(ExpressionClipTransport.http))
                .createMediaSource(MediaItem.fromUri(url)))
            playWhenReady=true
        }
    }
    DisposableEffect(player,lifecycle) {
        val listener=object:Player.Listener {
            override fun onRenderedFirstFrame() { failed=false; latestLoaded?.invoke() }
            override fun onPlayerError(error:PlaybackException) { failed=true }
        }
        val observer=LifecycleEventObserver { _,event ->
            if(event==Lifecycle.Event.ON_STOP || event==Lifecycle.Event.ON_PAUSE) player.pause()
        }
        player.addListener(listener); lifecycle.addObserver(observer); player.prepare()
        onDispose { lifecycle.removeObserver(observer); player.removeListener(listener); player.release() }
    }
    Dialog(onDismissRequest=onDismiss) {
        Surface(shape=MaterialTheme.shapes.large) {
            Column(Modifier.padding(12.dp),verticalArrangement=Arrangement.spacedBy(8.dp)) {
                Text(item.title,style=MaterialTheme.typography.titleMedium,maxLines=2)
                AndroidView(factory={ ctx -> PlayerView(ctx).apply { useController=true; this.player=player } },
                    update={ it.player=player },modifier=Modifier.fillMaxWidth().aspectRatio(16f/9f))
                if(failed) TextButton(onClick={failed=false; retry++}) { Text("Retry clip") }
                MobsterGifAttribution(item)
                TextButton(onClick=onDismiss,modifier=Modifier.fillMaxWidth()) { Text("Close") }
            }
        }
    }
}
