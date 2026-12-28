package com.inzyhere.universalvideoextractor

import android.net.Uri
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.security.MessageDigest
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.supervisorScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject

/**
 * KLIPY's free ad-disabled integration is direct-client only. Never route this
 * through MobsterSession, use a server credential, or cache its media on disk.
 * MobsterSession only supplies an authenticated, account-scoped client capability.
 * The client app key lives only for one operation, never in the APK or a cache.
 */
internal object MobsterKlipyClient {
    private const val pageSize = 16
    private const val maxJsonBytes = 512 * 1024
    private val slugPattern = Regex("[A-Za-z0-9_-]{1,180}")
    private val clientKeyPattern = Regex("[A-Za-z0-9._~-]{1,180}")

    internal fun clientKeyFromConfig(body: JSONObject): String? =
        if (body.optBoolean("enabled") && body.optBoolean("directClient") &&
            body.optString("source") == "klipy")
            (body.opt("clientAppKey") as? String)?.takeIf { clientKeyPattern.matches(it) }
        else null

    // No retained instance across operations or sessions. Reject in-flight
    // results after account replacement, including re-login to the same UUID.
    internal fun kindsFromConfig(body:JSONObject):Set<MobsterExpressionKind> {
        val rows=body.optJSONArray("mediaKinds") ?: return setOf(MobsterExpressionKind.GIF)
        return (0 until rows.length()).mapNotNull { MobsterExpressionKind.parse(rows.optString(it)) }.toSet()
            .ifEmpty { setOf(MobsterExpressionKind.GIF) }
    }

    private class Capability(val owner: String, val generation: Long, val key: String,
                             val kinds:Set<MobsterExpressionKind>) {
        fun requireCurrent() {
            if (MobsterSession.accountId.value != owner ||
                MobsterSession.sessionGeneration.value != generation)
                throw IOException("GIF account changed")
        }
    }

    private suspend fun capability(owner: String): Capability? {
        val generation = MobsterSession.sessionGeneration.value
        if (MobsterSession.accountId.value != owner) throw IOException("GIF account changed")
        val config = MobsterSession.authenticated("GET", "/community/comment-gifs/client-config",
            expectedId = owner)
        if (MobsterSession.accountId.value != owner ||
            MobsterSession.sessionGeneration.value != generation)
            throw IOException("GIF account changed")
        return clientKeyFromConfig(config)?.let { Capability(owner,generation,it,kindsFromConfig(config)) }
    }

    private val http = OkHttpClient.Builder()
        .followRedirects(false)
        .followSslRedirects(false)
        .retryOnConnectionFailure(false)
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(12, TimeUnit.SECONDS)
        .callTimeout(15, TimeUnit.SECONDS)
        .build()

    internal data class Page(val items: List<MobsterGif>, val nextPage: Int?,
                             val nextKinds:Set<MobsterExpressionKind> = emptySet(),
                             val failedKinds:Set<MobsterExpressionKind> = emptySet())

    // A stable, provider-scoped pseudonym; not the Mobster UUID, session or username.
    internal fun customerId(owner: String): String =
        MessageDigest.getInstance("SHA-256")
            .digest(("mobster-klipy-v1:" + owner).toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it.toInt() and 255) }

    private fun endpoint(cap:Capability,operation:String,slug:String?=null,
                         kind:MobsterExpressionKind=MobsterExpressionKind.GIF):HttpUrl.Builder {
        cap.requireCurrent()
        return HttpUrl.Builder().scheme("https").host("api.klipy.com")
            .addPathSegment("api").addPathSegment("v1").addPathSegment(cap.key)
            .addPathSegment(kind.endpoint).addPathSegment(operation).apply {
                if (slug != null) {
                    require(slugPattern.matches(slug))
                    addPathSegment(slug)
                }
            }
    }

    private suspend fun request(cap: Capability, url: HttpUrl, body: JSONObject? = null): JSONObject =
        withContext(Dispatchers.IO) {
            ensureActive()
            cap.requireCurrent()
            val builder = Request.Builder().url(url).header("Accept", "application/json")
            if (body != null) builder.post(body.toString().toRequestBody("application/json".toMediaType()))
            http.newCall(builder.build()).execute().use { response ->
                if (!response.isSuccessful) throw ProviderHttpFailure(response.code)
                val input = response.body?.byteStream() ?: throw IOException("Missing GIF response")
                val data = ByteArrayOutputStream()
                val buffer = ByteArray(8192)
                while (true) {
                    ensureActive()
                    cap.requireCurrent()
                    val count = input.read(buffer)
                    if (count < 0) break
                    if (data.size() + count > maxJsonBytes) throw IOException("GIF response too large")
                    data.write(buffer, 0, count)
                }
                cap.requireCurrent()
                JSONObject(String(data.toByteArray(), Charsets.UTF_8))
            }
        }

    private class ProviderHttpFailure(val status: Int): IOException("Media provider request failed")

    private fun hasAdvertisement(obj: JSONObject): Boolean {
        val ad = obj.opt("advertisement")
        return obj.optString("type") in setOf("ad", "advertisement") ||
            (ad != null && ad != JSONObject.NULL && ad != false)
    }

    internal fun parsePage(body:JSONObject,page:Int,query:String="",
                           kind:MobsterExpressionKind=MobsterExpressionKind.GIF):Page {
        if (hasAdvertisement(body)) throw IOException("GIF provider returned an unexpected ad")
        if (!body.optBoolean("result")) throw IOException("GIF provider response unavailable")
        val data = body.optJSONObject("data") ?: throw IOException("Invalid GIF response")
        if (hasAdvertisement(data)) throw IOException("GIF provider returned an unexpected ad")
        val rows = data.optJSONArray("data") ?: throw IOException("Invalid GIF response")
        if (rows.length() > 50) throw IOException("GIF response too large")
        // Preserve the provider's exact Search/Trending sequence. Fail the
        // whole page rather than remove/reorder an unexpected or invalid row.
        val items = List(rows.length()) { i ->
            val raw = rows.optJSONObject(i) ?: throw IOException("Invalid GIF row")
            if (hasAdvertisement(raw)) throw IOException("GIF provider returned an unexpected ad")
            if (raw.optString("type")!=kind.wire && !(kind==MobsterExpressionKind.GIF && raw.optString("type").isEmpty()))
                throw IOException("Unexpected media kind")
            val file = raw.optJSONObject("file")
            fun exactUrl(value:Any?, extensions:Set<String>):String? =
                (value as? String)?.takeIf { validExpressionUrl("klipy",it,extensions) }
            fun format(size:String,format:String):String? {
                val extensions=if(format=="jpg") setOf(".jpg",".jpeg") else setOf(".$format")
                return exactUrl(file?.optJSONObject(size)?.optJSONObject(format)?.opt("url"),extensions)
            }
            // Optional API variants may be null or absent. Choose another
            // validated URL from the SAME row, never rewrite a provider URL.
            fun animation(vararg sizes:String):String?=sizes.firstNotNullOfOrNull { size ->
                format(size,"webp") ?: format(size,"gif") ?:
                    if(kind in setOf(MobsterExpressionKind.STICKER,MobsterExpressionKind.MEME))
                        format(size,"png") ?: format(size,"jpg") else null
            }
            val clip=if(kind==MobsterExpressionKind.CLIP)
                exactUrl(file?.opt("mp4"),setOf(".mp4")) ?: exactUrl(file?.opt("webm"),setOf(".webm"))
                ?: throw IOException("Clip unavailable") else null
            val media=if(kind==MobsterExpressionKind.CLIP)
                exactUrl(file?.opt("webp"),setOf(".webp")) ?: exactUrl(file?.opt("gif"),setOf(".gif"))
                ?: exactUrl(raw.opt("preview_url"),setOf(".gif",".webp"))
                ?: throw IOException("Clip preview unavailable")
                else animation("sm","md","xs","hd") ?: throw IOException("Media unavailable")
            val thumb=if(kind==MobsterExpressionKind.CLIP) media else animation("xs","sm","md","hd") ?: media
            val title=raw.optString("title").replace(Regex("\\s+")," ").trim().take(160).ifBlank { "Reaction" }
            val creator = raw.optString("username").ifBlank { raw.optJSONObject("user")?.optString("username").orEmpty() }
                .replace(Regex("\\s+"), " ").trim().take(160)
            val source = Uri.parse(raw.optString("sourceUrl").ifBlank { raw.optString("url") }).host
                ?.takeUnless { it in setOf("klipy.com", "www.klipy.com") }.orEmpty().take(160)
            JSONObject().put("provider", "klipy").put("id", raw.optString("slug"))
                .put("url", media).put("previewUrl", thumb).put("title", title)
                .put("attribution", listOf(creator, source).filter { it.isNotBlank() }.distinct().joinToString(" · "))
                .put("kind",kind.wire).apply { if(clip!=null) put("clipUrl",clip) }
                .gifOrNull()?.copy(searchQuery = query) ?: throw IOException("Invalid GIF reference")
        }
        val next=data.optBoolean("has_next") && page<30
        return Page(items,if(next) page+1 else null,if(next) setOf(kind) else emptySet())
    }

    suspend fun search(owner:String,query:String,page:Int,requestedKinds:Set<MobsterExpressionKind>?=null):Page? {
        require(query.length<=100 && page in 0..30)
        val cap=capability(owner) ?: return null
        val kinds=MobsterExpressionKind.entries.filter { it in cap.kinds && (requestedKinds==null || it in requestedKinds) }
        if(kinds.isEmpty()) return Page(emptyList(),null)
        val locale=Locale.getDefault()
        val result=searchLanes(kinds) { kind ->
                val url=endpoint(cap,if(query.isBlank()) "trending" else "search",kind=kind)
                    .addQueryParameter("page",(page+1).toString())
                    .addQueryParameter("per_page",if(kinds.size>1) "8" else pageSize.toString())
                    .addQueryParameter("customer_id",customerId(owner))
                    .addQueryParameter("content_filter","high").apply {
                        if(kind in setOf(MobsterExpressionKind.GIF,MobsterExpressionKind.STICKER))
                            addQueryParameter("format_filter","gif,webp,jpg")
                        if(locale.language.length==2 && locale.country.length==2)
                            addQueryParameter("locale",locale.language.lowercase(Locale.ROOT)+"_"+locale.country.uppercase(Locale.ROOT))
                        if(query.isNotBlank()) addQueryParameter("q",query)
                    }.build()
                parsePage(request(cap,url),page,query,kind)
        }
        cap.requireCurrent()
        return result
    }

    // An unavailable category must never cancel successful category requests.
    // Fail malformed pages independently; keep each returned sequence intact.
    internal suspend fun searchLanes(kinds:List<MobsterExpressionKind>,
                                     fetch:suspend (MobsterExpressionKind)->Page):Page {
        val lanes=supervisorScope {
            kinds.map { kind -> async {
                val value=try { fetch(kind) }
                catch (cancelled:CancellationException) { throw cancelled }
                catch (failure:Exception) {
                    // No URL, provider credential, exception body or search query in logs.
                    val reason=if(failure is ProviderHttpFailure) "http-${failure.status}" else failure.javaClass.simpleName
                    android.util.Log.w("MobsterKlipy","Media category ${kind.wire} unavailable ($reason)")
                    null
                }
                kind to value
            } }.awaitAll()
        }
        val failed=lanes.filter { it.second==null }.map { it.first }.toSet()
        val pages=lanes.mapNotNull { it.second }
        val next=pages.flatMap { it.nextKinds }.toSet()
        // Retrying a partial page restarts the query, never skips a failed page.
        return Page(pages.flatMap { it.items },
            if(failed.isEmpty()) pages.mapNotNull { it.nextPage }.minOrNull() else null,
            if(failed.isEmpty()) next else emptySet(),failed)
    }

    suspend fun lookup(owner:String,ids:List<String>,useOwnerRecent:Boolean=false,
                       kind:MobsterExpressionKind=MobsterExpressionKind.GIF):List<MobsterGif> {
        require(ids.size in 1..12 && ids.all { slugPattern.matches(it) })
        val cap=capability(owner) ?: return emptyList()
        if(kind !in cap.kinds) return emptyList()
        val rows = try {
            parsePage(request(cap,endpoint(cap,"items",kind=kind).addQueryParameter("slugs",ids.joinToString(",")).build()),0,kind=kind)
                .items.associateBy { it.id }
        } catch (cancelled: kotlinx.coroutines.CancellationException) {
            throw cancelled
        } catch (failure: IOException) {
            cap.requireCurrent()
            if (!useOwnerRecent) throw failure
            emptyMap()
        }
        cap.requireCurrent()
        if (!useOwnerRecent || ids.all { it in rows }) return ids.mapNotNull { rows[it] }
        // Some older Mobster comments stored only a slug. A single documented
        // provider recents request can restore the author's exact previously
        // shared item without guessing slug aliases or fetching media server-side.
        val recent = try {
            parsePage(request(cap,endpoint(cap,"recent",customerId(owner),kind)
                .addQueryParameter("page","1").addQueryParameter("per_page","16").build()),0,kind=kind)
                .items.associateBy { it.id }
        } catch (cancelled: kotlinx.coroutines.CancellationException) {
            throw cancelled
        } catch (_: IOException) { emptyMap() }
        cap.requireCurrent()
        return ids.mapNotNull { rows[it] ?: recent[it] }
    }

    suspend fun share(owner: String, gif: MobsterGif) {
        if (gif.provider != "klipy") return
        val cap = capability(owner) ?: return
        if(gif.kind !in cap.kinds) return
        request(cap, endpoint(cap, "share", gif.id,gif.kind).build(),
            JSONObject().put("customer_id", customerId(owner)).put("q", gif.searchQuery))
    }

    suspend fun report(owner: String, reference: JSONObject, reason: String) {
        if (reference.optString("provider") != "klipy") return
        val cap = capability(owner) ?: return
        val mapped = when (reason) {
            "sexual_content" -> "nudity"
            "rights" -> "copyright"
            "violence", "harassment", "spam" -> reason
            else -> "other"
        }
        val kind=reference.expressionKindOrNull() ?: return
        if(kind !in cap.kinds) return
        request(cap, endpoint(cap, "report", reference.optString("id"),kind).build(),
            JSONObject().put("customer_id", customerId(owner)).put("reason", mapped))
    }
}
