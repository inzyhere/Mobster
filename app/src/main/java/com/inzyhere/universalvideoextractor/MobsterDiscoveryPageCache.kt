package com.inzyhere.universalvideoextractor

import android.content.SharedPreferences
import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest

/** Reuses existing account-scoped preferences. Never cache raw provider payloads,
 * live state, authorization material, model data or continuation tokens.
 */
internal object MobsterDiscoveryPageCache {
    private const val MAX_CHARS=64_000
    private const val MAX_ROWS=64
    private const val RETENTION=MobsterFeedCacheAge.PUBLIC_RETENTION_MS
    private val lock=Any()

    fun homeKey(query:String,page:Int):String {
        val hash=MessageDigest.getInstance("SHA-256").digest(
            (query.trim()+"\u0000"+page).toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
        return "feed_cache_v2_"+hash
    }

    fun safeRows(source:JSONArray?):JSONArray {
        val result=JSONArray()
        if(source==null) return result
        val seen=HashSet<String>()
        var chars=2
        for(i in 0 until source.length()) {
            if(result.length()>=MAX_ROWS) break
            val row=source.optJSONObject(i) ?: continue
            val url=row.optString("url")
            if(!MobsterFeedRestore.publicPage(url) || row.optBoolean("is_live") ||
                row.optString("live_status").lowercase(java.util.Locale.ROOT) in
                setOf("is_live","is_upcoming","post_live","was_live") ||
                !seen.add(MobsterFeedIdentity.key(url))) continue
            val safe=JSONObject().put("url",url).put("id",url)
                .put("thumbnail",MobsterFeedRestore.publicArtwork(row.optString("thumbnail")))
            for((field,limit) in listOf("title" to 300,"uploader" to 160,"platform" to 80,
                "channel_id" to 180,"language" to 16)) safe.put(field,row.optString(field).take(limit))
            for(field in listOf("duration","width","height","view_count","like_count","channel_follower_count"))
                safe.put(field,row.optLong(field).coerceIn(0L,2_000_000_000L))
            // Keep each saved payload under the transport cap, including Unicode/JSON escaping.
            val length=safe.toString().length+1
            if(chars+length>MAX_CHARS-256) break
            result.put(safe)
            chars+=length
        }
        return result
    }

    data class CachedPage(val payload: String, val isStale: Boolean)
    fun read(prefs:SharedPreferences,key:String):String? = readPage(prefs,key)?.payload

    fun readPage(prefs:SharedPreferences,key:String):CachedPage? = synchronized(lock) {
        val now=System.currentTimeMillis()
        val at=runCatching { prefs.getLong(key+"_at",0L) }.getOrDefault(0L)
        val raw=runCatching { prefs.getString(key,null) }.getOrNull()
        val age=MobsterFeedCacheAge.state(now,at,"discovery")
        if(raw==null || raw.length>MAX_CHARS || age==MobsterFeedCacheAge.State.EXPIRED) {
            prefs.edit().remove(key).remove(key+"_at").apply()
            return@synchronized null
        }
        runCatching {
            val input=JSONObject(raw)
            val rows=safeRows(input.optJSONArray("videos"))
            if(!input.optBoolean("ok") || rows.length()==0) null
            else CachedPage(JSONObject().put("ok",true).put("has_more",input.optBoolean("has_more",true))
                .put("videos",rows).toString(), age==MobsterFeedCacheAge.State.STALE)
        }.getOrNull()
    }

    fun write(prefs:SharedPreferences,key:String,prefix:String,input:JSONObject?) = synchronized(lock) {
        val now=System.currentTimeMillis()
        val rows=safeRows(input?.optJSONArray("videos"))
        val payload=if(input?.optBoolean("ok")==true && rows.length()>0)
            JSONObject().put("ok",true).put("has_more",input.optBoolean("has_more",true))
                .put("videos",rows).toString().takeIf { it.length<=MAX_CHARS } else null
        val all=prefs.all
        val entries=all.keys.filter { it.startsWith(prefix+"v2_") && !it.endsWith("_at") &&
            (all[it] as? String)?.length?.let { length -> length<=MAX_CHARS }==true }
            .associateWith { all[it+"_at"] as? Long ?: 0L }.toMutableMap()
        if(payload!=null) entries[key]=now // A failed/empty response must not erase a usable page.
        val keep=retainedPageCacheKeys(entries,now,ttl=RETENTION)
        val edit=prefs.edit()
        for(old in all.keys.filter { it.startsWith(prefix) }) {
            val base=old.removeSuffix("_at")
            if(base !in keep) edit.remove(old)
        }
        if(payload!=null && key in keep) edit.putString(key,payload).putLong(key+"_at",now)
        edit.apply()
    }
}
