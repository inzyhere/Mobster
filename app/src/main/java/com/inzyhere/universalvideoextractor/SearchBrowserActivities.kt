package com.inzyhere.universalvideoextractor

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Bundle
import android.os.Environment
import android.widget.Toast
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.CookieManager
import android.view.View
import android.view.ViewGroup
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.zIndex
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.work.Data
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.net.URL
import java.text.DecimalFormat



class SearchActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            var query by remember { mutableStateOf("") }
            val focus = remember { FocusRequester() }
            val keyboard = LocalSoftwareKeyboardController.current
            fun openSearch() {
                val raw = query.trim()
                if (raw.isBlank()) return
                val target = when {
                    raw.startsWith("https://", true) || raw.startsWith("http://", true) -> raw
                    android.util.Patterns.WEB_URL.matcher(raw).matches() -> "https://$raw"
                    else -> "https://www.google.com/search?q=" + android.net.Uri.encode(raw)
                }
                startActivity(android.content.Intent(this, BrowserActivity::class.java).putExtra(BrowserActivity.EXTRA_URL, target))
                finish()
                keyboard?.hide()
            }
            val dark = getSharedPreferences("vidzap_settings", 0).getBoolean("dark_mode", false)
            VidzapTheme(dark) {
                Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    Column(Modifier.fillMaxSize().padding(20.dp), verticalArrangement = Arrangement.spacedBy(22.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            IconButton(onClick = { finish() }) { Icon(Icons.Outlined.ArrowBack, "Back", modifier = Modifier.size(21.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.82f)) }
                            Text("Search the web", style = MaterialTheme.typography.titleLarge)
                        }
                        TextField(
                            value = query, onValueChange = { query = it }, modifier = Modifier.fillMaxWidth().focusRequester(focus),
                            placeholder = { Text("Search or enter website address") }, singleLine = true,
                            shape = RoundedCornerShape(20.dp),
                            colors = TextFieldDefaults.colors(
                                focusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                                unfocusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                                focusedIndicatorColor = Color.Transparent,
                                unfocusedIndicatorColor = Color.Transparent
                            ),
                            trailingIcon = {
                                IconButton(onClick = { openSearch() }, enabled = query.isNotBlank()) {
                                    Icon(Icons.Outlined.Search, "Search", tint = MaterialTheme.colorScheme.onSurface)
                                }
                            }, keyboardOptions = KeyboardOptions(imeAction = ImeAction.Go),
                            keyboardActions = KeyboardActions(onGo = { openSearch() })
                        )
                        Text("Enter a website address or search anything on Google.",
                            style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
            LaunchedEffect(Unit) { focus.requestFocus(); keyboard?.show() }
        }
    }
}

private data class BrowserChapter(val start: String, val title: String)
private data class BrowserMediaInfo(
    val title: String,
    val thumbnail: String,
    val duration: String,
    val uploader: String,
    val extractor: String,
    val subtitles: List<String>,
    val chapters: List<BrowserChapter>,
    val formats: List<VideoFormat>,
    val sourceUrl: String
)

@OptIn(ExperimentalMaterial3Api::class)
class BrowserActivity : ComponentActivity() {
    companion object { const val EXTRA_URL = "com.inzyhere.vidzap.BROWSER_URL" }
    private var pageView by mutableStateOf<WebView?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val startUrl = intent.getStringExtra(EXTRA_URL) ?: "https://www.google.com"
        setContent {
            val context = LocalContext.current
            val scope = rememberCoroutineScope()
            var address by remember { mutableStateOf(startUrl) }
            var detectedMediaUrl by remember { mutableStateOf("") }
            var showDownloadCard by remember { mutableStateOf(false) }
            var analyzing by remember { mutableStateOf(false) }
            var analysisMessage by remember { mutableStateOf("Media detected. Analyze this page to inspect available downloads.") }
            var mediaInfo by remember { mutableStateOf<BrowserMediaInfo?>(null) }
            var selectedFormat by remember { mutableStateOf("") }
            var requestHeadersJson by remember { mutableStateOf("{}") }

            fun navigate(raw: String) {
                val value = raw.trim()
                if (value.isBlank()) return
                val target = when {
                    value.startsWith("https://", true) || value.startsWith("http://", true) -> value
                    android.util.Patterns.WEB_URL.matcher(value).matches() -> "https://$value"
                    else -> "https://www.google.com/search?q=" + android.net.Uri.encode(value)
                }
                address = target
                detectedMediaUrl = ""
                mediaInfo = null
                pageView?.loadUrl(target)
            }

            fun analyzePage() {
                if (analyzing) return
                val detected = detectedMediaUrl.takeIf { it.startsWith("http") && isStandaloneMediaUrl(it) }
                val target = detected ?: pageView?.url?.takeIf { it.startsWith("http") } ?: address
                val headers = JSONObject()
                runCatching { pageView?.settings?.userAgentString }.getOrNull()
                    ?.takeIf { it.isNotBlank() }?.let { headers.put("User-Agent", it) }
                runCatching { CookieManager.getInstance().getCookie(target) }.getOrNull()
                    ?.takeIf { it.isNotBlank() }?.let { headers.put("Cookie", it) }
                val referer = pageView?.url?.takeIf { it.startsWith("http", true) } ?: target
                if (referer.isNotBlank()) headers.put("Referer", referer)
                val headersForRequest = headers.toString()
                requestHeadersJson = headersForRequest
                analyzing = true
                analysisMessage = "Analyzing this page…"
                scope.launch {
                    try {
                        val jsonText = withContext(Dispatchers.IO) {
                            ensureVidzapPython(applicationContext)
                            Python.getInstance().getModule("ytdlp_bridge").callAttr(
                                "analyze", target, applicationInfo.nativeLibraryDir + "/libqjs.so",
                                this@BrowserActivity.packageName, "built_in_browser", headersForRequest
                            ).toString()
                        }
                        val json = JSONObject(jsonText)
                        if (!json.optBoolean("ok", true)) {
                            analysisMessage = json.optString("error", "This page could not be analyzed.")
                            mediaInfo = null
                            return@launch
                        }
                        val formatsJson = json.optJSONArray("formats")
                        val found = buildList {
                            if (formatsJson != null) for (i in 0 until formatsJson.length()) {
                                val item = formatsJson.getJSONObject(i)
                                val bytes = item.optLong("filesize", 0L)
                                val size = if (bytes > 0L) " · " + browserFormatSize(bytes) else ""
                                add(VideoFormat(
                                    item.optString("format_id"),
                                    item.optString("resolution", "Unknown") + " · " + item.optString("ext", "media") + size,
                                    item.optString("ext", "mp4"),
                                    bytes
                                ))
                            }
                        }
                        val subtitleArray = json.optJSONArray("subtitle_languages")
                        val subtitleLanguages = buildList {
                            if (subtitleArray != null) for (i in 0 until subtitleArray.length()) {
                                val language = subtitleArray.optString(i)
                                if (language.isNotBlank()) add(language)
                            }
                        }
                        val chapterArray = json.optJSONArray("chapters")
                        val chapters = buildList {
                            if (chapterArray != null) for (i in 0 until chapterArray.length()) {
                                val item = chapterArray.optJSONObject(i) ?: continue
                                add(BrowserChapter(formatChapterTime(item.optDouble("start_time", 0.0)), item.optString("title", "Chapter")))
                            }
                        }
                        val seconds = json.optDouble("duration", 0.0).toInt()
                        val info = BrowserMediaInfo(
                            title = json.optString("title", "Video"),
                            thumbnail = json.optString("thumbnail", ""),
                            duration = if (seconds > 0) "${seconds / 60}:${(seconds % 60).toString().padStart(2, '0')}" else "",
                            uploader = json.optString("uploader", ""),
                            extractor = json.optString("extractor", "yt-dlp"),
                            subtitles = subtitleLanguages,
                            chapters = chapters,
                            formats = found,
                            sourceUrl = target
                        )
                        mediaInfo = info
                        selectedFormat = json.optString("default_format_id").ifBlank { found.firstOrNull()?.id.orEmpty() }
                        analysisMessage = if (found.isEmpty()) {
                            "The page was recognized, but yt-dlp did not find a downloadable format."
                        } else {
                            "Found ${found.size} format(s). Choose a quality to continue."
                        }
                    } catch (error: Exception) {
                        analysisMessage = "Analysis failed: ${error.message ?: "Unknown error"}"
                        mediaInfo = null
                    } finally {
                        analyzing = false
                    }
                }
            }

            fun queueDownload() {
                val info = mediaInfo ?: return
                val selected = selectedFormat
                if (selected.isBlank()) return
                val target = info.sourceUrl.ifBlank { pageView?.url?.takeIf { it.startsWith("http") } ?: address }
                val jobDir = File(context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS), "vidzap_jobs/${java.util.UUID.randomUUID()}")
                val headersFile = File(context.filesDir, "vidzap_request_headers/${jobDir.name}.json")
                try {
                    headersFile.parentFile?.mkdirs()
                    headersFile.writeText(requestHeadersJson)
                } catch (error: Exception) {
                    Toast.makeText(context, "Could not prepare the browser session for download: ${error.message}", Toast.LENGTH_LONG).show()
                    return
                }
                val request = OneTimeWorkRequestBuilder<DownloadWorker>()
                    .setConstraints(DownloadWorker.networkConstraints())
                    .setInputData(Data.Builder()
                        .putString(DownloadWorker.KEY_URL, target)
                        .putString(DownloadWorker.KEY_FORMAT, selected)
                        .putString(DownloadWorker.KEY_TITLE, info.title)
                        .putString(DownloadWorker.KEY_JOB_DIR, jobDir.absolutePath)
                        .putString(DownloadWorker.KEY_HEADERS_FILE, headersFile.absolutePath)
                        .build())
                    .addTag(DownloadWorker.TAG)
                    .build()
                WorkManager.getInstance(context).enqueueUniqueWork(
                    "vidzap-download-${jobDir.name}", ExistingWorkPolicy.REPLACE, request
                )
                Toast.makeText(context, "Downloading started...", Toast.LENGTH_SHORT).show()
                showDownloadCard = false
            }

            BackHandler(enabled = true) {
                if (showDownloadCard) showDownloadCard = false
                else if (pageView?.canGoBack() == true) pageView?.goBack()
                else finish()
            }

            val dark = getSharedPreferences("vidzap_settings", 0).getBoolean("dark_mode", false)
            VidzapTheme(dark) {
                Column(Modifier.fillMaxSize().imePadding()) {
                    Row(
                        Modifier.fillMaxWidth().zIndex(1f).padding(start = 8.dp, end = 12.dp, top = 10.dp, bottom = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        IconButton(onClick = { if (pageView?.canGoBack() == true) pageView?.goBack() else finish() }) {
                            Icon(Icons.Outlined.ArrowBack, "Back")
                        }
                        TextField(
                            value = address,
                            onValueChange = { address = it },
                            modifier = Modifier.weight(1f),
                            singleLine = true,
                            shape = RoundedCornerShape(18.dp),
                            textStyle = MaterialTheme.typography.bodySmall,
                            placeholder = { Text("Search or enter address") },
                            colors = TextFieldDefaults.colors(
                                focusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                                unfocusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                                focusedIndicatorColor = Color.Transparent,
                                unfocusedIndicatorColor = Color.Transparent
                            ),
                            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Go),
                            keyboardActions = KeyboardActions(onGo = { navigate(address) })
                        )
                        IconButton(onClick = { navigate(address) }) {
                            Icon(Icons.Outlined.Search, "Go", modifier = Modifier.size(21.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.82f))
                        }
                        IconButton(onClick = {
                            Toast.makeText(this@BrowserActivity, "Checking this page…", Toast.LENGTH_SHORT).show()
                            showDownloadCard = true
                            if (!analyzing && (mediaInfo == null || mediaInfo?.formats?.isEmpty() == true)) analyzePage()
                        }) {
                            Icon(
                                Icons.Outlined.Download,
                                if (mediaInfo?.formats?.isNotEmpty() == true) "Download detected media" else "Analyze this page for media",
                                modifier = Modifier.size(21.dp),
                                tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.92f)
                            )
                        }
                    }
                    AndroidView(
                        // The browser must occupy only the space below the toolbar.
                        // Giving it the remaining Column height prevents the native WebView
                        // from competing with the Compose toolbar's touch area.
                        modifier = Modifier.weight(1f).fillMaxWidth().zIndex(0f),
                        factory = { ctx ->
                            WebView(ctx).apply {
                                settings.javaScriptEnabled = true
                                settings.domStorageEnabled = true
                                settings.mediaPlaybackRequiresUserGesture = false
                                settings.loadsImagesAutomatically = true
                                settings.allowContentAccess = true
                                settings.javaScriptCanOpenWindowsAutomatically = true
                                settings.setSupportMultipleWindows(true)
                                settings.mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
                                settings.userAgentString = settings.userAgentString.replace("; wv", "")
                                settings.cacheMode = WebSettings.LOAD_DEFAULT
                                setLayerType(View.LAYER_TYPE_HARDWARE, null)
                                CookieManager.getInstance().setAcceptCookie(true)
                                CookieManager.getInstance().setAcceptThirdPartyCookies(this, true)
                                webChromeClient = object : WebChromeClient() {
                                    private var fullscreenView: View? = null
                                    private var fullscreenCallback: CustomViewCallback? = null
                                    private var originalSystemUiVisibility = 0

                                    override fun onShowCustomView(view: View?, callback: CustomViewCallback?) {
                                        if (view == null || fullscreenView != null) {
                                            callback?.onCustomViewHidden()
                                            return
                                        }
                                        val decor = window.decorView as? ViewGroup
                                        if (decor == null) {
                                            callback?.onCustomViewHidden()
                                            return
                                        }
                                        fullscreenView = view
                                        fullscreenCallback = callback
                                        originalSystemUiVisibility = decor.systemUiVisibility
                                        decor.addView(view, ViewGroup.LayoutParams(
                                            ViewGroup.LayoutParams.MATCH_PARENT,
                                            ViewGroup.LayoutParams.MATCH_PARENT
                                        ))
                                        decor.systemUiVisibility = (View.SYSTEM_UI_FLAG_FULLSCREEN
                                            or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                                            or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                                            or View.SYSTEM_UI_FLAG_LAYOUT_STABLE)
                                    }

                                    override fun onHideCustomView() {
                                        val decor = window.decorView as? ViewGroup
                                        fullscreenView?.let { decor?.removeView(it) }
                                        fullscreenView = null
                                        decor?.systemUiVisibility = originalSystemUiVisibility
                                        fullscreenCallback?.onCustomViewHidden()
                                        fullscreenCallback = null
                                    }
                                }
                                webViewClient = object : WebViewClient() {
                                    override fun onPageStarted(view: WebView?, url: String?, favicon: Bitmap?) {
                                        super.onPageStarted(view, url, favicon)
                                        detectedMediaUrl = ""
                                        mediaInfo = null
                                        selectedFormat = ""
                                        showDownloadCard = false
                                    }

                                    override fun shouldInterceptRequest(
                                        view: WebView?,
                                        request: WebResourceRequest?
                                    ): WebResourceResponse? {
                                        val requestUrl = request?.url?.toString().orEmpty()
                                        val direct = isStandaloneMediaUrl(requestUrl)
                                        val mediaRequest = isMediaSegmentUrl(requestUrl) || isLikelyMediaRequest(requestUrl)
                                        if ((direct || mediaRequest) &&
                                            getSharedPreferences("vidzap_settings", 0).getBoolean("auto_detect", true)
                                        ) {
                                            runOnUiThread {
                                                detectedMediaUrl = if (direct) requestUrl else "__PAGE_MEDIA__"
                                                val candidate = if (direct) requestUrl else view?.url.orEmpty()
                                                if (candidate.startsWith("http", true)) {
                                                    MediaDetectionCoordinator.submit(this@BrowserActivity, candidate, "browser-network")
                                                }
                                            }
                                        }
                                        return super.shouldInterceptRequest(view, request)
                                    }

                                    override fun onPageFinished(view: WebView?, url: String?) {
                                        super.onPageFinished(view, url)
                                        val currentUrl = url.orEmpty()
                                        if (currentUrl.isNotBlank()) address = currentUrl
                                        val script = """(function(){
                                            var urls=[], hasVideo=false;
                                            document.querySelectorAll('video,audio,video source,audio source').forEach(function(e){
                                                var u=e.currentSrc||e.src||e.getAttribute('src')||'';
                                                if(e.tagName==='VIDEO'||e.tagName==='AUDIO'||(e.parentElement&&(e.parentElement.tagName==='VIDEO'||e.parentElement.tagName==='AUDIO'))) hasVideo=true;
                                                if(u&&u.indexOf('blob:')!==0) urls.push(u);
                                            });
                                            performance.getEntriesByType('resource').forEach(function(e){
                                                var u=e.name||'';
                                                if(/\.(mp4|m4v|webm|m3u8|mpd|mp3|m4a|aac|ts|m4s)(?:[?#]|$)/i.test(u)||/videoplayback|mime=video|mime=audio/i.test(u)) urls.push(u);
                                            });
                                            return JSON.stringify({hasVideo:hasVideo,urls:Array.from(new Set(urls))});
                                        })()"""
                                        fun scanPageMedia() {
                                            view?.evaluateJavascript(script) { raw ->
                                                try {
                                                    val value = org.json.JSONTokener(raw ?: "\"{}\"").nextValue() as? String ?: "{}"
                                                    val result = JSONObject(value)
                                                    if (getSharedPreferences("vidzap_settings", 0).getBoolean("auto_detect", true)) {
                                                        val candidates = result.optJSONArray("urls")
                                                        val mediaFingerprint = buildString {
                                                            append(result.optBoolean("hasVideo", false))
                                                            append('|')
                                                            append(candidates?.toString().orEmpty())
                                                        }
                                                        var matched = false
                                                        if (candidates != null) for (i in 0 until candidates.length()) {
                                                            val candidate = candidates.optString(i)
                                                            if (isStandaloneMediaUrl(candidate) || isLikelyMediaRequest(candidate)) {
                                                                detectedMediaUrl = if (isStandaloneMediaUrl(candidate)) candidate else "__PAGE_MEDIA__"
                                                                val resolvedCandidate = if (isStandaloneMediaUrl(candidate)) candidate else currentUrl
                                                                if (resolvedCandidate.startsWith("http", true)) {
                                                                    MediaDetectionCoordinator.submit(this@BrowserActivity, resolvedCandidate, "browser-dom", fingerprint = mediaFingerprint)
                                                                }
                                                                matched = true
                                                                break
                                                            }
                                                        }
                                                        if (!matched && result.optBoolean("hasVideo", false)) {
                                                            detectedMediaUrl = "__PAGE_MEDIA__"
                                                            if (currentUrl.startsWith("http", true)) {
                                                                MediaDetectionCoordinator.submit(this@BrowserActivity, currentUrl, "browser-video-element", fingerprint = mediaFingerprint)
                                                            }
                                                        }
                                                    }
                                                } catch (_: Exception) { }
                                            }
                                        }
                                        scanPageMedia()
                                        // Media players often attach their source after the document load event.
                                        listOf(1200L, 3000L, 6000L, 10000L).forEach { delay ->
                                            view?.postDelayed({
                                                if (view?.url == currentUrl) scanPageMedia()
                                            }, delay)
                                        }
                                    }
                                }
                                pageView = this
                                loadUrl(startUrl)
                            }
                        }
                    )
                }
                if (showDownloadCard) {
                Dialog(onDismissRequest = { showDownloadCard = false }) {
                    Surface(
                        modifier = Modifier.fillMaxWidth().padding(12.dp),
                        shape = RoundedCornerShape(24.dp),
                        color = MaterialTheme.colorScheme.surface,
                        tonalElevation = 6.dp
                    ) {
                    Column(
                        Modifier.fillMaxWidth().heightIn(max = 640.dp).verticalScroll(rememberScrollState()).padding(horizontal = 22.dp, vertical = 22.dp),
                        verticalArrangement = Arrangement.spacedBy(18.dp)
                    ) {
                        Text("Download media", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
                        if (analyzing) LinearProgressIndicator(Modifier.fillMaxWidth(), color = MaterialTheme.colorScheme.secondary)
                        mediaInfo?.let { info ->
                            Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
                                BrowserThumbnail(info.thumbnail, Modifier.size(width = 124.dp, height = 82.dp))
                                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(7.dp)) {
                                    Text(info.title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold, maxLines = 3, overflow = TextOverflow.Ellipsis)
                                    if (info.uploader.isNotBlank()) Text(info.uploader, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    val meta = listOf(info.duration, info.extractor).filter { it.isNotBlank() }.joinToString(" · ")
                                    if (meta.isNotBlank()) Text(meta, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                            }
                            Text("Quality", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                            if (info.formats.isEmpty()) {
                                Text(analysisMessage, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            } else {
                                info.formats.take(16).forEach { format ->
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        RadioButton(selected = selectedFormat == format.id, onClick = { selectedFormat = format.id })
                                        Text(format.label, style = MaterialTheme.typography.bodyMedium)
                                    }
                                }
                                Button(onClick = { queueDownload() }, modifier = Modifier.fillMaxWidth(), enabled = !analyzing && selectedFormat.isNotBlank()) {
                                    Icon(Icons.Outlined.Download, null, modifier = Modifier.size(20.dp), tint = MaterialTheme.colorScheme.onPrimary.copy(alpha = 0.86f))
                                    Spacer(Modifier.width(8.dp))
                                    Text("Add to downloads")
                                }
                            }
                            if (info.subtitles.isNotEmpty()) {
                                Text("Subtitles", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                                Text(info.subtitles.take(20).joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            if (info.chapters.isNotEmpty()) {
                                Text("Chapters", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                                info.chapters.take(12).forEach { chapter ->
                                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                                        Text(chapter.start, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
                                        Text(chapter.title, style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
                                    }
                                }
                            }
                        } ?: Text(analysisMessage, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        if ((mediaInfo == null || mediaInfo?.formats?.isEmpty() == true) && !analyzing) {
                            Button(onClick = { analyzePage() }, modifier = Modifier.fillMaxWidth()) {
                                Text(if (mediaInfo == null) "Analyze page" else "Retry analysis")
                            }
                        }
                    }
                    }
                }
            }
        }
    }
    }

    override fun onPause() {
        pageView?.onPause()
        super.onPause()
    }

    override fun onResume() {
        super.onResume()
        pageView?.onResume()
    }

    override fun onDestroy() {
        pageView?.destroy()
        pageView = null
        super.onDestroy()
    }
}

@Composable
private fun BrowserThumbnail(url: String, modifier: Modifier = Modifier) {
    var bitmap by remember(url) { mutableStateOf<Bitmap?>(null) }
    LaunchedEffect(url) {
        bitmap = if (url.isBlank()) null else withContext(Dispatchers.IO) {
            runCatching {
                val connection = URL(url).openConnection()
                connection.connectTimeout = 5000
                connection.readTimeout = 5000
                connection.getInputStream().use { input ->
                    val options = BitmapFactory.Options().apply { inSampleSize = 2 }
                    BitmapFactory.decodeStream(input, null, options)
                }
            }.getOrNull()
        }
    }
    if (bitmap != null) {
        Image(bitmap!!.asImageBitmap(), contentDescription = "Media thumbnail", modifier = modifier, contentScale = ContentScale.Crop)
    } else {
        Surface(modifier = modifier, shape = RoundedCornerShape(12.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
            Box(contentAlignment = Alignment.Center) { Text("Vidzap", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant) }
        }
    }
}

private fun browserFormatSize(bytes: Long): String =
    DecimalFormat("0.0").format(bytes / (1024.0 * 1024.0)) + " MB"

private fun formatChapterTime(seconds: Double): String {
    val total = seconds.toInt().coerceAtLeast(0)
    return "${total / 60}:${(total % 60).toString().padStart(2, '0')}"
}


private fun isLikelyMediaRequest(value: String): Boolean {
    if (!value.startsWith("http://", true) && !value.startsWith("https://", true)) return false
    val uri = runCatching { android.net.Uri.parse(value) }.getOrNull() ?: return false
    val host = uri.host.orEmpty().lowercase()
    val path = uri.path.orEmpty().lowercase()
    val query = uri.encodedQuery.orEmpty().lowercase()
    return (host.endsWith("googlevideo.com") && path.contains("videoplayback")) ||
        query.contains("mime=video") || query.contains("mime=audio") ||
        path.contains(".m3u8") || path.contains(".mpd") ||
        path.contains(".mp4") || path.contains(".webm") ||
        isMediaSegmentUrl(value)
}

private fun isStandaloneMediaUrl(value: String): Boolean {
    if (!value.startsWith("http://", true) && !value.startsWith("https://", true)) return false
    val uri = runCatching { android.net.Uri.parse(value) }.getOrNull() ?: return false
    val path = uri.path.orEmpty().lowercase()
    val extension = path.substringAfterLast('.', "")
    if (extension in setOf("mp4", "m4v", "webm", "m3u8", "mpd", "mp3", "m4a", "aac", "mov", "mkv")) return true
    return false
}

private fun isMediaSegmentUrl(value: String): Boolean {
    if (!value.startsWith("http://", true) && !value.startsWith("https://", true)) return false
    val path = runCatching { android.net.Uri.parse(value).path.orEmpty().lowercase() }.getOrDefault("")
    val extension = path.substringAfterLast('.', "")
    return extension in setOf("ts", "m4s", "m4f", "cmfv", "cmfa", "aac", "ac3", "ec3")
}
