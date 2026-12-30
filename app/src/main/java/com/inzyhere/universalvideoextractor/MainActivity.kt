package com.inzyhere.universalvideoextractor

import dev.chrisbanes.haze.hazeSource
import dev.chrisbanes.haze.rememberHazeState
import android.app.Activity
import android.content.ContentValues
import android.content.Intent
import android.content.ClipboardManager
import android.widget.Toast
import android.net.Uri
import android.media.MediaExtractor
import android.media.MediaMuxer
import android.media.MediaCodec
import android.media.MediaFormat
import java.nio.ByteBuffer
import android.os.Bundle
import android.os.Environment
import android.provider.MediaStore
import androidx.activity.ComponentActivity
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.repeatOnLifecycle
import androidx.activity.compose.setContent
import androidx.lifecycle.ViewModelProvider
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.material.icons.outlined.*

import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.activity.compose.BackHandler
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.compose.ui.graphics.Color
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import androidx.work.Data
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.text.DecimalFormat

const val EXTRA_ANALYZE_URL = "com.inzyhere.vidzap.ANALYZE_URL"

data class VideoFormat(
    val id: String,
    val label: String,
    val ext: String,
    val bytes: Long
)

private fun extractSharedUrl(intent: android.content.Intent): String? {
    val action = intent.action
    if (action !in setOf(
            android.content.Intent.ACTION_SEND,
            android.content.Intent.ACTION_SEND_MULTIPLE,
            android.content.Intent.ACTION_PROCESS_TEXT,
            android.content.Intent.ACTION_VIEW
        )
    ) return null

    val sharedParts = ArrayList<String>()
    intent.dataString?.let(sharedParts::add)
    intent.getCharSequenceExtra(android.content.Intent.EXTRA_TEXT)?.toString()?.let(sharedParts::add)
    intent.getCharSequenceExtra(android.content.Intent.EXTRA_PROCESS_TEXT)?.toString()?.let(sharedParts::add)
    intent.getCharSequenceExtra("android.intent.extra.HTML_TEXT")?.toString()?.let(sharedParts::add)
    intent.clipData?.let { clip ->
        for (index in 0 until clip.itemCount) {
            val item = clip.getItemAt(index)
            item.text?.toString()?.let(sharedParts::add)
            item.htmlText?.let(sharedParts::add)
            item.uri?.toString()?.let(sharedParts::add)
        }
    }
    val match = Regex("https?://[^\\s\\\"'<>]+", RegexOption.IGNORE_CASE)
        .find(sharedParts.joinToString(" "))?.value ?: return null
    val cleaned = match.replace("&amp;", "&").trimEnd('.', ',', ';', ')', ']', '}', '>')
    val parsed = runCatching { Uri.parse(cleaned) }.getOrNull() ?: return null
    return cleaned.takeIf {
        (parsed.scheme.equals("http", true) || parsed.scheme.equals("https", true)) &&
            !parsed.host.isNullOrBlank()
    }
}

internal fun ensureVidzapPython(context: android.content.Context) {
    synchronized(Python::class.java) {
        if (!Python.isStarted()) Python.start(AndroidPlatform(context.applicationContext))
    }
}

class MainActivity : ComponentActivity() {
    private val feedNavigationModel by lazy { ViewModelProvider(this)[MobsterFeedNavigationViewModel::class.java] }
    private var incomingAnalyzeUrl by mutableStateOf<String?>(null)
    private var incomingNotificationId by mutableStateOf<String?>(null)
    private var incomingModerationNotice by mutableStateOf(false)
    private var incomingRightsClaimNotice by mutableStateOf(false)
    private var notificationLaunchSequence by mutableIntStateOf(0)
    private var requestedTab by mutableIntStateOf(-1)
    private var navigationSequence by mutableIntStateOf(0)

    companion object {
        const val EXTRA_OPEN_TAB = "com.inzyhere.mobster.OPEN_TAB"
    }

    private fun importSharedMedia(payload: SharePayload) {
        payload.mediaUris.forEach { uri ->
            val mime = runCatching { contentResolver.getType(uri) }.getOrNull()
                ?: payload.mimeType ?: "application/octet-stream"
            lifecycleScope.launch {
                val result = withContext(Dispatchers.IO) {
                    runCatching {
                        val originalName = contentResolver.query(
                            uri,
                            arrayOf(android.provider.OpenableColumns.DISPLAY_NAME),
                            null,
                            null,
                            null
                        )?.use { cursor ->
                            if (cursor.moveToFirst()) cursor.getString(0) else null
                        }.orEmpty()
                        val extension = android.webkit.MimeTypeMap.getSingleton()
                            .getExtensionFromMimeType(mime)?.takeIf { it.isNotBlank() }
                            ?: originalName.substringAfterLast('.', "").takeIf { it.isNotBlank() }
                            ?: "media"
                        val safeBase = originalName.substringBeforeLast('.', originalName)
                            .filter { it.isLetterOrDigit() || it == ' ' || it == '_' || it == '-' || it == '.' }
                            .trim()
                            .take(80)
                            .ifBlank { "Shared_media" }
                        val directory = File(cacheDir, "shared_media").apply { mkdirs() }
                        val target = File(directory, "${java.util.UUID.randomUUID()}_${safeBase}.${extension}")
                        contentResolver.openInputStream(uri)?.use { input ->
                            target.outputStream().use { output -> input.copyTo(output) }
                        } ?: throw IllegalStateException("The shared media could not be opened.")
                        Triple(target.absolutePath, mime, originalName.ifBlank { target.name })
                    }
                }
                result.onSuccess { (sourcePath, mediaMime, displayName) ->
                    val request = OneTimeWorkRequestBuilder<SharedMediaImportWorker>()
                        .setInputData(
                            Data.Builder()
                                .putString(SharedMediaImportWorker.KEY_SOURCE_PATH, sourcePath)
                                .putString(SharedMediaImportWorker.KEY_MIME_TYPE, mediaMime)
                                .putString(SharedMediaImportWorker.KEY_DISPLAY_NAME, displayName)
                                .build()
                        )
                        .build()
                    WorkManager.getInstance(this@MainActivity).enqueue(request)
                    Toast.makeText(this@MainActivity, "Importing shared media…", Toast.LENGTH_SHORT).show()
                }.onFailure {
                    Toast.makeText(this@MainActivity, "Could not import shared media", Toast.LENGTH_SHORT).show()
                    android.util.Log.e("MobsterShare", "Shared media import failed", it)
                }
            }
        }
    }

    /**
     * Route external browser/social-app links through the same analyzer screen.
     * Chrome for Android and most Android apps hand links over via ACTION_SEND;
     * ACTION_VIEW also supports an explicit "Open with Mobster" handoff.
     */
    private fun createSharedLinkIntent(payload: SharePayload): android.content.Intent? {
        val sharedUrl = payload.url ?: return null
        val sourceKind = when (intent.action) {
            android.content.Intent.ACTION_VIEW -> "open_with"
            android.content.Intent.ACTION_SEND,
            android.content.Intent.ACTION_SEND_MULTIPLE,
            android.content.Intent.ACTION_PROCESS_TEXT -> "android_share"
            else -> "app_handoff"
        }
        return android.content.Intent(this, SearchActivity::class.java).apply {
            putExtra(SearchActivity.EXTRA_ANALYZE_URL, sharedUrl)
            putExtra(SearchActivity.EXTRA_SOURCE_KIND, sourceKind)
            putExtra(SearchActivity.EXTRA_SOURCE_PACKAGE, payload.sourcePackage.orEmpty())
            putExtra(SearchActivity.EXTRA_SHARE_DIAGNOSTICS, payload.diagnostics)
        }
    }

    private var clipboardLink by mutableStateOf<String?>(null)
    private var clipboardManager: ClipboardManager? = null
    private val clipboardListener = ClipboardManager.OnPrimaryClipChangedListener { refreshClipboardLink() }

    private fun refreshClipboardLink() {
        val raw = runCatching {
            clipboardManager?.primaryClip?.takeIf { it.itemCount > 0 }?.getItemAt(0)
                ?.coerceToText(this)?.toString()?.trim().orEmpty()
        }.getOrDefault("")
        val candidate = raw.takeIf {
            (it.startsWith("https://", true) || it.startsWith("http://", true)) &&
                android.util.Patterns.WEB_URL.matcher(it).matches()
        }
        clipboardLink = candidate
        candidate?.let { MediaDetectionCoordinator.submit(this, it, "clipboard") }
    }

    private val notificationPermission = registerForActivityResult(androidx.activity.result.contract.ActivityResultContracts.RequestPermission()) {
        MobsterNativePush.schedule(followUp = true)
    }

    override fun onResume() {
        super.onResume()
        clipboardManager = getSystemService(android.content.Context.CLIPBOARD_SERVICE) as ClipboardManager
        clipboardManager?.addPrimaryClipChangedListener(clipboardListener)
        refreshClipboardLink()
    }

    override fun onPause() {
        clipboardManager?.removePrimaryClipChangedListener(clipboardListener)
        clipboardManager = null
        super.onPause()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) refreshClipboardLink()
    }
    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        requestedTab = intent.getIntExtra(EXTRA_OPEN_TAB, -1)
            .takeIf { it in setOf(0, 2, 3, 5, 6, 7, 12, 14) } ?: -1
        val nativeTap = MobsterNativePush.tapAllowed(intent)
        val schema=intent.getStringExtra("native_notification_schema")
        val statusDestination=intent.getStringExtra("native_status_destination")
        incomingModerationNotice=nativeTap&&(schema==NativePushEnvelope.MODERATION_SCHEMA||(schema==NativePushEnvelope.STATUS_SCHEMA&&statusDestination=="account_status"))
        incomingRightsClaimNotice=nativeTap&&schema==NativePushEnvelope.STATUS_SCHEMA&&statusDestination=="rights_claims"
        if (nativeTap) requestedTab = 7
        if (requestedTab >= 0) navigationSequence++
        incomingNotificationId = (if (nativeTap) intent.getStringExtra("native_notification_id") else intent.getStringExtra("mobster_notification_id"))
            ?.takeIf { it.matches(Regex("[A-Za-z0-9_-]{16,80}")) }
        if (incomingNotificationId != null) notificationLaunchSequence++
        val payload = SharePayloadInspector.inspect(this, intent, referrer)
        importSharedMedia(payload)
        createSharedLinkIntent(payload)?.let(::startActivity)
    }
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        window.statusBarColor = android.graphics.Color.TRANSPARENT
        window.navigationBarColor = android.graphics.Color.TRANSPARENT
        val payload = SharePayloadInspector.inspect(this, intent, referrer)
        val sharedLinkIntent = createSharedLinkIntent(payload)
        importSharedMedia(payload)
        incomingAnalyzeUrl = null
        requestedTab = intent.getIntExtra(EXTRA_OPEN_TAB, -1)
            .takeIf { it in setOf(0, 2, 3, 5, 6, 7, 12, 14) } ?: -1
        val nativeTap = MobsterNativePush.tapAllowed(intent)
        val schema=intent.getStringExtra("native_notification_schema")
        val statusDestination=intent.getStringExtra("native_status_destination")
        incomingModerationNotice=nativeTap&&(schema==NativePushEnvelope.MODERATION_SCHEMA||(schema==NativePushEnvelope.STATUS_SCHEMA&&statusDestination=="account_status"))
        incomingRightsClaimNotice=nativeTap&&schema==NativePushEnvelope.STATUS_SCHEMA&&statusDestination=="rights_claims"
        if (nativeTap) requestedTab = 7
        if (requestedTab >= 0) navigationSequence++
        incomingNotificationId = (if (nativeTap) intent.getStringExtra("native_notification_id") else intent.getStringExtra("mobster_notification_id"))
            ?.takeIf { it.matches(Regex("[A-Za-z0-9_-]{16,80}")) }
        if (incomingNotificationId != null) notificationLaunchSequence++
        // Native session changes while this activity is already resumed must
        // also request the system permission once and reconcile registration.
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.RESUMED) {
                MobsterSession.accountId.collect { owner ->
                    if (owner != null) {
                        val prefs = getSharedPreferences("mobster_notification_permission", MODE_PRIVATE)
                        if (shouldPromptForNativePush(android.os.Build.VERSION.SDK_INT,
                                checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) ==
                                    android.content.pm.PackageManager.PERMISSION_GRANTED,
                                prefs.getBoolean("requested", false))) {
                            MobsterPermissionPolicy.recordNotificationPrompt(this@MainActivity)
                            notificationPermission.launch(android.Manifest.permission.POST_NOTIFICATIONS)
                        }
                        // Also reconcile when the OS permission has been revoked;
                        // the worker never registers a token without permission.
                        MobsterNativePush.schedule()
                    }
                }
            }
        }
        setContent {
            ExtractorApp(
                incomingAnalyzeUrl, clipboardLink, incomingNotificationId, notificationLaunchSequence,
                requestedTab, navigationSequence, feedNavigationModel, incomingModerationNotice,incomingRightsClaimNotice
            )
        }
        sharedLinkIntent?.let(::startActivity)
        // A dismissible welcome, never an authentication requirement. External
        // shares, notification launches and existing accounts must not be interrupted.
        if (savedInstanceState == null && intent.action == Intent.ACTION_MAIN &&
            sharedLinkIntent == null && requestedTab < 0 && incomingNotificationId == null) {
            val welcome = getSharedPreferences("mobster_first_launch", MODE_PRIVATE)
            if (!welcome.getBoolean("auth_prompt_seen", false)) {
                val signedIn = MobsterSession.accountId.value != null ||
                    runCatching { com.google.firebase.auth.FirebaseAuth.getInstance()
                        .currentUser?.let { !it.isAnonymous } == true }.getOrDefault(false)
                if (signedIn) {
                    welcome.edit().putBoolean("auth_prompt_seen", true).apply()
                } else {
                    runCatching {
                        startActivity(Intent(this, MobsterAuthenticationActivity::class.java)
                            .putExtra(MobsterAuthenticationActivity.EXTRA_FIRST_LAUNCH, true))
                        welcome.edit().putBoolean("auth_prompt_seen", true).apply()
                    }.onFailure { android.util.Log.w("MobsterWelcome", "Welcome unavailable", it) }
                }
            }
        }
    }
}

@Composable
private fun ExtractorApp(
    initialAnalyzeUrl: String? = null,
    clipboardUrl: String? = null,
    initialNotificationId: String? = null,
    notificationLaunchSequence: Int = 0,
    requestedTab: Int = -1,
    navigationSequence: Int = 0,
    feedNavigationModel:MobsterFeedNavigationViewModel,
    initialModerationNotice:Boolean=false,
    initialRightsClaimNotice:Boolean=false
) {
    val context = LocalContext.current
    val themePreferences = remember { context.getSharedPreferences("vidzap_settings", 0) }
    val systemDarkMode = isSystemInDarkTheme()
    // Keep System as a real selectable mode, not just a first-install default.
    // Migrate older explicit dark_mode choices without changing the user's appearance.
    var themeMode by remember {
        mutableStateOf(
            themePreferences.getString("theme_mode", null)
                ?.takeIf { it in setOf("system", "light", "dark") }
                ?: if (themePreferences.contains("dark_mode")) {
                    if (themePreferences.getBoolean("dark_mode", systemDarkMode)) "dark" else "light"
                } else {
                    "system"
                }
        )
    }
    val darkMode = when (themeMode) {
        "dark" -> true
        "light" -> false
        else -> systemDarkMode
    }
    fun updateThemeMode(mode: String) {
        if (mode !in setOf("system", "light", "dark")) return
        themeMode = mode
        themePreferences.edit()
            .putString("theme_mode", mode)
            // Retain the legacy value for older app code and downgrade compatibility.
            .putBoolean("dark_mode", mode == "dark" || (mode == "system" && systemDarkMode))
            .apply()
    }
    val setupPrefs = remember { context.getSharedPreferences("vidzap_settings", 0) }
    var showPermissionSetup by remember {
        mutableStateOf(!setupPrefs.getBoolean("permission_setup_seen", false))
    }
    VidzapTheme(darkMode) {
        SideEffect {
            val activity = context as? Activity
            activity?.window?.let { window ->
                WindowInsetsControllerCompat(window, window.decorView).apply {
                    isAppearanceLightStatusBars = !darkMode
                    isAppearanceLightNavigationBars = !darkMode
                }
            }
        }
        Box(Modifier.fillMaxSize()) {
            ExtractorScreen(
                themeMode = themeMode,
                onThemeModeChange = ::updateThemeMode,
                initialAnalyzeUrl = initialAnalyzeUrl,
                clipboardUrl = clipboardUrl,
                initialNotificationId = initialNotificationId,
                notificationLaunchSequence = notificationLaunchSequence,
                requestedTab = requestedTab,
                navigationSequence = navigationSequence,
                feedNavigationModel = feedNavigationModel,
                initialModerationNotice=initialModerationNotice,
                initialRightsClaimNotice=initialRightsClaimNotice
            )
            if (showPermissionSetup) {
                PermissionSetupWizard(
                    onFinish = {
                        setupPrefs.edit().putBoolean("permission_setup_seen", true).apply()
                        showPermissionSetup = false
                    }
                )
            }
        }
    }
}

@Composable
private fun ExtractorScreen(
    themeMode: String,
    onThemeModeChange: (String) -> Unit,
    initialAnalyzeUrl: String? = null,
    clipboardUrl: String? = null,
    initialNotificationId: String? = null,
    notificationLaunchSequence: Int = 0,
    requestedTab: Int = -1,
    navigationSequence: Int = 0,
    feedNavigationModel:MobsterFeedNavigationViewModel,
    initialModerationNotice:Boolean=false,
    initialRightsClaimNotice:Boolean=false
) {
    val context = LocalContext.current
    val downloadScope = rememberCoroutineScope()
    val nativeFeedOwner by MobsterSession.accountId.collectAsState()
    val socialFailure by MobsterSocialOutbox.failures.collectAsState()
    LaunchedEffect(nativeFeedOwner,socialFailure) {
        if(nativeFeedOwner!=null && socialFailure!=null) {
            Toast.makeText(context,socialFailure,Toast.LENGTH_LONG).show()
            MobsterSocialOutbox.clearStatus()
        }
    }
    MobsterRealtimeLease(nativeFeedOwner)
    MobsterSocialHost(nativeFeedOwner)
    val legacyAuth = remember { com.google.firebase.auth.FirebaseAuth.getInstance() }
    var legacyFeedOwner by remember(legacyAuth) { mutableStateOf(legacyAuth.currentUser?.uid) }
    DisposableEffect(legacyAuth) {
        val listener = com.google.firebase.auth.FirebaseAuth.AuthStateListener { legacyFeedOwner = it.currentUser?.uid }
        legacyAuth.addAuthStateListener(listener)
        onDispose { legacyAuth.removeAuthStateListener(listener) }
    }
    val feedSessionGeneration by MobsterSession.sessionGeneration.collectAsState()
    val feedNavigation = remember(feedNavigationModel,nativeFeedOwner,legacyFeedOwner,feedSessionGeneration) {
        val native = nativeFeedOwner
        val legacy = legacyFeedOwner
        val generation = feedSessionGeneration
        val current = { MobsterSession.accountId.value == native && legacyAuth.currentUser?.uid == legacy &&
            MobsterSession.sessionGeneration.value == generation }
        feedNavigationModel.bind(MobsterFeedNavigationViewModel.Identity(native,legacy,generation)) {
            MobsterFeedNavigationCache(disk=MobsterNormalizedFeedStore(context.applicationContext,native,legacy,stillCurrent=current),
                stillCurrent=current)
        }
    }
    val feedCacheReady by key(feedNavigation) {
        produceState(feedNavigation.prepared) {
            feedNavigation.prepare()
            value = true
        }
    }
    var activeTab by rememberSaveable {
        mutableIntStateOf(
            requestedTab.takeIf { it in setOf(0, 2, 3, 5, 6, 7, 12, 14) }?.let { if(it==6) 2 else if(it==14) 5 else it }
                ?: if (initialNotificationId != null) 5 else 0
        )
    }
    var showCreate by remember { mutableStateOf(false) }
    var createMode by rememberSaveable { mutableStateOf<MobsterCreateMode?>(null) }
    var createOwner by rememberSaveable { mutableStateOf<String?>(null) }
    var createReturnTab by rememberSaveable { mutableIntStateOf(0) }
    LaunchedEffect(nativeFeedOwner, activeTab) {
        if (activeTab == 13 && (createOwner == null || nativeFeedOwner != createOwner)) {
            createMode = null
            createOwner = null
            activeTab = createReturnTab
        }
    }
    var lastVideoNavigationTab by remember { mutableIntStateOf(activeTab) }
    LaunchedEffect(activeTab) {
        if (lastVideoNavigationTab != activeTab) {
            VideoPresentation.cancelPendingSourceLookup()
            // A watched video remains available while browsing ordinary app tabs.
            // Shorts, Music and creation own separate media surfaces.
            if (!VideoPresentation.active || activeTab in setOf(2, 12, 13)) {
                VideoPresentation.close()
                MobsterPlaybackService.stopForSurfaceChange()
                if (activeTab == 12) MobsterPlaybackService.restoreSuspendedMusicIfIdle()
            }
            lastVideoNavigationTab = activeTab
        }
    }
    var selectedNotification by remember { mutableStateOf<MobsterNotification?>(null) }
    var selectedNotificationSequence by remember { mutableIntStateOf(0) }
    var historyReturnTab by rememberSaveable { mutableIntStateOf(if (initialNotificationId != null) 5 else 0) }
    var downloadsReturnTab by rememberSaveable { mutableIntStateOf(0) }
    var handledUploadNoticeSequence by rememberSaveable { mutableIntStateOf(-1) }
    var handledNativeNoticeSequence by rememberSaveable { mutableIntStateOf(-1) }
    var notificationsReturnTab by rememberSaveable { mutableIntStateOf(0) }
    var aboutReturnTab by rememberSaveable { mutableIntStateOf(5) }
    var homeReselectKey by rememberSaveable { mutableIntStateOf(0) }
    var url by remember { mutableStateOf("") }
    var title by remember { mutableStateOf("") }
    var formats by remember { mutableStateOf(emptyList<VideoFormat>()) }
    var selected by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("Search for a video or open a website to get started.") }
    var diagnostics by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var analyzed by remember { mutableStateOf(false) }
    var dismissedClipboardUrl by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(clipboardUrl) {
        if (clipboardUrl.isNullOrBlank()) dismissedClipboardUrl = null
    }
    LaunchedEffect(initialNotificationId, notificationLaunchSequence) {
        if (!initialNotificationId.isNullOrBlank()) activeTab = if (MobsterSession.accountId.value != null) 7 else 5
    }
    LaunchedEffect(requestedTab, navigationSequence) {
        if (requestedTab in setOf(0, 2, 3, 5, 6, 7, 12, 14)) activeTab = if(requestedTab==6) 2 else if(requestedTab==14) 5 else requestedTab
    }
    BackHandler(enabled = true) {
        if (showCreate) {
            showCreate = false
        } else if (activeTab == 13) {
            createMode = null
            createOwner = null
            activeTab = createReturnTab
        } else if (activeTab == 7) {
            activeTab = notificationsReturnTab
        } else if (activeTab == 1) {
            // Return to the surface that opened History (Home or Me).
            activeTab = historyReturnTab
        } else if (activeTab == 3) {
            // Downloads return to the Home or Me surface that opened them.
            activeTab = downloadsReturnTab
        } else if (activeTab == 4) {
            activeTab = 5
        } else if (activeTab == 8) {
            activeTab = aboutReturnTab
        } else if (activeTab != 0) {
            activeTab = 0
        } else {
            // Keep the task alive in the background instead of finishing MainActivity.
            (context as? Activity)?.moveTaskToBack(false)
        }
    }

    suspend fun analyze() {
        busy = true
        analyzed = false
        title = ""
        formats = emptyList()
        diagnostics = ""
        status = "Analyzing link…"
        try {
            val result = withContext(Dispatchers.IO) {
                ensureVidzapPython(context)
                Python.getInstance().getModule("ytdlp_bridge")
                    .callAttr("analyze", url.trim(), context.applicationInfo.nativeLibraryDir + "/libqjs.so").toString()
            }
            val json = JSONObject(result)
            if (!json.optBoolean("ok", true)) {
                val error = json.optString("error", "Unknown extraction error")
                val host = json.optString("host", "unknown host")
                val version = json.optString("yt_dlp_version", "unknown")
                diagnostics = json.optString("diagnostics", "No additional extractor details.")
                status = "Couldn't analyze $host: $error\nyt-dlp version: $version"
                analyzed = true
                return
            }
            title = json.optString("title", "Video")
            val array = json.getJSONArray("formats")
            val found = buildList {
                for (i in 0 until array.length()) {
                    val f = array.getJSONObject(i)
                    val bytes = f.optLong("filesize", 0L)
                    val size = if (bytes > 0) " • " + formatSize(bytes) else ""
                    val resolution = f.optString("resolution", "Unknown")
                    val isAudioOnly = resolution.startsWith("Audio only")
                    val formatHint = when {
                        isAudioOnly -> ""
                        f.optBoolean("separate", false) -> " • Merge required"
                        else -> " • Audio + video"
                    }
                    add(VideoFormat(
                        f.getString("format_id"),
                        resolution + " • " + f.optString("ext", "video") +
                            formatHint + size,
                        f.optString("ext", "mp4"),
                        bytes
                    ))
                }
            }
            formats = found
            val preferredQuality = context.getSharedPreferences("vidzap_settings", 0)
                .getString("default_quality", "Best available") ?: "Best available"
            selected = when (preferredQuality) {
                "Best available" -> json.optString("default_format_id")
                    .takeIf { id -> id.isNotBlank() && found.any { it.id == id } }
                    ?: found.firstOrNull()?.id.orEmpty()
                "Audio only" -> found.firstOrNull { it.label.startsWith("Audio only") }?.id
                    ?: found.firstOrNull()?.id.orEmpty()
                else -> found.firstOrNull { it.label.startsWith(preferredQuality) }?.id
                    ?: found.firstOrNull()?.id.orEmpty()
            }
            status = if (found.isEmpty()) {
                "The link was recognized, but no compatible combined or mergeable MP4/M4A formats were found."
            } else {
                "Found ${found.size} downloadable format(s). Choose a quality."
            }
            analyzed = true
        } catch (e: Exception) {
            status = "Analysis error: ${e.message ?: "Unknown error"}"
            analyzed = true
        } finally {
            busy = false
        }
    }

    LaunchedEffect(initialAnalyzeUrl) {
        if (!initialAnalyzeUrl.isNullOrBlank()) { url = initialAnalyzeUrl; analyze() }
    }

    fun startDownload() {
        val downloadRoot = context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: context.filesDir
        val jobDir = File(downloadRoot, "mobster_jobs/${java.util.UUID.randomUUID()}")
        val requestData = Data.Builder()
            .putString(DownloadWorker.KEY_URL, url.trim())
            .putString(DownloadWorker.KEY_FORMAT, selected)
            .putString(DownloadWorker.KEY_TITLE, title.ifBlank { "Mobster download" })
            .putString(DownloadWorker.KEY_JOB_DIR, jobDir.absolutePath)
            .build()
        val request = OneTimeWorkRequestBuilder<DownloadWorker>()
            .setConstraints(DownloadWorker.networkConstraints(context))
            .setInputData(requestData)
            .addTag(DownloadWorker.TAG)
            .build()
        // SharedPreferences.commit() is intentionally kept off the Compose UI
        // thread. Only clear the analysis card after the durable snapshot and
        // WorkManager enqueue have both succeeded.
        busy = true
        downloadScope.launch {
            val queued = runCatching {
                withContext(Dispatchers.IO) {
                    DownloadTaskManager.enqueue(context, request, requestData)
                }
            }
            if (queued.isSuccess) {
                Toast.makeText(context, "Downloading started...", Toast.LENGTH_SHORT).show()
                title = ""
                formats = emptyList()
                selected = ""
                diagnostics = ""
                analyzed = true
                status = "Search for a video or open a website to get started."
            } else {
                status = "Could not queue this download. Please try again."
                android.util.Log.e("MobsterDownload", "Could not persist and enqueue download.", queued.exceptionOrNull())
            }
            busy = false
        }
    }

    var musicMiniVisible by remember { mutableStateOf(false) }
    var musicExpanded by remember { mutableStateOf(false) }
    var meRootSurface by remember { mutableStateOf(true) }
    var musicRootSurface by remember { mutableStateOf(true) }
    val showBottomNavigation = !musicExpanded && (activeTab == 0 || activeTab == 2 ||
        (activeTab == 5 && meRootSurface) || (activeTab == 12 && musicRootSurface))
    val layoutDirection = LocalLayoutDirection.current
    LaunchedEffect(activeTab) {
        if (activeTab != 5) meRootSurface = true
        if (activeTab != 12) musicRootSurface = true
    }
    val destinationState = key(nativeFeedOwner, legacyFeedOwner) { rememberSaveableStateHolder() }
    val backdrop = rememberHazeState()
    CompositionLocalProvider(LocalMobsterBackdrop provides backdrop) {
    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        contentWindowInsets = WindowInsets.safeDrawing,
        bottomBar = {
            Column {
                if (showBottomNavigation) {
                    MobsterBottomBar(
                        selectedTab = if (showCreate) 13 else activeTab,
                        immersive = activeTab == 2
                    ) { destination ->
                        if (destination == 13) showCreate = true
                        else if (destination == 0 && activeTab == 0) homeReselectKey++
                        else {
                            if (destination == 3) downloadsReturnTab = activeTab
                            activeTab = destination
                        }
                    }
                }
            }
        }
    ) { padding ->
        val navigationTailClearance = if (showBottomNavigation) padding.calculateBottomPadding() else 0.dp
        val scrollPadding = if (showBottomNavigation) PaddingValues(
            start = padding.calculateStartPadding(layoutDirection),
            top = padding.calculateTopPadding(),
            end = padding.calculateEndPadding(layoutDirection)
        ) else padding
        Box(Modifier.fillMaxSize()) {
        // Home and Music lists scroll behind the floating capsules. Other destinations
        // retain their existing safe layout clearance for fixed or unaudited content.
        Box(Modifier.fillMaxSize().then(if (showBottomNavigation || musicMiniVisible) Modifier.hazeSource(backdrop) else Modifier).padding(bottom = if (musicMiniVisible && activeTab !in setOf(0, 2, 12, 13) && !(activeTab == 5 && meRootSurface))
            MobsterMusicMiniPlayerHeight else 0.dp)) {
        CompositionLocalProvider(LocalMobsterFeedNavigation provides feedNavigation) {
        key(feedNavigation) {
        val stateKey = if (activeTab == 13) "create" else activeTab.toString()
        LaunchedEffect(activeTab) { if (activeTab != 13) destinationState.removeState("create") }
        destinationState.SaveableStateProvider(stateKey) {
        if (!feedCacheReady && activeTab in setOf(0, 2, 12)) {
            // Load the local checkpoint before starting network work. Keep
            // navigation available, with a content-shaped cold-start placeholder.
            Column(Modifier.fillMaxSize().padding(MobsterSpacing.md),
                verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                repeat(3) {
                    Surface(Modifier.fillMaxWidth().aspectRatio(16f / 9f),
                        shape = androidx.compose.foundation.shape.RoundedCornerShape(MobsterCorners.card),
                        color = MaterialTheme.colorScheme.surfaceVariant) {}
                }
            }
        } else when (activeTab) {
            0 -> Box(Modifier.fillMaxSize().padding(scrollPadding)) {
                HomeDashboard(
                    onSearch = {
                        if (!VideoPresentation.releaseForNavigation()) MobsterPlaybackService.stopForSurfaceChange()
                        context.startActivity(DiscoverySearchActivity.createIntent(context))
                    },
                    onOpenNotifications = { notificationsReturnTab = 0; activeTab = 7 },
                    onOpenMovies = { activeTab = 11 },
                    onOpenMusic = { activeTab = 12 },
                    homeReselectKey = homeReselectKey,
                    musicTailClearance = navigationTailClearance + (if (musicMiniVisible) MobsterMusicMiniPlayerHeight else 0.dp),
                )
            }
            1 -> Box(Modifier.fillMaxSize().padding(padding)) { WatchHistoryScreen(onBack = { activeTab = historyReturnTab }) }
            2 -> Box(Modifier.fillMaxSize()) {
                ShortsFeedScreen(modifier = Modifier.fillMaxSize(),
                    navTailClearance = padding.calculateBottomPadding() +
                        (if (musicMiniVisible) MobsterMusicMiniPlayerHeight else 0.dp))
            }
            13 -> Box(Modifier.fillMaxSize().padding(padding)) {
                val owner = createOwner
                val mode = createMode
                if (owner != null && owner == nativeFeedOwner && mode != null) {
                    key(owner, mode) {
                        MobsterCreateScreen(owner, mode, onBack = {
                            createMode = null
                            createOwner = null
                            activeTab = createReturnTab
                        })
                    }
                }
            }
            12 -> Box(Modifier.fillMaxSize().padding(scrollPadding)) {
                MobsterMusicLibrary(onDownloads = { downloadsReturnTab = 12; activeTab = 3 },
                    navigationTailClearance = navigationTailClearance,
                    onRootSurfaceChanged = { musicRootSurface = it })
            }
            3 -> Box(Modifier.fillMaxSize().padding(padding)) { DownloadsScreen(onBack = { activeTab = downloadsReturnTab }) }
            4 -> Box(Modifier.fillMaxSize().padding(padding)) {
                SettingsScreen(
                    themeMode = themeMode,
                    onThemeModeChange = onThemeModeChange,
                    onBack = { activeTab = 5 },
                    onOpenAbout = { aboutReturnTab = 4; activeTab = 8 }
                )
            }
            7 -> Box(Modifier.fillMaxSize().padding(padding)) {
                val nativeOwner = nativeFeedOwner
                if (nativeOwner != null) {
                    androidx.compose.runtime.key(nativeOwner) {
                        MobsterNativeNotificationScreen(nativeOwner, launchId=initialNotificationId,launchModeration=initialModerationNotice,launchRightsClaim=initialRightsClaimNotice,
                            launchSequence=notificationLaunchSequence, launchHandled=handledNativeNoticeSequence,
                            onLaunchHandled={ handledNativeNoticeSequence=it }, onBack = { activeTab = notificationsReturnTab })
                    }
                } else {
                    MobsterNotificationsSection(
                        expectedUid = legacyFeedOwner,
                        startExpanded = true,
                        onOpenNotification = { notification ->
                            selectedNotification = notification
                            selectedNotificationSequence++
                            activeTab = 5
                        }
                    )
                }
            }
            5 -> Box(Modifier.fillMaxSize().padding(if (meRootSurface) scrollPadding else padding)) {
                MeScreen(
                    onOpenHistory = {
                        if (MobsterSession.accountId.value == null && MobsterBackend.currentUser == null) context.startActivity(android.content.Intent(context, MobsterAuthenticationActivity::class.java))
                        else { historyReturnTab = 5; activeTab = 1 }
                    },
                    onOpenDownloads = { downloadsReturnTab = 5; activeTab = 3 },
                    onOpenSettings = { activeTab = 4 },
                    notificationId = selectedNotification?.id ?: initialNotificationId,
                    notificationLaunchSequence = notificationLaunchSequence + selectedNotificationSequence,
                    notification = selectedNotification,
                    onNotificationHandled = { selectedNotification = null },
                    openUploads = requestedTab==14 && navigationSequence!=handledUploadNoticeSequence,
                    onUploadsOpened = { handledUploadNoticeSequence=navigationSequence },
                    navigationTailClearance = navigationTailClearance +
                        (if (musicMiniVisible && meRootSurface) MobsterMusicMiniPlayerHeight else 0.dp),
                    onRootSurfaceChanged = { meRootSurface = it }
                )
            }
            8 -> Box(Modifier.fillMaxSize().padding(padding)) {
                AboutScreen(onBack = { activeTab = aboutReturnTab })
            }
            9 -> Box(Modifier.fillMaxSize().padding(padding)) {
                MeScreen(
                    onOpenHistory = {
                        if (MobsterSession.accountId.value == null && MobsterBackend.currentUser == null) context.startActivity(android.content.Intent(context, MobsterAuthenticationActivity::class.java))
                        else { historyReturnTab = 0; activeTab = 1 }
                    },
                    onOpenDownloads = { downloadsReturnTab = 0; activeTab = 3 },
                    onOpenSettings = { activeTab = 4 },
                    startInCommunity = true,
                    onExitCommunity = { activeTab = 0 }
                )
            }
            11 -> Box(Modifier.fillMaxSize().padding(padding)) {
                StremioCatalogueScreen(
                    onBack = { activeTab = 0 },
                    onPlayArchive = { pageUrl, title, thumbnail ->
                        launchMobsterAudioOrActivity(context, Intent(VideoRequest.ACTION).apply {
                            putExtra(VideoRequest.EXTRA_PLAYER_URL, pageUrl)
                            putExtra(VideoRequest.EXTRA_PLAYER_TITLE, title)
                            putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL, thumbnail)
                            putExtra(VideoRequest.EXTRA_PLAYER_PLATFORM, "Internet Archive")
                            putExtra(VideoRequest.EXTRA_PLAYER_UPLOADER, "Internet Archive")
                        })
                    }
                )
            }
        }
        }
        }
        }
        }
        if (activeTab != 13) {
            MobsterPlaybackMiniPlayer(
                audioOnlySurface = activeTab == 2,
                onMusicVisibleChanged = { musicMiniVisible = it },
                onMusicExpandedChanged = { musicExpanded = it },
                modifier = Modifier.align(Alignment.BottomEnd).padding(padding),
                onOpen = { mediaUrl, title, artwork, _ ->
                    launchMobsterAudioOrActivity(context, Intent(VideoRequest.ACTION).apply {
                        putExtra(VideoRequest.EXTRA_PLAYER_URL, mediaUrl)
                        putExtra(VideoRequest.EXTRA_PLAYER_TITLE, title)
                        putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL, artwork)
                        putExtra(VideoRequest.EXTRA_PLAYER_SURFACE, "home")
                    })
                }
            )
        }
        if (showCreate) {
            MobsterCreateSheet(onDismiss = { showCreate = false }) { mode ->
                showCreate = false
                val owner = MobsterSession.accountId.value
                if (owner == null) {
                    context.startActivity(Intent(context, MobsterAuthenticationActivity::class.java))
                } else {
                    createReturnTab = activeTab
                    createOwner = owner
                    createMode = mode
                    activeTab = 13
                }
            }
        }
        if (activeTab == 0 && !VideoPresentation.active && clipboardUrl?.isNotBlank() == true &&
            clipboardUrl != dismissedClipboardUrl
        ) {
            ClipboardDownloadPrompt(
                url = clipboardUrl,
                onDismiss = { dismissedClipboardUrl = clipboardUrl }
            )
        }
        }
    }
    }
}

private fun formatSize(bytes: Long): String {
    val mb = bytes / (1024.0 * 1024.0)
    return DecimalFormat("0.0").format(mb) + " MB"
}

private fun copyToDownloads(source: File, context: android.content.Context): Uri? {
    if (android.os.Build.VERSION.SDK_INT < 29) return null
    val folder = context.getSharedPreferences("vidzap_settings", 0)
        .getString("download_location", "Downloads/Mobster") ?: "Downloads/Mobster"
    val relativePath = if (folder.startsWith("Movies/")) {
        Environment.DIRECTORY_MOVIES + "/Mobster"
    } else {
        Environment.DIRECTORY_DOWNLOADS + "/Mobster"
    }
    val mime = when (source.extension.lowercase()) {
        "mp4", "m4v" -> "video/mp4"
        "webm" -> "video/webm"
        "mp3" -> "audio/mpeg"
        "m4a", "aac" -> "audio/mp4"
        else -> "application/octet-stream"
    }
    val values = ContentValues().apply {
        put(MediaStore.MediaColumns.DISPLAY_NAME, source.name)
        put(MediaStore.MediaColumns.MIME_TYPE, mime)
        put(MediaStore.MediaColumns.RELATIVE_PATH, relativePath)
    }
    val collection = if (folder.startsWith("Movies/")) {
        MediaStore.Files.getContentUri("external")
    } else {
        MediaStore.Downloads.EXTERNAL_CONTENT_URI
    }
    val uri = context.contentResolver.insert(collection, values) ?: return null
    context.contentResolver.openOutputStream(uri)?.use { output ->
        source.inputStream().use { input -> input.copyTo(output) }
    }
    return uri
}


/**
 * Muxes an MP4 video-only stream and an M4A/AAC audio-only stream without
 * transcoding. This supports compatible MP4 codecs on the current Android device.
 */
private fun mergeSeparateStreams(videoFile: File, audioFile: File): File {
    if (!videoFile.isFile || !audioFile.isFile) {
        throw IllegalStateException("One of the downloaded media streams is missing.")
    }

    val outputFile = File(videoFile.parentFile, videoFile.nameWithoutExtension + "_Mobster.mp4")
    if (outputFile.exists()) outputFile.delete()

    val videoExtractor = MediaExtractor()
    val audioExtractor = MediaExtractor()
    var muxer: MediaMuxer? = null
    var muxerStarted = false

    try {
        videoExtractor.setDataSource(videoFile.absolutePath)
        audioExtractor.setDataSource(audioFile.absolutePath)

        var videoSourceTrack = -1
        var audioSourceTrack = -1
        var videoFormat: MediaFormat? = null
        var audioFormat: MediaFormat? = null

        for (i in 0 until videoExtractor.trackCount) {
            val format = videoExtractor.getTrackFormat(i)
            if (format.getString(MediaFormat.KEY_MIME)?.startsWith("video/") == true) {
                videoSourceTrack = i
                videoFormat = format
                break
            }
        }
        for (i in 0 until audioExtractor.trackCount) {
            val format = audioExtractor.getTrackFormat(i)
            if (format.getString(MediaFormat.KEY_MIME)?.startsWith("audio/") == true) {
                audioSourceTrack = i
                audioFormat = format
                break
            }
        }
        if (videoSourceTrack < 0 || audioSourceTrack < 0 ||
            videoFormat == null || audioFormat == null
        ) {
            throw IllegalStateException("The selected streams do not contain compatible audio and video tracks.")
        }

        videoExtractor.selectTrack(videoSourceTrack)
        audioExtractor.selectTrack(audioSourceTrack)

        muxer = MediaMuxer(outputFile.absolutePath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
        val outputVideoTrack = muxer.addTrack(videoFormat)
        val outputAudioTrack = muxer.addTrack(audioFormat)
        muxer.start()
        muxerStarted = true

        fun copySamples(extractor: MediaExtractor, outputTrack: Int, format: MediaFormat) {
            val maxInput = if (format.containsKey(MediaFormat.KEY_MAX_INPUT_SIZE)) {
                format.getInteger(MediaFormat.KEY_MAX_INPUT_SIZE)
            } else {
                1024 * 1024
            }
            val buffer = ByteBuffer.allocateDirect(maxOf(maxInput, 1024 * 1024))
            val info = MediaCodec.BufferInfo()
            while (true) {
                buffer.clear()
                val sampleSize = extractor.readSampleData(buffer, 0)
                if (sampleSize < 0) break
                val codecFlags = codecFlagsForExtractorSample(extractor.sampleFlags)
                info.set(0, sampleSize, extractor.sampleTime, codecFlags)
                muxer!!.writeSampleData(outputTrack, buffer, info)
                if (!extractor.advance()) break
            }
        }

        copySamples(videoExtractor, outputVideoTrack, videoFormat)
        copySamples(audioExtractor, outputAudioTrack, audioFormat)
        return outputFile
    } catch (e: Exception) {
        outputFile.delete()
        throw IllegalStateException("Could not combine the separate streams: \${e.message}", e)
    } finally {
        if (muxerStarted) {
            try { muxer?.stop() } catch (_: Exception) {}
        }
        try { muxer?.release() } catch (_: Exception) {}
        videoExtractor.release()
        audioExtractor.release()
    }
}
