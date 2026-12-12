package com.inzyhere.universalvideoextractor

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.items as columnItems
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items as gridItems
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Clear
import androidx.compose.material.icons.outlined.Movie
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

private data class UnifiedCatalogueSourceItem(
    val title: String,
    val creator: String,
    val source: String,
    val licence: String,
    val playUrl: String,
    val thumbnailUrl: String,
    val sourceUrl: String = "",
    val licenceUrl: String = ""
)

@Composable
internal fun StremioCatalogueScreen(
    onBack: () -> Unit,
    initialType: String = "movie",
    initialQuery: String = "",
    onPlayArchive: (String, String, String) -> Unit
) {
    val discovery = remember { StremioCatalogueDiscovery() }
    val context = LocalContext.current
    val uriHandler = LocalUriHandler.current
    val scope = rememberCoroutineScope()
    var contentType by remember {
        mutableStateOf(initialType.takeIf { it in setOf("movie", "series", "anime") } ?: "movie")
    }
    var searchQuery by remember { mutableStateOf(initialQuery.trim().take(160)) }
    var catalogues by remember { mutableStateOf(emptyList<StremioAddonManifest.Catalog>()) }
    var selectedCatalog by remember { mutableStateOf<StremioAddonManifest.Catalog?>(null) }
    var catalogItems by remember { mutableStateOf(emptyList<StremioCatalogApi.CatalogItem>()) }
    var selectedItem by remember { mutableStateOf<StremioCatalogApi.CatalogItem?>(null) }
    var selectedSeason by remember(selectedItem?.id) { mutableStateOf<Int?>(null) }
    var metadata by remember { mutableStateOf<StremioCatalogApi.Metadata?>(null) }
    var loadingCatalogues by remember { mutableStateOf(true) }
    var loadingItems by remember { mutableStateOf(false) }
    var loadingMetadata by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var archiveItems by remember { mutableStateOf(emptyList<InternetArchiveMovieDiscovery.Item>()) }
    var archiveLoading by remember { mutableStateOf(false) }
    var archiveError by remember { mutableStateOf<String?>(null) }
    var archiveDownload by remember { mutableStateOf<Triple<String, String, String>?>(null) }
    var peerTubeItems by remember { mutableStateOf(emptyList<PeerTubeMovieDiscovery.Item>()) }
    var peerTubeLoading by remember { mutableStateOf(false) }
    var peerTubeError by remember { mutableStateOf<String?>(null) }
    var commonsItems by remember { mutableStateOf(emptyList<WikimediaCommonsMovieDiscovery.Item>()) }
    var commonsLoading by remember { mutableStateOf(false) }
    var commonsError by remember { mutableStateOf<String?>(null) }
    var unifiedItems by remember { mutableStateOf(emptyList<UnifiedCatalogueSourceItem>()) }
    var unifiedLoading by remember { mutableStateOf(false) }
    var unifiedError by remember { mutableStateOf<String?>(null) }

    BackHandler(enabled = selectedItem != null) {
        selectedItem = null
        metadata = null
        error = null
    }

    LaunchedEffect(Unit) {
        loadingCatalogues = true
        error = null
        catalogueResult { discovery.availableCatalogues() }
            .onSuccess { catalogues = it }
            .onFailure {
                android.util.Log.w("MobsterCatalogue", "Catalogue manifest request failed", it)
                error = "Couldn't load Movies & Series. Check your connection and try again."
            }
        loadingCatalogues = false
    }

    LaunchedEffect(contentType, catalogues, searchQuery) {
        val matching = catalogues.filter { it.type == contentType }
        val preferSearch = contentType != "anime" || searchQuery.isNotBlank()
        val next = if (preferSearch) {
            matching.firstOrNull { "search" in it.extra } ?: matching.firstOrNull()
        } else {
            matching.firstOrNull { "search" !in it.extra } ?: matching.firstOrNull()
        }
        if (selectedCatalog?.type != contentType ||
            selectedCatalog?.id != next?.id
        ) selectedCatalog = next
        if (next == null) {
            catalogItems = emptyList()
            selectedItem = null
            metadata = null
            loadingItems = false
        }
    }

    LaunchedEffect(selectedCatalog, searchQuery) {
        val catalog = selectedCatalog ?: return@LaunchedEffect
        val term = searchQuery.trim()
        if (term.isBlank() && "search" in catalog.extra) {
            catalogItems = emptyList()
            error = null
            loadingItems = false
            return@LaunchedEffect
        }
        if (term.isNotBlank() && "search" !in catalog.extra) {
            catalogItems = emptyList()
            error = "Search isn't supported by this catalogue."
            loadingItems = false
            return@LaunchedEffect
        }
        if (term.isNotBlank()) kotlinx.coroutines.delay(320)
        loadingItems = true
        error = null
        selectedItem = null
        metadata = null
        catalogueResult {
            if (term.isBlank()) discovery.browse(catalog.type, catalog.id)
            else discovery.search(catalog.type, term)
        }
            .onSuccess { catalogItems = it }
            .onFailure {
                android.util.Log.w("MobsterCatalogue", "Catalogue request failed", it)
                error = "Couldn't load titles. Try again."
            }
        loadingItems = false
    }

    LaunchedEffect(selectedItem) {
        archiveItems = emptyList()
        archiveError = null
        archiveLoading = false
        peerTubeItems = emptyList()
        peerTubeError = null
        peerTubeLoading = false
        commonsItems = emptyList()
        commonsError = null
        commonsLoading = false
        unifiedItems = emptyList()
        unifiedError = null
        unifiedLoading = false
        archiveDownload = null
        val item = selectedItem ?: return@LaunchedEffect
        loadingMetadata = true
        metadata = null
        error = null
        catalogueResult { discovery.metadata(item.type, item.id) }
            .onSuccess { metadata = it }
            .onFailure {
                android.util.Log.w("MobsterCatalogue", "Title metadata request failed", it)
                error = "Couldn't load title details. Try again."
            }
        loadingMetadata = false
    }

    Column(
        Modifier.fillMaxSize().padding(horizontal = MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)
    ) {
        Row(
            Modifier.fillMaxWidth().padding(top = MobsterSpacing.xs),
            verticalAlignment = Alignment.CenterVertically
        ) {
            IconButton(onClick = {
                if (selectedItem != null) {
                    selectedItem = null
                    metadata = null
                    error = null
                } else onBack()
            }) {
                Icon(Icons.Outlined.ArrowBack, contentDescription = "Back")
            }
            Text(
                selectedItem?.name ?: "Movies, Series & Anime",
                modifier = Modifier.weight(1f),
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.SemiBold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }

        if (selectedItem == null) {
            Row(horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                FilterChip(
                    selected = contentType == "movie",
                    onClick = { contentType = "movie"; searchQuery = "" },
                    label = { Text("Movies") }
                )
                FilterChip(
                    selected = contentType == "series",
                    onClick = { contentType = "series"; searchQuery = "" },
                    label = { Text("Series") }
                )
                FilterChip(
                    selected = contentType == "anime",
                    onClick = { contentType = "anime"; searchQuery = "" },
                    label = { Text("Anime") }
                )
            }

            val searchAvailable = selectedCatalog?.extra?.contains("search") == true
            if (searchAvailable) {
                TextField(
                    value = searchQuery,
                    onValueChange = { searchQuery = it },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                    placeholder = { Text("Search titles") },
                    leadingIcon = { Icon(Icons.Outlined.Search, contentDescription = null) },
                    trailingIcon = {
                        if (searchQuery.isNotBlank()) {
                            IconButton(onClick = { searchQuery = "" }) {
                                Icon(Icons.Outlined.Clear, contentDescription = "Clear search")
                            }
                        }
                    },
                    colors = TextFieldDefaults.colors(
                        focusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                        unfocusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                        disabledContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                        focusedIndicatorColor = androidx.compose.ui.graphics.Color.Transparent,
                        unfocusedIndicatorColor = androidx.compose.ui.graphics.Color.Transparent
                    )
                )
            }

            val availableForType = catalogues.filter { it.type == contentType }
            if (availableForType.size > 1) {
                Row(
                    Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)
                ) {
                    availableForType.forEach { catalog ->
                        FilterChip(
                            selected = selectedCatalog?.id == catalog.id,
                            onClick = { selectedCatalog = catalog },
                            label = { Text(catalog.name, maxLines = 1) }
                        )
                    }
                }
            }

            when {
                loadingCatalogues || loadingItems -> CatalogueLoading()
                error != null -> CatalogueError(error.orEmpty()) {
                    scope.launch {
                        error = null
                        if (catalogues.isEmpty()) {
                            loadingCatalogues = true
                            catalogueResult { discovery.availableCatalogues() }
                                .onSuccess { catalogues = it }
                                .onFailure {
                                    android.util.Log.w("MobsterCatalogue", "Catalogue retry failed", it)
                                    error = "Couldn't load Movies & Series. Check your connection and try again."
                                }
                            loadingCatalogues = false
                        } else {
                            val catalog = selectedCatalog
                            if (catalog != null) {
                                loadingItems = true
                                catalogueResult {
                                    val term = searchQuery.trim()
                                    if (term.isBlank()) discovery.browse(catalog.type, catalog.id)
                                    else discovery.search(catalog.type, term)
                                }.onSuccess { catalogItems = it }
                                    .onFailure {
                                        android.util.Log.w("MobsterCatalogue", "Catalogue retry failed", it)
                                        error = "Couldn't load titles. Try again."
                                    }
                                loadingItems = false
                            }
                        }
                    }
                }
                catalogItems.isEmpty() -> CatalogueEmpty()
                else -> LazyVerticalGrid(
                    columns = GridCells.Adaptive(minSize = 112.dp),
                    modifier = Modifier.fillMaxSize(),
                    contentPadding = PaddingValues(bottom = MobsterSpacing.xl),
                    horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.sm),
                    verticalArrangement = Arrangement.spacedBy(MobsterSpacing.md)
                ) {
                    gridItems(catalogItems, key = { it.type + ":" + it.id }) { item ->
                        Column(
                            Modifier.fillMaxWidth().clickable { selectedItem = item },
                            verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)
                        ) {
                            CatalogueArtwork(
                                imageUrl = item.poster,
                                title = item.name,
                                modifier = Modifier.fillMaxWidth().aspectRatio(2f / 3f)
                            )
                            Text(
                                item.name,
                                style = MaterialTheme.typography.titleSmall,
                                fontWeight = FontWeight.Medium,
                                maxLines = 2,
                                overflow = TextOverflow.Ellipsis
                            )
                            val year = item.releaseInfo.orEmpty()
                            if (year.isNotBlank()) Text(
                                year,
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 1
                            )
                        }
                    }
                }
            }
        } else {
            val selectedTitle = selectedItem!!
            when {
                loadingMetadata -> CatalogueLoading()
                metadata != null -> {
                    val details = metadata!!
                    LazyColumn(
                        modifier = Modifier.fillMaxSize(),
                        contentPadding = PaddingValues(bottom = MobsterSpacing.xl),
                        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.md)
                    ) {
                        item {
                            Row(
                                Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.md)
                            ) {
                                CatalogueArtwork(
                                    imageUrl = details.poster ?: selectedTitle.poster,
                                    title = details.name,
                                    modifier = Modifier.width(112.dp).aspectRatio(2f / 3f)
                                )
                                Column(
                                    Modifier.weight(1f),
                                    verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)
                                ) {
                                    Text(details.name, style = MaterialTheme.typography.titleLarge,
                                        fontWeight = FontWeight.SemiBold)
                                    Text(
                                        listOfNotNull(details.releaseInfo, selectedTitle.imdbRating?.let { "★ $it" })
                                            .joinToString(" · "),
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant
                                    )
                                    Text(
                                        if (details.type == "series") "Series" else "Movie",
                                        style = MaterialTheme.typography.labelMedium,
                                        color = MaterialTheme.colorScheme.primary
                                    )
                                }
                            }
                            details.description?.takeIf { it.isNotBlank() }?.let {
                                Text(it, style = MaterialTheme.typography.bodyMedium)
                            }
                            Text(
                                "Search across public video sources",
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.SemiBold
                            )
                            Text(
                                "Mobster checks Internet Archive, PeerTube and Wikimedia Commons together. Source and licence details stay visible.",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                            Button(
                                onClick = {
                                    scope.launch {
                                        unifiedLoading = true
                                        unifiedError = null
                                        unifiedItems = emptyList()
                                        val found = mutableListOf<UnifiedCatalogueSourceItem>()
                                        var failures = 0
                                        if (details.type == "movie") {
                                            catalogueResult { InternetArchiveMovieDiscovery.search(details.name) }
                                                .onSuccess { rows ->
                                                    found += rows.map { row ->
                                                        UnifiedCatalogueSourceItem(
                                                            title = row.title,
                                                            creator = row.creator,
                                                            source = "Internet Archive",
                                                            licence = "Open licence",
                                                            playUrl = row.pageUrl,
                                                            thumbnailUrl = row.thumbnailUrl
                                                        )
                                                    }
                                                }.onFailure { failures++ }
                                        }
                                        catalogueResult {
                                            PeerTubeMovieDiscovery.search(context = context, query = details.name)
                                        }.onSuccess { rows ->
                                            found += rows.map { row ->
                                                UnifiedCatalogueSourceItem(
                                                    title = row.title,
                                                    creator = row.channel,
                                                    source = "PeerTube",
                                                    licence = row.licence.ifBlank { "Licence not specified" },
                                                    playUrl = row.url,
                                                    thumbnailUrl = row.thumbnailUrl
                                                )
                                            }
                                        }.onFailure { failures++ }
                                        catalogueResult {
                                            WikimediaCommonsMovieDiscovery.search(context = context, query = details.name)
                                        }.onSuccess { rows ->
                                            found += rows.map { row ->
                                                UnifiedCatalogueSourceItem(
                                                    title = row.title,
                                                    creator = row.creator,
                                                    source = "Wikimedia Commons",
                                                    licence = row.licence,
                                                    playUrl = row.mediaUrl,
                                                    thumbnailUrl = row.thumbnailUrl,
                                                    sourceUrl = row.sourceUrl,
                                                    licenceUrl = row.licenceUrl
                                                )
                                            }
                                        }.onFailure { failures++ }
                                        unifiedItems = found.distinctBy { it.playUrl }
                                        if (found.isEmpty() && failures > 0) {
                                            unifiedError = "Public sources couldn't be reached. Try again."
                                        }
                                        unifiedLoading = false
                                    }
                                },
                                enabled = !unifiedLoading,
                                modifier = Modifier.fillMaxWidth()
                            ) {
                                Text(if (unifiedLoading) "Searching all sources…" else "Search all public sources")
                            }
                            if (unifiedLoading) {
                                Row(
                                    Modifier.fillMaxWidth().padding(vertical = MobsterSpacing.sm),
                                    horizontalArrangement = Arrangement.Center
                                ) { CircularProgressIndicator() }
                            }
                            unifiedError?.let { message ->
                                Text(message, color = MaterialTheme.colorScheme.error)
                                TextButton(onClick = {
                                    unifiedError = null
                                    unifiedItems = emptyList()
                                }) { Text("Dismiss") }
                            }
                            unifiedItems.forEach { item ->
                                Row(
                                    Modifier.fillMaxWidth().padding(vertical = MobsterSpacing.xs),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    CatalogueArtwork(
                                        imageUrl = item.thumbnailUrl,
                                        title = item.title,
                                        modifier = Modifier.size(width = 88.dp, height = 64.dp)
                                    )
                                    Spacer(Modifier.width(MobsterSpacing.sm))
                                    Column(
                                        Modifier.weight(1f),
                                        verticalArrangement = Arrangement.spacedBy(2.dp)
                                    ) {
                                        Text(item.title, fontWeight = FontWeight.Medium, maxLines = 2)
                                        Text(
                                            listOf(item.creator, item.source, item.licence)
                                                .filter { it.isNotBlank() }.joinToString(" · "),
                                            style = MaterialTheme.typography.bodySmall,
                                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            maxLines = 3
                                        )
                                        if (item.sourceUrl.isNotBlank() || item.licenceUrl.isNotBlank()) {
                                            Row(horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                                                if (item.sourceUrl.isNotBlank()) {
                                                    TextButton(onClick = { uriHandler.openUri(item.sourceUrl) }) {
                                                        Text("Source")
                                                    }
                                                }
                                                if (item.licenceUrl.isNotBlank()) {
                                                    TextButton(onClick = { uriHandler.openUri(item.licenceUrl) }) {
                                                        Text("Licence")
                                                    }
                                                }
                                            }
                                        }
                                    }
                                    Column(horizontalAlignment = Alignment.End) {
                                        TextButton(onClick = {
                                            onPlayArchive(item.playUrl, item.title, item.thumbnailUrl)
                                        }) { Text("Play") }
                                        TextButton(onClick = {
                                            archiveDownload = Triple(item.playUrl, item.title, item.thumbnailUrl)
                                        }) { Text("Download") }
                                    }
                                }
                            }
                            if (!unifiedLoading && unifiedItems.isEmpty() && unifiedError == null) {
                                Text(
                                    "Search to find matching videos across the available public sources.",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                            if (details.type == "series") {
                                Text("Episodes", style = MaterialTheme.typography.titleMedium,
                                    fontWeight = FontWeight.SemiBold)
                            }
                        }
                        if (details.type == "series") {
                            val seasons = details.videos.mapNotNull { it.season }.distinct().sorted()
                            if (seasons.size > 1) {
                                item {
                                    Row(
                                        Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                                        horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)
                                    ) {
                                        FilterChip(
                                            selected = selectedSeason == null,
                                            onClick = { selectedSeason = null },
                                            label = { Text("All seasons") }
                                        )
                                        seasons.forEach { season ->
                                            FilterChip(
                                                selected = selectedSeason == season,
                                                onClick = { selectedSeason = season },
                                                label = { Text("Season $season") }
                                            )
                                        }
                                    }
                                }
                            }
                            columnItems(
                                details.videos.filter { selectedSeason == null || it.season == selectedSeason },
                                key = { it.id }
                            ) { episode ->
                                Row(
                                    Modifier.fillMaxWidth().padding(vertical = MobsterSpacing.xs),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    CatalogueArtwork(
                                        imageUrl = episode.thumbnail,
                                        title = episode.title,
                                        modifier = Modifier.size(width = 104.dp, height = 64.dp)
                                    )
                                    Spacer(Modifier.width(MobsterSpacing.sm))
                                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                        Text(episode.title, style = MaterialTheme.typography.bodyMedium,
                                            fontWeight = FontWeight.Medium)
                                        Text(
                                            listOfNotNull(
                                                episode.season?.let { "Season $it" },
                                                episode.episode?.let { "Episode $it" },
                                                episode.released
                                            ).joinToString(" · "),
                                            style = MaterialTheme.typography.bodySmall,
                                            color = MaterialTheme.colorScheme.onSurfaceVariant
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
                error != null -> CatalogueError(error.orEmpty()) {
                    scope.launch {
                        loadingMetadata = true
                        error = null
                        catalogueResult { discovery.metadata(selectedTitle.type, selectedTitle.id) }
                            .onSuccess { metadata = it }
                            .onFailure {
                                android.util.Log.w("MobsterCatalogue", "Title metadata retry failed", it)
                                error = "Couldn't load title details. Try again."
                            }
                        loadingMetadata = false
                    }
                }
                else -> CatalogueEmpty()
            }
        }
    }

    archiveDownload?.let { item ->
        DownloadOptionsSheet(
            url = item.first,
            mediaTitle = item.second,
            thumbnailUrl = item.third,
            onDismiss = { archiveDownload = null }
        )
    }
}

private suspend inline fun <T> catalogueResult(
    crossinline block: suspend () -> T
): Result<T> = try {
    Result.success(block())
} catch (cancelled: CancellationException) {
    throw cancelled
} catch (failure: Exception) {
    Result.failure(failure)
}

@Composable
private fun CatalogueArtwork(
    imageUrl: String?,
    title: String,
    modifier: Modifier = Modifier
) {
    Box(
        modifier.clip(RoundedCornerShape(MobsterCorners.card))
            .background(MaterialTheme.colorScheme.surfaceVariant),
        contentAlignment = Alignment.Center
    ) {
        if (imageUrl.isNullOrBlank()) {
            Icon(Icons.Outlined.Movie, contentDescription = null,
                tint = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.size(28.dp))
        } else {
            AsyncImage(
                model = imageUrl,
                contentDescription = title,
                modifier = Modifier.fillMaxSize(),
                contentScale = ContentScale.Crop
            )
        }
    }
}

@Composable
private fun CatalogueLoading() {
    Box(Modifier.fillMaxWidth().padding(MobsterSpacing.xl), contentAlignment = Alignment.Center) {
        CircularProgressIndicator()
    }
}

@Composable
private fun CatalogueError(message: String, onRetry: () -> Unit) {
    Column(
        Modifier.fillMaxWidth().padding(MobsterSpacing.xl),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)
    ) {
        Text(message, style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        TextButton(onClick = onRetry) {
            Icon(Icons.Outlined.Refresh, contentDescription = null)
            Spacer(Modifier.width(MobsterSpacing.xs))
            Text("Try again")
        }
    }
}

@Composable
private fun CatalogueEmpty() {
    Column(
        Modifier.fillMaxWidth().padding(MobsterSpacing.xl),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)
    ) {
        Icon(Icons.Outlined.Movie, contentDescription = null,
            modifier = Modifier.size(36.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
        Text("Nothing here yet", style = MaterialTheme.typography.titleMedium)
        Text("There are no titles available in this catalogue.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}
