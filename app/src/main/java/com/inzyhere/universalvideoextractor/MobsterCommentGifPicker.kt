package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Search
import androidx.compose.ui.Alignment
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.collect
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import coil.ImageLoader
import coil.compose.AsyncImage
import coil.request.CachePolicy
import coil.request.ImageRequest
import java.io.IOException
import kotlinx.coroutines.CancellationException
import org.json.JSONObject

private const val GifPath = "/community/comment-gifs"
private val GifHosts = mapOf(
    "klipy" to setOf("static.klipy.com", "static1.klipy.com", "static2.klipy.com"),
    "gifs_so" to setOf("media.gifs.so"),
)

internal data class MobsterGif(
    val provider: String,
    val id: String,
    val title: String,
    val url: String,
    val previewUrl: String,
    val attribution: String,
    val searchQuery: String = "",
) {
    fun reference(includeDelivery: Boolean = false) = JSONObject().put("provider", provider).put("id", id).apply {
        if (includeDelivery && provider == "klipy") put("delivery", JSONObject()
            .put("url", url).put("previewUrl", previewUrl)
            .put("title", title.take(320)).put("attribution", attribution.take(320)))
    }
}

internal fun JSONObject.gifOrNull(): MobsterGif? {
    val provider = optString("provider")
    val hosts = GifHosts[provider] ?: return null
    val id = optString("id").takeIf { it.matches(Regex("[A-Za-z0-9_-]{1,180}")) } ?: return null
    fun media(key: String): String? = optString(key).takeIf { value ->
        if (value.length !in 1..2048 || value.any { it.code < 33 }) return@takeIf false
        val url = Uri.parse(value)
        val path = url.path.orEmpty().lowercase(java.util.Locale.ROOT)
        val extensions = if (key == "url") setOf(".gif", ".webp") else setOf(".gif", ".webp", ".jpg", ".jpeg", ".png")
        url.scheme == "https" && url.encodedAuthority in hosts && url.fragment == null &&
            extensions.any { path.endsWith(it) }
    }
    val full = media("url") ?: return null
    return MobsterGif(provider, id, optString("title", "Reaction GIF"),
        full, media("previewUrl") ?: full, optString("attribution"))
}

// Only the provider's exact, validated original links are used. Legacy rows
// contain IDs alone and are resolved independently with the Items endpoint.
internal fun JSONObject.gifFromReference(): MobsterGif? {
    val delivery = optJSONObject("delivery") ?: return null
    if (optString("provider") != "klipy") return null
    return JSONObject(delivery.toString()).put("provider", optString("provider"))
        .put("id", optString("id")).gifOrNull()
}

/** A deliberately separate restricted transport: GIF provider URLs cannot
 * escape the allowlist or persist to disk. Reuse the same client across sheets. */
private object MobsterRestrictedGifImages {
    @Volatile private var instance:ImageLoader?=null
    fun get(context:android.content.Context):ImageLoader=instance ?: synchronized(this) {
        instance ?: ImageLoader.Builder(context.applicationContext)
            .okHttpClient(okhttp3.OkHttpClient.Builder()
                .followRedirects(false)
                .followSslRedirects(false)
                .addInterceptor { chain ->
                    val url=chain.request().url
                    if(!url.isHttps || url.port!=443 || GifHosts.values.none { url.host in it })
                        throw IOException("Unsupported GIF source")
                    chain.proceed(chain.request())
                }.build())
            .memoryCachePolicy(CachePolicy.DISABLED)
            .diskCachePolicy(CachePolicy.DISABLED)
            .components { add(coil.decode.ImageDecoderDecoder.Factory()) }
            .build().also { instance=it }
    }
}
@Composable
internal fun rememberCommentGifLoader():ImageLoader {
    val context=LocalContext.current.applicationContext
    return remember(context) { MobsterRestrictedGifImages.get(context) }
}

@Composable
internal fun MobsterGifImage(
    gif: MobsterGif, loader: ImageLoader, modifier: Modifier = Modifier, preview: Boolean = false,
    onLoaded: (() -> Unit)? = null, onUnavailable: (() -> Unit)? = null,
    onClick: (() -> Unit)? = null,
) {
    val context = LocalContext.current
    var failed by remember(gif, preview) { mutableStateOf(false) }
    var loaded by remember(gif, preview) { mutableStateOf(false) }
    var retry by remember(gif, preview) { mutableIntStateOf(0) }
    val model = remember(context, gif, preview, retry) {
        ImageRequest.Builder(context).data(if (preview && retry == 0) gif.previewUrl else gif.url)
            .diskCachePolicy(CachePolicy.DISABLED)
            .memoryCachePolicy(CachePolicy.DISABLED)
            .size(if (preview) 192 else 360)
            .build()
    }
    Surface(modifier.clip(RoundedCornerShape(10.dp)), color = MaterialTheme.colorScheme.surfaceVariant) {
        Box(Modifier.fillMaxSize().then(
            if (failed) Modifier.clickable { failed = false; loaded = false; retry++ }
            else if (loaded && onClick != null) Modifier.clickable(onClickLabel = "Post GIF comment") { onClick() }
            else Modifier), contentAlignment = Alignment.Center) {
            AsyncImage(model = model, imageLoader = loader, contentDescription = gif.title,
                contentScale = if (preview) ContentScale.Crop else ContentScale.Fit,
                modifier = Modifier.fillMaxSize(),
                onLoading = { loaded = false; failed = false },
                onSuccess = { loaded = true; failed = false; onLoaded?.invoke() },
                onError = {
                    loaded = false
                    if (preview && retry == 0 && gif.previewUrl != gif.url) retry++
                    else { failed = true; onUnavailable?.invoke() }
                })
            if (failed) Text("Retry", style = MaterialTheme.typography.labelMedium)
            else if (!loaded) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
        }
    }
}

@Composable
internal fun MobsterGifAttribution(gif: MobsterGif, picker: Boolean = false) {
    val credit = when {
        gif.provider == "klipy" && picker -> gif.attribution
        gif.provider == "klipy" && gif.attribution.isBlank() -> "GIF via KLIPY"
        gif.provider == "klipy" -> "${gif.attribution} · KLIPY"
        else -> gif.attribution
    }
    if (credit.isNotBlank()) Text(credit, maxLines = 1,
        style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

private suspend fun resolveCommentGif(owner: String, provider: String, id: String,
                                      useOwnerRecent: Boolean = false): MobsterGif? {
    return if (provider == "klipy") {
        MobsterKlipyClient.lookup(owner, listOf(id), useOwnerRecent).singleOrNull()
    } else MobsterSession.authenticated("GET",
        "$GifPath/item?provider=${Uri.encode(provider)}&id=${Uri.encode(id)}",
        expectedId = owner).optJSONObject("item")?.gifOrNull()
}

@Composable
internal fun MobsterCommentGifReference(
    owner: String, reference: JSONObject, loader: ImageLoader,
    onLoaded: (() -> Unit)? = null,
    useOwnerRecent: Boolean = false,
) {
    val activeOwner by MobsterSession.accountId.collectAsState()
    val provider = reference.optString("provider")
    val id = reference.optString("id")
    val supplied = reference.gifFromReference()
    var gif by remember(owner, provider, id, supplied) { mutableStateOf(supplied) }
    var failed by remember(owner, provider, id, supplied) { mutableStateOf(false) }
    var retry by remember(owner, provider, id) { mutableIntStateOf(0) }
    LaunchedEffect(owner, provider, id, activeOwner, supplied, retry) {
        gif = null
        failed = false
        if (activeOwner != owner) return@LaunchedEffect
        try {
            gif = (if (retry == 0 && supplied != null) supplied else resolveCommentGif(owner, provider, id, useOwnerRecent))
                .takeIf { MobsterSession.accountId.value == owner }
            failed = gif == null
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            failed = true
        }
    }
    if (activeOwner != owner) return
    gif?.let {
        MobsterGifImage(it, loader, Modifier.padding(top = 4.dp).size(150.dp, 108.dp),
            onLoaded = onLoaded, onUnavailable = { if (onLoaded == null && supplied == it && retry == 0) retry++ })
        MobsterGifAttribution(it)
    } ?: if (failed) TextButton(onClick = { retry++ }) { Text("GIF unavailable · Retry") }
    else Text("Loading GIF…", style = MaterialTheme.typography.labelSmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
private fun RecentGifTile(
    owner: String, reference: JSONObject, loader: ImageLoader, postBusy: Boolean,
    onPost: (MobsterGif) -> Unit,
) {
    val provider = reference.optString("provider")
    val id = reference.optString("id")
    var gif by remember(owner, provider, id) { mutableStateOf<MobsterGif?>(null) }
    var loaded by remember(owner, provider, id) { mutableStateOf(false) }
    LaunchedEffect(owner, provider, id) {
        try {
            gif = (reference.gifFromReference() ?: resolveCommentGif(owner, provider, id))
                .takeIf { MobsterSession.accountId.value == owner }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            gif = null
        } finally {
            loaded = true
        }
    }
    gif?.let { GifTile(it, loader, postBusy, onPost) }
        ?: Text(if (loaded) "GIF unavailable" else "Loading GIF…",
            style = MaterialTheme.typography.labelSmall, modifier = Modifier.aspectRatio(1.18f).padding(6.dp))
}

@Composable
private fun GifTile(gif: MobsterGif, loader: ImageLoader, postBusy: Boolean, onPost: (MobsterGif) -> Unit) {
    Column {
        MobsterGifImage(gif, loader, Modifier.aspectRatio(1.18f), preview = true,
            onClick = if (postBusy) null else ({ onPost(gif) }))
        MobsterGifAttribution(gif, picker = true)
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterCommentGifPicker(
    owner: String, loader: ImageLoader, postBusy: Boolean, postError: String,
    onDismiss: () -> Unit, onPost: (MobsterGif) -> Unit, onUseLocalFile: () -> Unit,
) {
    val activeOwner by MobsterSession.accountId.collectAsState()
    val sessionGeneration by MobsterSession.sessionGeneration.collectAsState()
    var typed by remember(owner, sessionGeneration) { mutableStateOf("") }
    var submitted by remember(owner, sessionGeneration) { mutableStateOf("") }
    var recent by remember(owner, sessionGeneration) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var results by remember(owner, sessionGeneration) { mutableStateOf<List<MobsterGif>>(emptyList()) }
    var resultSource by remember(owner, sessionGeneration) { mutableStateOf("") }
    var recentResolved by remember(owner, sessionGeneration) { mutableStateOf<List<MobsterGif>>(emptyList()) }
    val gridState = rememberLazyGridState()
    var enabled by remember(owner, sessionGeneration) { mutableStateOf(false) }
    var busy by remember(owner, sessionGeneration) { mutableStateOf(true) }
    var failed by remember(owner, sessionGeneration) { mutableStateOf(false) }
    var retry by remember(owner, sessionGeneration) { mutableIntStateOf(0) }
    var page by remember(owner, sessionGeneration) { mutableIntStateOf(0) }
    var nextPage by remember(owner, sessionGeneration) { mutableStateOf<Int?>(null) }
    val focus = LocalFocusManager.current
    fun submit() {
        if (postBusy) return
        focus.clearFocus()
        val q = typed.trim()
        if (q == submitted && page == 0 && !failed) return
        recent = emptyList()
        recentResolved = emptyList()
        results = emptyList()
        submitted = q
        page = 0
        retry++
    }
    LaunchedEffect(owner, typed, activeOwner, sessionGeneration) {
        if (activeOwner != owner || typed.trim() == submitted) return@LaunchedEffect
        delay(450)
        if (activeOwner == owner && !postBusy) {
            recent = emptyList()
            recentResolved = emptyList()
            results = emptyList()
            submitted = typed.trim()
            page = 0
            retry++
            gridState.scrollToItem(0)
        }
    }
    LaunchedEffect(owner, submitted, page, retry, activeOwner, sessionGeneration) {
        if (activeOwner != owner) return@LaunchedEffect
        busy = true
        failed = false
        nextPage = null
        if (page == 0) {
            recent = emptyList()
            results = emptyList()
            resultSource = ""
            recentResolved = emptyList()
        }
        try {
            // Mobster sends references, original links and rollout state only. Every KLIPY API call
            // (search, trending, lookup) originates directly on this client.
            val history = MobsterSession.authenticated("GET", "$GifPath/recent", expectedId = owner)
            enabled = history.optBoolean("enabled")
            if (!enabled) { results = emptyList(); return@LaunchedEffect }
            val source = history.optString("source")
            if (page > 0 && source != resultSource) { page = 0; return@LaunchedEffect }
            resultSource = source
            if (submitted.isEmpty() && page == 0) {
                val rows = history.getJSONArray("items")
                val refs = (0 until minOf(rows.length(), 12)).mapNotNull { rows.optJSONObject(it) }
                    .filter { it.optString("provider") == source }
                if (refs.isNotEmpty()) {
                    if (source == "klipy") {
                        val known = refs.mapNotNull { it.gifFromReference() }.associateBy { it.id }
                        val missing = refs.map { it.optString("id") }.filter { it !in known }
                        val fetched = try {
                            if (missing.isEmpty()) emptyList() else MobsterKlipyClient.lookup(owner, missing, useOwnerRecent = true)
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { emptyList() }
                        val resolved = known + fetched.associateBy { it.id }
                        recentResolved = refs.mapNotNull { resolved[it.optString("id")] }
                    } else {
                        recent = refs
                    }
                }
            }
            if (source == "klipy") {
                val data = MobsterKlipyClient.search(owner, submitted, page)
                if (data == null) {
                    enabled = false
                    results = emptyList()
                    recent = emptyList()
                    recentResolved = emptyList()
                    return@LaunchedEffect
                }
                results = results + data.items
                nextPage = data.nextPage
            } else {
                val data = MobsterSession.authenticated("GET",
                    "$GifPath/search?q=${Uri.encode(submitted)}&page=$page", expectedId = owner)
                enabled = data.optBoolean("enabled")
                if (!enabled) { results = emptyList(); return@LaunchedEffect }
                if (data.optString("source") != source) { page = 0; retry++; return@LaunchedEffect }
                val rows = data.getJSONArray("items")
                val batch = (0 until rows.length()).mapNotNull { rows.optJSONObject(it)?.gifOrNull() }
                    .filter { it.provider == source }
                results = (results + batch).distinctBy { it.id }
                nextPage = if (data.isNull("nextPage")) null else data.getInt("nextPage")
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            failed = true
        } finally {
            busy = false
        }
    }
    LaunchedEffect(gridState, nextPage, busy, postBusy) {
        val target = nextPage ?: return@LaunchedEffect
        if (busy || postBusy) return@LaunchedEffect
        snapshotFlow {
            val visible = gridState.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: -1
            val total = gridState.layoutInfo.totalItemsCount
            gridState.isScrollInProgress && total > 0 && visible >= total - 3
        }.distinctUntilChanged().collect { nearEnd ->
            if (nearEnd && !busy && !postBusy && nextPage == target) page = target
        }
    }
    if (activeOwner != owner) return
    ModalBottomSheet(sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true), onDismissRequest = { if (!postBusy) onDismiss() },
        containerColor = MaterialTheme.colorScheme.background) {
        Column(Modifier.fillMaxWidth().fillMaxHeight(.82f).padding(horizontal = 16.dp).imePadding().navigationBarsPadding(),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("GIF", style = MaterialTheme.typography.titleLarge)
            if (enabled) TextField(
                value = typed,
                onValueChange = {
                    if (it.length <= 100) {
                        typed = it
                        if (it.isBlank() && submitted.isNotEmpty()) {
                            submitted = ""
                            page = 0
                            results = emptyList()
                        }
                    }
                },
                enabled = !postBusy, modifier = Modifier.fillMaxWidth(), singleLine = true,
                placeholder = { Text(if (resultSource == "klipy") "Search KLIPY" else "Search GIFs") },
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { submit() }),
                leadingIcon = { Icon(Icons.Outlined.Search, contentDescription = null) },
                trailingIcon = { if (typed.isNotEmpty()) IconButton(enabled = !postBusy, onClick = { typed = "" }) {
                    Icon(Icons.Outlined.Close, "Clear search")
                } })
            if (enabled && resultSource == "klipy") Text("Powered by KLIPY · search and GIF delivery are provided by KLIPY",
                style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            if (busy || postBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (postError.isNotBlank()) Text(postError, color = MaterialTheme.colorScheme.error)
            if (failed) Row {
                Text("GIFs aren't available right now.", Modifier.weight(1f))
                TextButton(enabled = !postBusy, onClick = { retry++ }) { Text("Retry") }
            } else if (!busy && results.isEmpty() && recent.isEmpty() && recentResolved.isEmpty()) {
                Text(if (!enabled) "Online GIFs aren't available yet." else "No GIFs found.",
                    style = MaterialTheme.typography.bodyMedium)
            }
            LazyVerticalGrid(columns = GridCells.Adaptive(95.dp),
                state = gridState, modifier = Modifier.fillMaxWidth().weight(1f),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)) {
                val unavailableForSelection = postBusy || typed.trim() != submitted
                if (recent.isNotEmpty() || recentResolved.isNotEmpty()) {
                    item(span = { GridItemSpan(maxLineSpan) }) {
                        Text("Recently used", style = MaterialTheme.typography.labelLarge)
                    }
                    items(recent, key = { "recent:${it.optString("provider")}:${it.optString("id")}" }) { ref ->
                        RecentGifTile(owner, ref, loader, unavailableForSelection, onPost)
                    }
                    items(recentResolved, key = { "recent:${it.provider}:${it.id}" }) { gif ->
                        GifTile(gif, loader, unavailableForSelection, onPost)
                    }
                }
                if (results.isNotEmpty()) {
                    item(span = { GridItemSpan(maxLineSpan) }) {
                        Text(if (submitted.isBlank()) "Trending" else "Search results", style = MaterialTheme.typography.labelLarge)
                    }
                    // Keep provider search order and duplicates intact.
                    items(results) { gif -> GifTile(gif, loader, unavailableForSelection, onPost) }
                }
                nextPage?.let { n -> item(span = { GridItemSpan(maxLineSpan) }) {
                    TextButton(enabled = !busy && !postBusy, onClick = { page = n }) { Text("Load more") }
                } }
            }
            TextButton(enabled = !postBusy, onClick = onUseLocalFile) { Text("Use a GIF file") }
        }
    }
}
