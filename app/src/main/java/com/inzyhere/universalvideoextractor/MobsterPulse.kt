package com.inzyhere.universalvideoextractor

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.sizeIn
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Bolt
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.key
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.delay
import java.util.UUID
import kotlinx.coroutines.launch
import java.time.Instant

private data class PulseChoice(val code: String, val label: String, val mark: String)

private val pulseChoices = listOf(
    PulseChoice("excited", "Excited", "🔥"),
    PulseChoice("amused", "Funny", "😂"),
    PulseChoice("surprised", "Whoa", "😮"),
    PulseChoice("curious", "Curious", "👀"),
    PulseChoice("confused", "Confused", "🤔"),
    PulseChoice("appreciative", "Appreciate", "🙌"),
    PulseChoice("disagreeing", "Disagree", "✋"),
    PulseChoice("frustrated", "Frustrated", "🤦")
)

private fun pulseChoice(code: String): PulseChoice =
    pulseChoices.firstOrNull { it.code == code } ?: PulseChoice(code, code, "•")

/**
 * Shared audience energy layer for eligible live streams being watched inside Mobster.
 *
 * Native aggregate snapshots are the temporary transport until the shared
 * realtime gateway is integrated; participation stays server-only. Mount only when the
 * player is displaying a live stream with a stable Mobster stream ID.
 */
@Composable
fun MobsterPulseOverlay(
    streamId: String,
    provider: String,
    providerStreamId: String,
    modifier: Modifier = Modifier,
    nativeRoomId: String? = null,
    compact: Boolean = false
) {
    val owner by MobsterSession.accountId.collectAsState()
    val account=owner ?: return
    key(account,streamId,provider,providerStreamId,nativeRoomId) {
        NativePulseOverlay(account,streamId,provider,providerStreamId,modifier,nativeRoomId,compact)
    }
}

@Composable
private fun NativePulseOverlay(owner: String, streamId: String, provider: String,
                               providerStreamId: String, modifier: Modifier, nativeRoomId: String?, compact: Boolean) {
    val api=remember { MobsterNativePulseApi(owner,streamId,provider,providerStreamId,nativeRoomId) }
    val mutex=remember { Mutex() }
    val subscription=remember { if(nativeRoomId!=null) MobsterRealtimeScope("pulse",nativeRoomId)
        else MobsterRealtimeScope("external_pulse",streamId,provider=provider,providerStreamId=providerStreamId) }
    MobsterRealtimeLease(owner,subscription)
    val realtime = MobsterRealtime.view.collectAsState().value
    val pushed=realtime.snapshots[subscription].takeIf { realtime.matchesCurrent(owner) && realtime.online }
    val latestPushed by androidx.compose.runtime.rememberUpdatedState(pushed)
    val lifecycle=LocalLifecycleOwner.current.lifecycle
    var resumed by remember(lifecycle) { mutableStateOf(lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) }
    DisposableEffect(lifecycle) {
        val observer=LifecycleEventObserver { _,_ ->
            resumed=lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    var moments by remember { mutableStateOf(emptyList<MobsterPulseMoment>()) }
    var clockNowMillis by remember { mutableStateOf(System.currentTimeMillis()) }
    val visibleMoments = moments.filter { moment ->
        val expiryMillis = runCatching { moment.expiresAt?.let { Instant.parse(it).toEpochMilli() } }.getOrNull()
        if (expiryMillis==null) pushed!=null && !moment.audienceVisible else expiryMillis > clockNowMillis
    }
    var compactMomentIndex by remember { mutableStateOf(0) }
    var startPickerVisible by remember { mutableStateOf(false) }
    var joinPickerMomentId by remember { mutableStateOf<String?>(null) }
    var joinedMomentIds by remember { mutableStateOf(emptySet<String>()) }
    var busy by remember { mutableStateOf(false) }
    var feedback by remember { mutableStateOf<String?>(null) }
    var available by remember { mutableStateOf(false) }
    var paused by remember { mutableStateOf(false) }
    var canManage by remember { mutableStateOf(false) }
    var pendingCreate by remember { mutableStateOf<Pair<String,String>?>(null) }
    val scope = rememberCoroutineScope()

    fun applySnapshot(snapshot: MobsterNativePulseApi.Snapshot) {
        if (MobsterSession.accountId.value != owner || !resumed) return
        moments=snapshot.moments
        joinedMomentIds=snapshot.joined
        paused=snapshot.paused
        canManage=snapshot.canManage
        available=true
    }
    suspend fun refresh() {
        if(latestPushed!=null) return
        val snapshot=api.snapshot()
        if(latestPushed==null) applySnapshot(snapshot)
    }
    LaunchedEffect(resumed,pushed) {
        if(!resumed || pushed==null || !realtime.matchesCurrent(owner)) return@LaunchedEffect
        mutex.withLock {
            if(!realtime.matchesCurrent(owner)) return@withLock
            try {
                if(pushed.isEmpty()) { moments=emptyList(); joinedMomentIds=emptySet(); available=false }
                else applySnapshot(api.decode(org.json.JSONObject(pushed)))
            } catch(cancelled:CancellationException) { throw cancelled }
            catch(_:Exception) { moments=emptyList(); joinedMomentIds=emptySet(); available=false }
        }
    }
    LaunchedEffect(resumed,moments.isNotEmpty()) {
        if (!resumed) {
            moments=emptyList()
            joinedMomentIds=emptySet()
            available=false
            return@LaunchedEffect
        }
        if (moments.isEmpty()) return@LaunchedEffect
        while (true) {
            clockNowMillis=System.currentTimeMillis()
            delay(1000)
        }
    }
    LaunchedEffect(resumed,pushed!=null) {
        if (!resumed || pushed!=null) return@LaunchedEffect
        moments=emptyList()
        joinedMomentIds=emptySet()
        available=false
        delay(REALTIME_SCOPE_FALLBACK_GRACE_MS)
        if (latestPushed!=null) return@LaunchedEffect
        while (true) {
            try { mutex.withLock { refresh() } }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) {
                moments=emptyList()
                joinedMomentIds=emptySet()
                available=false
            }
            delay(if (available) 5000 else 15000)
        }
    }
    val audienceSize = visibleMoments.sumOf { it.participantCount }.coerceIn(0, 40)
    val energyAlpha by animateFloatAsState(
        targetValue = if (audienceSize == 0) 0f else (0.035f + audienceSize / 40f * 0.105f),
        animationSpec = tween(durationMillis = 700),
        label = "pulseAudienceEnergy"
    )
    val dominantExpression = visibleMoments.flatMap { it.expressionCounts.entries }
        .groupBy { it.key }
        .mapValues { (_, entries) -> entries.sumOf { it.value } }
        .maxByOrNull { it.value }?.key
    val energyColor = when (dominantExpression) {
        "excited" -> MobsterPalette.BrandRed
        "amused" -> MobsterPalette.BrandRed
        "surprised" -> MobsterPalette.BrandRed
        "curious" -> MobsterPalette.BrandRed
        "confused" -> MobsterPalette.BrandRed
        "appreciative" -> MobsterPalette.BrandRed
        "disagreeing" -> MobsterPalette.BrandRed
        "frustrated" -> MobsterPalette.BrandRed
        else -> MaterialTheme.colorScheme.primary
    }

    if (!resumed || !available) return

    fun sendExpression(expression: String, momentId: String? = null) {
        if (busy || paused) return
        busy = true
        feedback = null
        scope.launch {
            try {
                mutex.withLock {
                    if (momentId == null) {
                        val id=pendingCreate?.takeIf { it.first==expression }?.second ?: UUID.randomUUID().toString()
                        pendingCreate=expression to id
                        api.create(id,expression)
                        pendingCreate=null
                        startPickerVisible=false
                    } else {
                        api.join(momentId,expression)
                        joinPickerMomentId=null
                    }
                    refresh()
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { feedback="Pulse couldn't be confirmed. Retry." }
            finally { busy=false }
        }
    }

    Box(modifier = modifier.fillMaxSize()) {
        // Peripheral audience-energy field: the crowd is felt around the frame,
        // while the central action, faces and captions remain unobstructed.
        if (energyAlpha > 0f) {
            Canvas(Modifier.fillMaxSize()) {
                val baseRadius = size.height * 0.30f
                for (layer in 0..2) {
                    val radius = baseRadius + layer * 24.dp.toPx()
                    val alpha = energyAlpha * (0.52f - layer * 0.12f)
                    drawCircle(
                        color = energyColor.copy(alpha = alpha),
                        radius = radius,
                        center = Offset(-size.width * 0.13f, size.height * 0.52f),
                        style = Stroke(width = (2.5f - layer * 0.45f).dp.toPx())
                    )
                    drawCircle(
                        color = energyColor.copy(alpha = alpha),
                        radius = radius,
                        center = Offset(size.width * 1.13f, size.height * 0.52f),
                        style = Stroke(width = (2.5f - layer * 0.45f).dp.toPx())
                    )
                }
            }
        }
        Column(
            modifier = Modifier.align(Alignment.BottomStart).padding(start = 12.dp, end = 12.dp, bottom = if (compact) 8.dp else 62.dp, top = 8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            val shownMoments = if (compact && joinPickerMomentId != null)
                visibleMoments.filter { it.momentId == joinPickerMomentId }.take(1)
                else if (compact && visibleMoments.isNotEmpty()) listOf(visibleMoments[compactMomentIndex % visibleMoments.size])
                else visibleMoments.take(4)
            shownMoments.forEach { moment ->
                val expressions = moment.expressionCounts.entries
                    .filter { it.value > 0 }
                    .sortedByDescending { it.value }
                    .take(4)
                Surface(
                    modifier = Modifier
                        .sizeIn(minHeight = MobsterTouchTarget.minimum, maxWidth = 300.dp)
                        .clickable(enabled = !busy, role = Role.Button) {
                            startPickerVisible=false
                            joinPickerMomentId = if (joinPickerMomentId == moment.momentId) null else moment.momentId
                        },
                    color = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = .94f),
                    contentColor = MaterialTheme.colorScheme.onSurface,
                    shape = RoundedCornerShape(24.dp),
                    shadowElevation = 0.dp
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 9.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(9.dp)
                    ) {
                        if (moment.audienceVisible) {
                            expressions.forEach { entry ->
                                val choice = pulseChoice(entry.key)
                                Text("${choice.mark} ${entry.value}", style = MaterialTheme.typography.labelLarge)
                            }
                            Text(
                                "${moment.participantCount} in this moment",
                                style = MaterialTheme.typography.labelSmall,
                                fontWeight = FontWeight.SemiBold
                            )
                        } else {
                            Text(
                                "Add to this moment",
                                style = MaterialTheme.typography.labelMedium,
                                fontWeight = FontWeight.SemiBold
                            )
                        }
                    }
                }
                if (joinPickerMomentId == moment.momentId) {
                    PulseExpressionPicker(
                        busy = busy,
                        onChoose = { sendExpression(it, moment.momentId) },
                        onLeave = if (moment.momentId in joinedMomentIds) {
                            {
                                scope.launch {
                                    busy = true
                                    try {
                                        mutex.withLock {
                                            api.leave(moment.momentId)
                                            joinPickerMomentId=null
                                            refresh()
                                        }
                                    } catch (cancelled: CancellationException) { throw cancelled }
                                    catch (_: Exception) {
                                        feedback = "Couldn't confirm withdrawal."
                                    } finally { busy = false }
                                }
                            }
                        } else null
                    )
                }
            }

            if (startPickerVisible && !paused) {
                PulseExpressionPicker(busy = busy, onChoose = { sendExpression(it) })
            }

            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Surface(
                    modifier = Modifier.sizeIn(minHeight = MobsterTouchTarget.minimum).clickable(enabled = !busy && !paused, role = Role.Button) { joinPickerMomentId=null; startPickerVisible = !startPickerVisible },
                    color = MaterialTheme.colorScheme.primary,
                    contentColor = MaterialTheme.colorScheme.onPrimary,
                    shape = RoundedCornerShape(24.dp),
                    shadowElevation = 0.dp
                ) {
                    Row(Modifier.padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.xs),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xxs)) {
                        Icon(Icons.Outlined.Bolt, null, modifier = Modifier.size(20.dp))
                        Text(if (paused) "Pulse paused" else if (busy) "Sending…" else "Pulse",
                            style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold)
                    }
                }
                if (compact && visibleMoments.size > 1) TextButton(enabled = !busy, onClick = {
                    joinPickerMomentId=null
                    startPickerVisible=false
                    compactMomentIndex=(compactMomentIndex+1)%visibleMoments.size
                }) { Text("Other moments") }
                if (canManage) TextButton(enabled = !busy, onClick = {
                    busy=true
                    scope.launch {
                        try { mutex.withLock { api.pause(!paused); refresh() } }
                        catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { feedback="Couldn't update Pulse." }
                        finally { busy=false }
                    }
                }) { Text(if (paused) "Resume" else "Pause") }
                feedback?.let {
                    Surface(color = Color.Black.copy(alpha = 0.72f), shape = RoundedCornerShape(14.dp)) {
                        Text(it, modifier = Modifier.padding(horizontal = 9.dp, vertical = 7.dp),
                            color = Color.White, style = MaterialTheme.typography.labelSmall)
                    }
                }
            }
        }
    }
}

@Composable
private fun PulseExpressionPicker(
    busy: Boolean,
    onChoose: (String) -> Unit,
    onLeave: (() -> Unit)? = null
) {
    var showMoreFeelings by remember { mutableStateOf(false) }
    Surface(
        color = MaterialTheme.colorScheme.surface.copy(alpha = 0.94f),
        contentColor = MaterialTheme.colorScheme.onSurface,
        shape = RoundedCornerShape(20.dp),
        shadowElevation = 1.dp
    ) {
        Column(modifier = Modifier.padding(MobsterSpacing.sm), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
            Text("Add your expression", style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.SemiBold)
            Row(
                modifier = Modifier.horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                pulseChoices.take(4).forEach { choice ->
                    PulseChoiceChip(choice, busy, onChoose)
                }
            }
            if (showMoreFeelings) {
                Row(
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    pulseChoices.drop(4).forEach { choice ->
                        PulseChoiceChip(choice, busy, onChoose)
                    }
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                TextButton(onClick = { showMoreFeelings = !showMoreFeelings }, enabled = !busy) {
                    Text(if (showMoreFeelings) "Fewer feelings" else "More feelings")
                }
                if (onLeave != null) {
                    TextButton(onClick = onLeave, enabled = !busy) {
                        Text("Leave moment", color = MaterialTheme.colorScheme.error)
                    }
                }
            }
        }
    }
}

@Composable
private fun PulseChoiceChip(
    choice: PulseChoice,
    busy: Boolean,
    onChoose: (String) -> Unit
) {
    Surface(
        modifier = Modifier.sizeIn(minWidth = MobsterTouchTarget.minimum, minHeight = MobsterTouchTarget.minimum)
            .clickable(enabled = !busy, role = Role.Button) { onChoose(choice.code) },
        color = MaterialTheme.colorScheme.secondaryContainer,
        contentColor = MaterialTheme.colorScheme.onSecondaryContainer,
        shape = RoundedCornerShape(14.dp)
    ) {
        Column(
            modifier = Modifier.padding(horizontal = 9.dp, vertical = 7.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(2.dp)
        ) {
            Text(choice.mark, style = MaterialTheme.typography.titleMedium)
            Text(choice.label, style = MaterialTheme.typography.labelSmall, maxLines = 1)
        }
    }
}
