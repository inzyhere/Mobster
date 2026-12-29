package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.Dp
import coil.compose.AsyncImage
import coil.request.CachePolicy
import coil.request.ImageRequest
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun MobsterProfileAvatar(owner: String, asset: String?, size: Dp = 56.dp) {
    val context = LocalContext.current
    val activeOwner = MobsterSession.accountId.collectAsState().value
    val generation = MobsterSession.sessionGeneration.collectAsState().value
    var source by remember(owner, asset, activeOwner, generation) { mutableStateOf<String?>(null) }
    var cacheKey by remember(owner, asset, activeOwner, generation) { mutableStateOf<String?>(null) }
    LaunchedEffect(owner, asset, activeOwner, generation) {
        source = null
        cacheKey = null
        if (asset != null && activeOwner == owner) {
            try {
                val grant = MobsterCommunityMedia.previewGrant(owner, asset, asset = true)
                if (grant.optString("mediaType") == "image" && grant.optString("assetId") == asset &&
                    MobsterSession.accountId.value == owner && MobsterSession.sessionGeneration.value == generation) {
                    val url = grant.getString("url")
                    // Reuse decoded immutable bytes only after fresh server authorization.
                    cacheKey = mobsterImmutableImageKey(owner, generation, asset, url, "avatar")
                    source = url
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { /* placeholder on unavailable photo */ }
        }
    }
    Surface(shape = CircleShape, color = MaterialTheme.colorScheme.surfaceVariant,
        modifier = Modifier.size(size)) {
        Box(contentAlignment = Alignment.Center) {
            Icon(Icons.Outlined.Person, contentDescription = null, modifier = Modifier.size(size * .5f))
            // The source is reset when owner or observed session generation changes.
            if (activeOwner == owner) source?.let {
                AsyncImage(model = ImageRequest.Builder(context).data(it).size(168)
                    .diskCachePolicy(CachePolicy.DISABLED).apply {
                        val immutable = cacheKey
                        if (immutable != null) memoryCacheKey(immutable).memoryCachePolicy(CachePolicy.ENABLED)
                        else memoryCachePolicy(CachePolicy.DISABLED)
                    }.build(),
                    contentDescription = "Profile photo", modifier = Modifier.fillMaxSize().clip(CircleShape),
                    contentScale = ContentScale.Crop)
            }
        }
    }
}

@Composable
internal fun MobsterNativeCreatorAssets(owner: String, creator: String, onBack: () -> Unit) {
    val scope = rememberCoroutineScope()
    var rows by remember(owner, creator) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var cursor by remember(owner, creator) { mutableStateOf<String?>(null) }
    var busy by remember(owner, creator) { mutableStateOf(true) }
    var error by remember(owner, creator) { mutableStateOf("") }

    suspend fun load(next: String? = null) {
        val result = MobsterSession.authenticated("GET",
            "/community/profiles/" + Uri.encode(creator) + "/assets?limit=20" +
                (next?.let { "&cursor=" + Uri.encode(it) } ?: ""), expectedId = owner)
        if (MobsterSession.accountId.value != owner) return
        val array = result.getJSONArray("items")
        val page = List(array.length()) { array.getJSONObject(it) }
        rows = if (next == null) page else (rows + page).distinctBy { it.getString("assetId") }
        cursor = if (result.isNull("nextCursor")) null else result.getString("nextCursor")
    }
    LaunchedEffect(owner, creator) {
        try { load() }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { error = "Could not load creator media." }
        finally { busy = false }
    }
    fun reload(next: String? = null) {
        if (busy || MobsterSession.accountId.value != owner) return
        busy = true
        error = ""
        scope.launch {
            try { load(next) }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { error = "Could not load creator media." }
            finally { busy = false }
        }
    }
    Column(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            TextButton(onClick = onBack) { Text("Back") }
            TextButton(enabled = !busy, onClick = { reload() }) { Text("Refresh") }
        }
        Text("Creator media", style = MaterialTheme.typography.headlineSmall)
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
        if (!busy && error.isBlank() && rows.isEmpty()) Text("No published media.")
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(rows, key = { it.getString("assetId") }) { row ->
                NativePostCard(owner, remember(row) { NativePost(row.put("creatorId", creator)) }) { all ->
                    rows = if (all) emptyList() else rows - row
                }
            }
            if (cursor != null) item {
                TextButton(enabled = !busy, onClick = { cursor?.let { reload(it) } }) { Text("Load more") }
            }
        }
    }
}
