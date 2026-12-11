package com.inzyhere.universalvideoextractor

import android.os.SystemClock
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import org.json.JSONObject
import java.io.IOException
import java.time.Instant
import java.util.UUID
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive

/** Dedicated, uncached HLS transport. Never attach a viewer credential to VOD or arbitrary URLs. */
internal object MobsterLivePlayback {
    private val origin = BuildConfig.MOBSTER_LIVE_HLS_ORIGIN
    val configured: Boolean get() = origin.isNotBlank()
    private val resource = Regex("[A-Za-z0-9][A-Za-z0-9_-]{0,119}\\.(?:m3u8|mp4|m4s|ts)")

    internal fun validRoom(id: String): Boolean =
        runCatching { UUID.fromString(id).toString() == id }.getOrDefault(false)

    internal fun allowedResource(base: String, room: String, url: String): Boolean {
        if (!validRoom(room)) return false
        val root = base.toHttpUrlOrNull() ?: return false
        val target = url.toHttpUrlOrNull() ?: return false
        if (root.scheme != "https" || root.encodedPath != "/" || root.query != null ||
            root.fragment != null || root.username.isNotEmpty() || root.password.isNotEmpty()) return false
        if (target.scheme != root.scheme || target.host != root.host || target.port != root.port ||
            target.query != null || target.fragment != null || target.username.isNotEmpty() ||
            target.password.isNotEmpty()) return false
        val prefix = "/hls/$room/"
        return target.encodedPath.startsWith(prefix) && resource.matches(target.encodedPath.removePrefix(prefix))
    }

    internal class Grant(val token: String, val expiry: Instant, val deadline: Long) {
        fun valid(now: Long = SystemClock.elapsedRealtime(), wall: Instant = Instant.now()) =
            now < deadline && wall.isBefore(expiry)
        override fun toString() = "LiveGrant(redacted)"
    }

    suspend fun issue(owner: String, room: String): Grant {
        require(configured && validRoom(room))
        check(MobsterSession.accountId.value == owner)
        val start = SystemClock.elapsedRealtime()
        val response = MobsterSession.authenticated("POST", "/live/rooms/$room/grants/view/issue",
            JSONObject(), expectedId = owner)
        currentCoroutineContext().ensureActive()
        check(MobsterSession.accountId.value == owner)
        require(response.optString("roomId") == room && response.optString("purpose") == "view")
        if (response.optString("playbackPolicy") != "protected_hls")
            throw AccountError(503, "Live playback is not available for this room.")
        val token = response.getString("grant")
        require(MobsterNativeLiveApi.opaque(token,43,43))
        val expiry = Instant.parse(response.getString("expiresAt"))
        val grant = Grant(token,expiry,start+120_000L)
        require(grant.valid())
        return grant
    }

    suspend fun renew(owner: String, room: String, current: Grant): Grant {
        require(configured && validRoom(room) && current.valid())
        check(MobsterSession.accountId.value == owner)
        val start = SystemClock.elapsedRealtime()
        val response = MobsterSession.authenticated("POST", "/live/rooms/$room/grants/view/renew",
            JSONObject().put("grant",current.token), expectedId = owner)
        currentCoroutineContext().ensureActive()
        check(MobsterSession.accountId.value == owner)
        require(response.optString("roomId") == room && response.optString("purpose") == "view" &&
            response.optString("playbackPolicy") == "protected_hls")
        val expiry = Instant.parse(response.getString("expiresAt"))
        require(!expiry.isBefore(current.expiry))
        return Grant(current.token,expiry,start+120_000L).also { require(it.valid()) }
    }

    fun manifest(room: String): String {
        require(configured && validRoom(room))
        return "$origin/hls/$room/index.m3u8".also { require(allowedResource(origin,room,it)) }
    }

    fun http(owner: String, room: String, grant: AtomicReference<Grant?>): OkHttpClient =
        OkHttpClient.Builder()
            .followRedirects(false).followSslRedirects(false)
            .retryOnConnectionFailure(false)
            .connectTimeout(10,TimeUnit.SECONDS).readTimeout(15,TimeUnit.SECONDS)
            .callTimeout(20,TimeUnit.SECONDS)
            .addInterceptor { chain ->
                val request = chain.request()
                val current = grant.get()
                if (MobsterSession.accountId.value != owner || current == null || !current.valid() ||
                    request.method != "GET" || !allowedResource(origin,room,request.url.toString()) ||
                    request.header("Range") != null) throw IOException("Live resource not authorized")
                chain.proceed(request.newBuilder().header("Authorization","Bearer "+current.token)
                    .header("Cache-Control","no-store").build())
            }.build()
}
