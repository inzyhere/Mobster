package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.OpenInNew
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.util.Locale

internal data class PrimaryProviderRow(val id: String,val title: String,val creator: String,
                                       val sourcePage: String,val label: String)

internal object PrimaryProviderTopic {
    private val general = listOf("gaming","sports","music","comedy","technology","movies",
        "dance","food","travel","science","education","animation","fitness","animals","documentary","art")
    private val music = listOf("music","jazz","classical","rock","folk","hip hop","electronic","blues")
    fun choose(surface: String, explicit: String, affinity: JSONObject?, epoch: Long): String {
        val allowed = if(surface=="music") music else general
        fun matches(value: String, topic: String): Boolean =
            Regex("(?:^|[^a-z0-9])" + Regex.escape(topic) + "(?:$|[^a-z0-9])")
                .containsMatchIn(value.lowercase(Locale.ROOT))
        val selected = allowed.firstOrNull { matches(explicit,it) }
        val learned = allowed.map { topic ->
            val score = if (affinity == null) 0.0 else affinity.keys().asSequence()
                .filter { matches(it,topic) }
                .sumOf { affinity.optDouble(it,0.0).takeIf { n -> n.isFinite() }?.coerceIn(-12.0,12.0) ?: 0.0 }
            topic to score
        }.filter { it.second > 0.0 }.maxByOrNull { it.second }?.first
        val topic = selected ?: learned ?: allowed[Math.floorMod(epoch,allowed.size.toLong()).toInt()]
        return when(surface) {
            "live" -> "$topic live streams"
            "music" -> if(topic=="music") "music" else "$topic music"
            else -> "$topic videos"
        }
    }
}

/** Bounded supplemental page, not a second player queue. No personal history leaves the device.
 * One attempt per visible account/query/refresh generation; no automatic retries on rate limits. */
@Composable
internal fun rememberPrimaryProviderRows(owner: String?,surface: String,query: String,
                                         generation: Int,active: Boolean): List<PrimaryProviderRow> {
    val context = LocalContext.current
    var rows by remember(owner,surface,query,generation) { mutableStateOf<List<PrimaryProviderRow>>(emptyList()) }
    var attempted by remember(owner,surface,query,generation) { mutableStateOf(false) }
    LaunchedEffect(owner,surface,query,generation,active) {
        if (!active || attempted) return@LaunchedEffect
        attempted = true
        try {
            val term = withContext(Dispatchers.IO) {
                PrimaryProviderTopic.choose(surface,query,FeedEngagement.profile(context).optJSONObject("topic_affinity"),
                    System.currentTimeMillis()/1_800_000L)
            }
            val sources = when(surface) {
                "home" -> listOf(MobsterProviderFeedApi.Source.HOME_VIDEO,MobsterProviderFeedApi.Source.OPEN_MUSIC)
                "live" -> listOf(MobsterProviderFeedApi.Source.LIVE_VIDEO)
                "music" -> listOf(MobsterProviderFeedApi.Source.OPEN_MUSIC)
                else -> emptyList()
            }
            if (sources.isEmpty()) return@LaunchedEffect
            val lanes = sources.map { source ->
                MobsterProviderFeedApi.Lane(source,if (surface=="home" && source==MobsterProviderFeedApi.Source.OPEN_MUSIC)
                    term.removeSuffix(" videos")+" music" else term)
            }
            val page = MobsterProviderFeedApi.combined(owner,lanes,primary=true)
            if (MobsterSession.accountId.value != owner) return@LaunchedEffect
            rows = page.orderedRows.mapNotNull { (source,row) ->
                if (source==MobsterProviderFeedApi.Source.OPEN_MUSIC) {
                    MobsterMusicFeedApi.parseOpenRows(JSONArray().put(row)).firstOrNull()?.let {
                        PrimaryProviderRow(it.id,it.title,it.creator,it.sourcePage,"Openverse · Music")
                    }
                } else {
                    MobsterOpenVideoApi.parse(row,source)?.let {
                        PrimaryProviderRow(it.id,it.title,it.creator,it.sourcePage,
                            if (it.liveState=="none") "PeerTube · Video" else "PeerTube · ${it.liveState} (unverified)")
                    }
                }
            }.distinctBy { it.id }.distinctBy { it.sourcePage }.take(4)
        } catch (e: CancellationException) { throw e }
        catch (_: Exception) { /* Optional provider lanes must not block the primary feed. */ }
    }
    return rows
}

internal fun openPrimaryProviderSource(context: Context,url: String) {
    try { context.startActivity(Intent(Intent.ACTION_VIEW,Uri.parse(url))) }
    catch (_: android.content.ActivityNotFoundException) {
        Toast.makeText(context,"No browser available",Toast.LENGTH_SHORT).show()
    }
}

@Composable
internal fun PrimaryProviderShelf(rows: List<PrimaryProviderRow>, onOpen: (String)->Unit) {
    if(rows.isEmpty()) return
    Column(Modifier.fillMaxWidth().padding(horizontal=12.dp,vertical=8.dp)) {
        Text("Discover",style=MaterialTheme.typography.titleMedium)
        for (row in rows) key(row.id) {
            Row(Modifier.fillMaxWidth().clickable { onOpen(row.sourcePage) }.padding(vertical=8.dp),
                verticalAlignment=Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(row.title,maxLines=2,overflow=TextOverflow.Ellipsis,style=MaterialTheme.typography.titleSmall)
                    Text(listOf(row.creator,row.label,"Original source").filter { it.isNotBlank() }.joinToString(" · "),
                        maxLines=2,overflow=TextOverflow.Ellipsis,style=MaterialTheme.typography.labelSmall,
                        color=MaterialTheme.colorScheme.onSurfaceVariant)
                }
                IconButton(onClick={onOpen(row.sourcePage)}) { Icon(Icons.Outlined.OpenInNew,"Open source") }
            }
        }
    }
}
