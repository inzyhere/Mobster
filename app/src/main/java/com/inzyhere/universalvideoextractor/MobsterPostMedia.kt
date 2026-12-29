@file:androidx.annotation.OptIn(markerClass = [androidx.media3.common.util.UnstableApi::class])
package com.inzyhere.universalvideoextractor

import android.util.Size
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.automirrored.outlined.ArrowForward
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.*
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.ui.PlayerView
import coil.compose.AsyncImage
import coil.request.CachePolicy
import coil.request.ImageRequest
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

internal fun List<PostAttachment>.moveAttachment(from: Int, to: Int): List<PostAttachment> =
    toMutableList().apply { add(to, removeAt(from)) }

@Composable
internal fun PostSelectionPreview(owner: String, items: List<PostAttachment>, arranging: Boolean,
                                  enabled: Boolean, onEdit: () -> Unit, onChange: (List<PostAttachment>) -> Unit, onPage: (Int) -> Unit = {}) {
    val pager = rememberPagerState { items.size }
    val scope = rememberCoroutineScope()
    val current = pager.currentPage.coerceIn(items.indices)
    LaunchedEffect(current) { onPage(current) }
    val selected = items[current]
    val editable = enabled && !pager.isScrollInProgress
    HorizontalPager(pager, modifier = Modifier.fillMaxWidth().heightIn(max = 380.dp).aspectRatio(1f),
        key = { items[it].key }) { index ->
        val item = items[index]
        PostMediaPage(owner, item, index, items.size, pager.settledPage == index && !pager.isScrollInProgress)
    }
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text("${current + 1} of ${items.size}" + if (current == 0) " · Cover" else "",
            Modifier.weight(1f), style = MaterialTheme.typography.labelLarge)
        if (arranging) {
            IconButton(modifier = Modifier.size(48.dp), enabled = editable && current > 0,
                onClick = { onChange(items.moveAttachment(current, current - 1)) }) {
                Icon(Icons.AutoMirrored.Outlined.ArrowBack, "Move earlier")
            }
            IconButton(modifier = Modifier.size(48.dp), enabled = editable && current < items.lastIndex,
                onClick = { onChange(items.moveAttachment(current, current + 1)) }) {
                Icon(Icons.AutoMirrored.Outlined.ArrowForward, "Move later")
            }
            IconButton(modifier = Modifier.size(48.dp), enabled = editable, onClick = { onChange(items - selected) }) {
                Icon(Icons.Outlined.DeleteOutline, "Remove attachment ${current + 1}")
            }
        } else TextButton(enabled = editable, onClick = onEdit) { Text("Edit media") }
    }
    if (arranging) BoxWithConstraints(Modifier.fillMaxWidth()) {
        val columns = (maxWidth / 80.dp).toInt().coerceIn(2, 8)
        Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
            items.chunked(columns).forEachIndexed { row, cells ->
                Row(horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                    cells.forEachIndexed { col, item ->
                        val index = row * columns + col
                        val focus = current == index
                        Box(Modifier.weight(1f).aspectRatio(1f)
                            .background(MaterialTheme.colorScheme.surface)
                            .then(if (focus) Modifier.border(3.dp, MaterialTheme.colorScheme.primary) else Modifier)
                            .clickable(enabled = enabled) { scope.launch { pager.animateScrollToPage(index) } }
                            .semantics(mergeDescendants = true) {
                                contentDescription = "${item.kind} ${index + 1} of ${items.size}"
                                this.selected = focus
                            }.padding(3.dp), contentAlignment = Alignment.Center) {
                            SelectionThumbnail(owner, item)
                            Text("${index + 1}", Modifier.align(Alignment.TopEnd).padding(3.dp)
                                .background(Color.Black.copy(alpha = .8f), CircleShape)
                                .padding(horizontal = 8.dp, vertical = 4.dp),
                                style = MaterialTheme.typography.labelMedium, color = Color.White)
                        }
                    }
                    repeat(columns - cells.size) { Spacer(Modifier.weight(1f)) }
                }
            }
        }
    }
}

@Composable
private fun SelectionThumbnail(owner: String, item: PostAttachment) {
    val context = LocalContext.current
    val file = item.file
    if (file == null) {
        val asset = remember(item) { NativePost(item.encode().put("assetId", item.key)) }
        MobsterV3NativeMedia(owner, asset, Modifier.fillMaxSize().clearAndSetSemantics {})
    } else if (item.kind == "image") {
        AsyncImage(file.uri, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
    } else {
        if (item.kind == "video") {
            val thumb by produceState<android.graphics.Bitmap?>(null, file.key) {
                value = withContext(Dispatchers.IO) {
                    runCatching { context.contentResolver.loadThumbnail(file.uri, Size(240,240), null) }.getOrNull()
                }
            }
            thumb?.let { Image(it.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
        }
        Icon(if (item.kind == "audio") Icons.Outlined.MusicNote else Icons.Outlined.PlayCircle, null)
    }
}

/** Local draft, reusable upload, or an exact parent-scoped page. Only a user tap takes playback ownership. */
@Composable
internal fun PostMediaPage(owner: String, item: PostAttachment, index: Int, count: Int, active: Boolean,
                           parent: String? = null, onRatio: (Float) -> Unit = {}) {
    val context = LocalContext.current
    val generation by MobsterSession.sessionGeneration.collectAsState()
    val account by MobsterSession.accountId.collectAsState()
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val visual = item.kind == "image"
    val label = "${item.kind.replaceFirstChar { it.uppercase() }} ${index + 1} of $count"
    val key = "$owner:$generation:$parent:${item.key}"
    var position by rememberSaveable(key) { mutableLongStateOf(0L) }
    var playing by remember(key) { mutableStateOf(false) }
    var attempt by remember(key) { mutableIntStateOf(0) }
    var failed by remember(key) { mutableStateOf(false) }
    var source by remember(key, attempt, playing) { mutableStateOf(item.file?.uri?.toString()) }
    var mime by remember(key) { mutableStateOf(item.file?.mime) }
    var authorizedImageKey by remember(key, attempt) { mutableStateOf<String?>(null) }
    val resumed = lifecycle.isAtLeast(Lifecycle.State.RESUMED)
    LaunchedEffect(active, resumed) { if (!active || !resumed) playing = false }
    if (owner != account) return
    if (item.file == null && (visual || playing)) LaunchedEffect(key, attempt, playing) {
        try {
            val grant = if (visual && attempt == 0)
                MobsterCommunityMedia.previewGrant(owner, parent ?: item.key, asset = parent == null,
                    position = if (parent == null) 0 else index)
            else MobsterCommunityMedia.grant(owner, parent ?: item.key, asset = parent == null,
                    position = if (parent == null) 0 else index)
            check(grant.getString("mediaType") == item.kind)
            if (parent != null && (count > 1 || item.key != parent))
                check(grant.getString("attachmentContentId") == item.key)
            mime = grant.getString("mimeType")
            val grantedUrl = grant.getString("url")
            val grantedAsset = grant.optString(if (parent == null) "assetId" else "attachmentContentId")
            // Legacy single-attachment entries use the parent ID as their UI key;
            // a verified parent grant still supplies the exact immutable asset ID.
            if (visual && (grantedAsset == item.key || (count == 1 && item.key == parent)) &&
                MobsterSession.accountId.value == owner &&
                MobsterSession.sessionGeneration.value == generation) {
                authorizedImageKey = mobsterImmutableImageKey(owner, generation, grantedAsset, grantedUrl, "full")
            }
            source = grantedUrl
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { failed = true }
    }
    Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.surface), contentAlignment = Alignment.Center) {
        val url = source
        when {
            failed -> TextButton(onClick = { failed = false; attempt++ }) { Text("Retry $label") }
            !visual && !playing -> {
                if (item.file != null || parent == null) SelectionThumbnail(owner, item)
                else if (item.kind == "video") {
                    val attachment = item.key.takeIf { count > 1 || it != parent }
                    nativePoster(MobsterCommunityMedia.reference(parent), position = index,
                        expectedAttachment = attachment)?.let {
                        Image(it.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
                    }
                }
                FilledIconButton(enabled = active, onClick = { playing = true }, modifier = Modifier.size(52.dp)) {
                    Icon(Icons.Outlined.PlayArrow, "Play $label")
                }
            }
            url == null -> CircularProgressIndicator(Modifier.size(24.dp))
            visual -> key(attempt) { AsyncImage(ImageRequest.Builder(context).data(url)
                .diskCachePolicy(CachePolicy.DISABLED).apply {
                    val imageKey = authorizedImageKey
                    if (imageKey != null) memoryCacheKey(imageKey).memoryCachePolicy(CachePolicy.ENABLED)
                    else memoryCachePolicy(CachePolicy.DISABLED)
                }.build(),
                label, Modifier.fillMaxSize(), contentScale = ContentScale.Fit,
                onSuccess = { state ->
                    val d = state.result.drawable
                    if (d.intrinsicHeight > 0 && d.intrinsicWidth > 0)
                        onRatio(d.intrinsicWidth.toFloat() / d.intrinsicHeight)
                }, onError = { if (attempt == 0) attempt++ else failed = true }) }
            active && resumed -> {
                ForegroundMedia(key, onLost = { playing = false }) { player ->
                    // Same authoritative service decoder as all native media. The
                    // parent-scoped grant is never put in a public queue or a disk cache.
                    fun ownsMedia() = player.currentMediaItem?.mediaId == key &&
                        MobsterSession.accountId.value == owner &&
                        MobsterSession.sessionGeneration.value == generation
                    var mediaOwned by remember(player, key) { mutableStateOf(false) }
                    var duration by remember(player, key) { mutableLongStateOf(0L) }
                    var isPlaying by remember(player, key) { mutableStateOf(false) }
                    var buffering by remember(player, key) { mutableStateOf(true) }
                    var seekable by remember(player, key) { mutableStateOf(false) }
                    var speed by remember(player, key) { mutableFloatStateOf(1f) }
                    var muted by remember(player, key) { mutableStateOf(false) }
                    var captionTracks by remember(player, key) { mutableStateOf(false) }
                    var captionsEnabled by remember(player, key) { mutableStateOf(false) }
                    DisposableEffect(player, url) {
                        val listener = object : Player.Listener {
                            override fun onPlayerError(error: PlaybackException) {
                                if (ownsMedia()) failed = true
                            }
                        }
                        player.addListener(listener)
                        player.setPlaybackSpeed(1f)
                        player.setMediaSource(MediaPlaybackCache.accountScopedSourceFactory(context,
                            sessionGeneration = generation).createMediaSource(MediaItem.Builder().setMediaId(key).setUri(url).setMimeType(mime).build()), position)
                        mediaOwned = ownsMedia()
                        player.prepare()
                        player.play()
                        onDispose {
                            player.removeListener(listener)
                            if (ownsMedia()) position = player.currentPosition.coerceAtLeast(0L)
                        }
                    }
                    LaunchedEffect(player, key, url) {
                        while (true) {
                            mediaOwned = ownsMedia()
                            if (mediaOwned) {
                                position = player.currentPosition.coerceAtLeast(0L)
                                duration = player.duration.takeIf { it > 0L } ?: 0L
                                isPlaying = player.playWhenReady && player.playbackState != Player.STATE_ENDED
                                buffering = player.playbackState == Player.STATE_BUFFERING
                                seekable = player.isCurrentMediaItemSeekable && duration > 0L
                                speed = player.playbackParameters.speed
                                muted = player.volume == 0f
                                captionTracks = player.currentTracks.groups.any {
                                    it.type == C.TRACK_TYPE_TEXT && it.isSupported && it.length > 0
                                }
                                captionsEnabled = captionTracks &&
                                    C.TRACK_TYPE_TEXT !in player.trackSelectionParameters.disabledTrackTypes
                            }
                            delay(250)
                        }
                    }
                    AndroidView(factory = { PlayerView(it).apply {
                        useController = false
                        configureMobsterSubtitleStyle(18f)
                        setShutterBackgroundColor(android.graphics.Color.BLACK)
                        setBackgroundColor(android.graphics.Color.BLACK)
                        setKeepContentOnPlayerReset(false)
                        resizeMode = androidx.media3.ui.AspectRatioFrameLayout.RESIZE_MODE_FIT
                    } }, update = {
                        it.useController = false
                        if (mediaOwned && ownsMedia()) MobsterVideoSurface.attach(it, player, MobsterVideoSurface.Role.RESTRICTED)
                        else MobsterVideoSurface.detach(it)
                    }, modifier = Modifier.fillMaxSize(), onRelease = { MobsterVideoSurface.detach(it) })
                    if (buffering) CircularProgressIndicator(Modifier.size(24.dp), color = Color.White)
                    MobsterInlinePlayerControls(mediaKey = key, isPlaying = isPlaying,
                        positionMs = position, durationMs = duration, seekEnabled = seekable,
                        buffering = buffering,
                        onPlayPause = {
                            if (ownsMedia()) {
                                if (player.playWhenReady && player.playbackState != Player.STATE_ENDED) player.pause()
                                else {
                                    if (player.playbackState == Player.STATE_ENDED) player.seekTo(0L)
                                    player.play()
                                }
                                isPlaying = player.playWhenReady && player.playbackState != Player.STATE_ENDED
                            }
                        },
                        onSeek = { target ->
                            if (ownsMedia() && player.isCurrentMediaItemSeekable) {
                                player.seekTo(target)
                                position = target
                            }
                        }, modifier = Modifier.fillMaxSize()) { visible, reveal ->
                        // Keep the common settings row clear of the carousel's index badge.
                        MobsterPlayerTopActions(controlsVisible = visible,
                            captionsEnabled = captionsEnabled, showPlayerMenu = true,
                            showCaptions = captionTracks,
                            onToggleCaptions = {
                                if (ownsMedia() && captionTracks) {
                                    reveal()
                                    player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                                        .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, captionsEnabled).build()
                                    captionsEnabled = !captionsEnabled
                                }
                            }, onOpenMenu = reveal,
                            modifier = Modifier.align(Alignment.TopEnd)
                                .padding(top = 4.dp, end = if (count > 1) 64.dp else 4.dp)) { close ->
                            Text("Playback speed", Modifier.padding(horizontal = 20.dp, vertical = 8.dp),
                                style = MaterialTheme.typography.titleMedium)
                            listOf(.5f, .75f, 1f, 1.25f, 1.5f, 2f).forEach { rate ->
                                DropdownMenuItem(text = { Text("${rate}×") },
                                    trailingIcon = { if (speed == rate) Icon(Icons.Outlined.Check, null) },
                                    onClick = { if (ownsMedia()) { player.setPlaybackSpeed(rate); speed = rate }; close() })
                            }
                            DropdownMenuItem(text = { Text(if (muted) "Unmute" else "Mute") },
                                onClick = { if (ownsMedia()) { player.volume = if (muted) 1f else 0f; muted = !muted }; close() })
                        }
                    }
                }
            }
        }
    }
}
