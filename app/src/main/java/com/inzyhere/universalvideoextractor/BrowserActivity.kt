package com.inzyhere.universalvideoextractor

import android.annotation.SuppressLint
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.os.Bundle
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.weight
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.ArrowForward
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Star
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONArray
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

class BrowserActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val initialUrl = intent.getStringExtra(EXTRA_INITIAL_URL).orEmpty()
        setContent {
            val dark = getSharedPreferences("vidzap_settings", 0).getBoolean("dark_mode", false)
            VidzapTheme(dark) { BrowserScreen(initialUrl) }
        }
    }

    companion object {
        const val EXTRA_INITIAL_URL = "com.inzyhere.mobster.BROWSER_URL"
    }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
private fun BrowserScreen(initialUrl: String) {
    val context = LocalContext.current
    var address by remember { mutableStateOf(initialUrl) }
    var suggestions by remember { mutableStateOf(emptyList<String>()) }
    var showSuggestions by remember { mutableStateOf(false) }
    var pageTitle by remember { mutableStateOf("Mobster Browser") }
    var pageUrl by remember { mutableStateOf("") }
    var loading by remember { mutableStateOf(false) }
    var mediaUrl by remember { mutableStateOf("") }
    var mediaTitle by remember { mutableStateOf("") }
    var webView by remember { mutableStateOf<WebView?>(null) }

    fun navigate(raw: String) {
        val value = raw.trim()
        if (value.isBlank()) return
        showSuggestions = false
        suggestions = emptyList()
        address = value
        webView?.loadUrl(resolveBrowserTarget(value))
    }

    LaunchedEffect(address, showSuggestions) {
        val query = address.trim()
        if (!showSuggestions || query.length < 2 || query.startsWith("http", true)) {
            suggestions = emptyList()
            return@LaunchedEffect
        }
        delay(250)
        suggestions = withContext(Dispatchers.IO) { fetchSearchSuggestions(query) }
    }

    Column(Modifier.fillMaxSize()) {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 6.dp),
            horizontalArrangement = Arrangement.spacedBy(4.dp)
        ) {
            IconButton(onClick = { if (webView?.canGoBack() == true) webView?.goBack() }) {
                Icon(Icons.Outlined.ArrowBack, contentDescription = "Back")
            }
            IconButton(onClick = { if (webView?.canGoForward() == true) webView?.goForward() }) {
                Icon(Icons.Outlined.ArrowForward, contentDescription = "Forward")
            }
            OutlinedTextField(
                value = address,
                onValueChange = { address = it; showSuggestions = true },
                modifier = Modifier.weight(1f),
                singleLine = true,
                shape = RoundedCornerShape(18.dp),
                placeholder = { Text("Search or enter address") },
                leadingIcon = { Icon(Icons.Outlined.Search, contentDescription = null) },
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Go),
                keyboardActions = KeyboardActions(onGo = { navigate(address) })
            )
            IconButton(onClick = { if (loading) webView?.stopLoading() else webView?.reload() }) {
                Icon(if (loading) Icons.Outlined.Close else Icons.Outlined.Refresh, contentDescription = "Reload")
            }
            IconButton(onClick = { navigate("https://www.google.com") }) {
                Icon(Icons.Outlined.Home, contentDescription = "Home")
            }
        }

        if (showSuggestions && suggestions.isNotEmpty()) {
            Surface(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp),
                shape = RoundedCornerShape(16.dp),
                color = MaterialTheme.colorScheme.surfaceVariant
            ) {
                LazyColumn {
                    items(suggestions) { suggestion ->
                        DropdownMenuItem(
                            text = { Text(suggestion, maxLines = 2) },
                            onClick = { address = suggestion; navigate(suggestion) },
                            leadingIcon = { Icon(Icons.Outlined.Search, contentDescription = null) }
                        )
                    }
                }
            }
        }

        Text(
            if (loading) "Loading…" else pageTitle,
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp),
            style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 1
        )

        AndroidView(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            factory = { ctx ->
                WebView(ctx).apply {
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.mediaPlaybackRequiresUserGesture = true
                    settings.loadsImagesAutomatically = true
                    settings.useWideViewPort = true
                    settings.loadWithOverviewMode = true
                    addJavascriptInterface(object {
                        @JavascriptInterface
                        fun onMediaFound(url: String, title: String) {
                            (context as? BrowserActivity)?.runOnUiThread {
                                mediaUrl = url
                                mediaTitle = title
                            }
                        }
                    }, "MobsterBridge")
                    webChromeClient = object : WebChromeClient() {
                        override fun onReceivedTitle(view: WebView?, title: String?) {
                            pageTitle = title ?: "Mobster Browser"
                        }

                        override fun onProgressChanged(view: WebView?, newProgress: Int) {
                            loading = newProgress < 100
                        }
                    }
                    webViewClient = object : WebViewClient() {
                        override fun onPageStarted(view: WebView?, url: String?, favicon: Bitmap?) {
                            pageUrl = url.orEmpty()
                            address = url.orEmpty()
                            mediaUrl = ""
                        }

                        override fun onPageFinished(view: WebView?, url: String?) {
                            pageUrl = url.orEmpty()
                            view?.evaluateJavascript(MEDIA_SCAN_SCRIPT, null)
                        }
                    }
                    webView = this
                    loadUrl(if (initialUrl.isBlank()) "https://www.google.com" else resolveBrowserTarget(initialUrl))
                }
            },
            update = { webView = it }
        )

        if (mediaUrl.isNotBlank()) {
            Row(
                Modifier.fillMaxWidth().padding(14.dp),
                horizontalArrangement = Arrangement.End
            ) {
                FloatingActionButton(
                    onClick = {
                        val intent = Intent(context, SearchActivity::class.java).apply {
                            putExtra(SearchActivity.EXTRA_ANALYZE_URL, pageUrl)
                            putExtra(SearchActivity.EXTRA_MEDIA_URL, mediaUrl)
                            putExtra(SearchActivity.EXTRA_TITLE, mediaTitle.ifBlank { pageTitle })
                            putExtra(SearchActivity.EXTRA_SOURCE_KIND, "mobster_browser")
                        }
                        context.startActivity(intent)
                    },
                    containerColor = MaterialTheme.colorScheme.primary,
                    contentColor = MaterialTheme.colorScheme.onPrimary
                ) {
                    Icon(Icons.Outlined.Download, contentDescription = "Analyze detected media")
                }
            }
        }
    }

    DisposableEffect(Unit) {
        onDispose {
            webView?.apply {
                stopLoading()
                removeJavascriptInterface("MobsterBridge")
                destroy()
            }
            webView = null
        }
    }
}

private fun fetchSearchSuggestions(query: String): List<String> {
    val connection = (URL("https://suggestqueries.google.com/complete/search?client=firefox&q=" +
        URLEncoder.encode(query, "UTF-8")).openConnection() as HttpURLConnection)
    return try {
        connection.connectTimeout = 3500
        connection.readTimeout = 3500
        connection.setRequestProperty("User-Agent", "Mozilla/5.0 Mobster")
        val json = JSONArray(connection.inputStream.bufferedReader().use { it.readText() })
        val values = json.optJSONArray(1) ?: return emptyList()
        buildList {
            for (i in 0 until minOf(values.length(), 7)) {
                values.optString(i).takeIf { it.isNotBlank() }?.let(::add)
            }
        }
    } catch (_: Exception) {
        emptyList()
    } finally {
        connection.disconnect()
    }
}

private const val MEDIA_SCAN_SCRIPT = """
(function() {
  if (window.__mobsterScanInstalled) return;
  window.__mobsterScanInstalled = true;
  let last = '';
  function scan() {
    const videos = Array.from(document.querySelectorAll('video'));
    const video = videos.find(v => v.currentSrc || v.src);
    if (!video) return;
    const src = video.currentSrc || video.src || '';
    const page = location.href;
    const candidate = /^https?:/i.test(src) ? src : page;
    if (candidate && candidate !== last) {
      last = candidate;
      window.MobsterBridge.onMediaFound(candidate, document.title || 'Video');
    }
  }
  scan();
  new MutationObserver(scan).observe(document.documentElement, {childList:true, subtree:true, attributes:true});
  document.addEventListener('play', scan, true);
  document.addEventListener('loadedmetadata', scan, true);
  setInterval(scan, 1800);
})();
"""

private fun resolveBrowserTarget(value: String): String {
    val trimmed = value.trim()
    if (trimmed.startsWith("https://", true) || trimmed.startsWith("http://", true)) return trimmed
    val looksLikeHost = trimmed.contains('.') && !trimmed.contains(' ') &&
        !trimmed.startsWith("?", true)
    return if (looksLikeHost) "https://$trimmed"
    else "https://www.google.com/search?q=" + URLEncoder.encode(trimmed, "UTF-8")
}
