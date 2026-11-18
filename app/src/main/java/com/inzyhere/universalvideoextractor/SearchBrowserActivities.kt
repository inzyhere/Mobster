package com.inzyhere.universalvideoextractor

import android.annotation.SuppressLint
import android.content.Intent
import android.os.Bundle
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import org.json.JSONArray

private fun vidzapActivityScheme(dark: Boolean) = if (dark) darkColorScheme(primary = Color(0xFF8DB4FF), background = Color.Black, surface = Color(0xFF101010), onSurface = Color.White, onBackground = Color.White) else lightColorScheme(primary = Color(0xFF2864D7), background = Color.White, surface = Color.White)\n\nclass SearchActivity : ComponentActivity() {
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
                    raw.matches(Regex("^[\\w-]+(\\.[\\w-]+)+(:\\d+)?(/.*)?$")) -> "https://$raw"
                    else -> "https://www.google.com/search?q=" + android.net.Uri.encode(raw)
                }
                startActivity(Intent(this, BrowserActivity::class.java).putExtra(BrowserActivity.EXTRA_URL, target))
                finish()
                keyboard?.hide()
            }
            val dark = getSharedPreferences("vidzap_settings", 0).getBoolean("dark_mode", false)\n            MaterialTheme(colorScheme = vidzapActivityScheme(dark)) {
                Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    Column(Modifier.fillMaxSize().padding(20.dp), verticalArrangement = Arrangement.spacedBy(22.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            IconButton(onClick = { finish() }) { Icon(Icons.Outlined.ArrowBack, "Back") }
                            Text("Search the web", style = MaterialTheme.typography.titleLarge)
                        }
                        OutlinedTextField(
                            value = query, onValueChange = { query = it }, modifier = Modifier.fillMaxWidth().focusRequester(focus),
                            placeholder = { Text("Search or enter website address") }, singleLine = true,
                            shape = RoundedCornerShape(18.dp), trailingIcon = {
                                IconButton(onClick = { openSearch() }, enabled = query.isNotBlank()) {
                                    Icon(Icons.Outlined.Search, "Search", tint = MaterialTheme.colorScheme.primary)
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

class BrowserActivity : ComponentActivity() {
    companion object { const val EXTRA_URL = "com.inzyhere.vidzap.BROWSER_URL" }
    private var pageView by mutableStateOf<WebView?>(null)
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val startUrl = intent.getStringExtra(EXTRA_URL) ?: "https://www.google.com"
        setContent {
            var pageTitle by remember { mutableStateOf("Browser") }
            var detectedUrl by remember { mutableStateOf("") }
            var showDetected by remember { mutableStateOf(false) }
            BackHandler(enabled = true) {
                val view = pageView
                if (view?.canGoBack() == true) view.goBack() else finish()
            }
            val dark = getSharedPreferences("vidzap_settings", 0).getBoolean("dark_mode", false)\n            MaterialTheme(colorScheme = vidzapActivityScheme(dark)) {
                Column(Modifier.fillMaxSize()) {
                    Row(Modifier.fillMaxWidth().height(52.dp).padding(horizontal = 8.dp),
                        verticalAlignment = Alignment.CenterVertically) {
                        IconButton(onClick = { if (pageView?.canGoBack() == true) pageView?.goBack() else finish() }) {
                            Icon(Icons.Outlined.ArrowBack, "Back")
                        }
                        Text(pageTitle, style = MaterialTheme.typography.titleSmall, maxLines = 1,
                            modifier = Modifier.weight(1f))
                    }
                    AndroidView(modifier = Modifier.fillMaxSize(), factory = { ctx ->
                        @SuppressLint("SetJavaScriptEnabled")
                        WebView(ctx).apply {
                            settings.javaScriptEnabled = true
                            settings.domStorageEnabled = true
                            settings.loadsImagesAutomatically = true
                            settings.mediaPlaybackRequiresUserGesture = true
                            webChromeClient = WebChromeClient()
                            webViewClient = object : WebViewClient() {
                                override fun onPageFinished(view: WebView, url: String) {
                                    super.onPageFinished(view, url)
                                    pageTitle = view.title?.takeIf { it.isNotBlank() } ?: android.net.Uri.parse(url).host ?: "Browser"
                                    val js = """(function(){var f=[];document.querySelectorAll('video,video source,audio source').forEach(function(e){var u=e.currentSrc||e.src||'';if(u&&u.indexOf('blob:')!==0)f.push(u)});performance.getEntriesByType('resource').forEach(function(e){var u=e.name||'';if(/\\.(mp4|m4v|webm|m3u8|mpd|mp3|m4a)(\\?|$)/i.test(u))f.push(u)});return JSON.stringify(Array.from(new Set(f)))}())"""
                                    view.evaluateJavascript(js) { raw ->
                                        try {
                                            val parsed = org.json.JSONTokener(raw ?: "\"[]\"").nextValue() as? String ?: "[]"
                                            val arr = JSONArray(parsed)
                                            if (arr.length() > 0 && getSharedPreferences("vidzap_settings", 0).getBoolean("auto_detect", true)) {
                                                detectedUrl = arr.optString(0, url)
                                                showDetected = true
                                            }
                                        } catch (_: Exception) { }
                                    }
                                }
                                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean = false
                            }
                            pageView = this
                            loadUrl(startUrl)
                        }
                    }, update = { pageView = it })
                }
            }
            if (showDetected) {
                AlertDialog(onDismissRequest = { showDetected = false },
                    title = { Text("Media detected") },
                    text = { Text("A media resource is visible on this page. Analyze it with Vidzap?") },
                    confirmButton = { TextButton(onClick = {
                        showDetected = false
                        startActivity(Intent(this, MainActivity::class.java).putExtra(EXTRA_ANALYZE_URL, detectedUrl)
                            .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
                        finish()
                    }) { Text("Analyze") } },
                    dismissButton = { TextButton(onClick = { showDetected = false }) { Text("Not now") } })
            }
        }
    }
    override fun onDestroy() {
        pageView?.apply { stopLoading(); loadUrl("about:blank"); clearHistory(); removeAllViews(); destroy() }
        pageView = null
        super.onDestroy()
    }
}
