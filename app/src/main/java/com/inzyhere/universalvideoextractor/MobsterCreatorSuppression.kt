package com.inzyhere.universalvideoextractor

import android.content.Context
import android.widget.Toast
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject

/** Explicit preference sync, not a watch history upload. All I/O uses a captured owner. */
internal object MobsterCreatorSuppression {
    private const val PATH = "/me/recommendations/hidden-creators"
    private const val LOCAL = "hidden_creators"
    private const val CLOUD = "hidden_creators_cloud"
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val mutex = Mutex()

    private fun valid(key: String): Boolean {
        val platform = key.substringBefore(':', "")
        val creator = key.substringAfter(':', "")
        return platform.isNotBlank() && platform.length <= 80 &&
            creator.isNotBlank() && creator.length <= 200 &&
            key.none { it.code < 32 || it.code == 127 }
    }

    private fun decode(body: JSONObject): Set<String> {
        val rows = body.getJSONArray("keys")
        require(rows.length() <= 1000)
        return (0 until rows.length()).map { rows.getString(it).also { key -> require(valid(key)) } }.toSet()
    }

    private fun prefs(context: Context, owner: String) =
        mobsterAccountPreferences(context, "mobster_engagement", "native_" + owner)

    fun cached(context: Context, owner: String): Set<String> {
        val store = prefs(context, owner)
        return store.getStringSet(LOCAL, emptySet()).orEmpty().toSet() +
            store.getStringSet(CLOUD, emptySet()).orEmpty()
    }

    fun hide(context: Context, owner: String, key: String) {
        if (!valid(key) || MobsterSession.accountId.value != owner) return
        val app = context.applicationContext
        val store = prefs(app, owner)
        store.edit().putStringSet(LOCAL, store.getStringSet(LOCAL, emptySet()).orEmpty() + key).apply()
        scope.launch {
            if (!refresh(app, owner) && MobsterSession.accountId.value == owner)
                Toast.makeText(app, "Preference saved on this device. Sync will retry when you open the feed.",
                    Toast.LENGTH_SHORT).show()
        }
    }

    suspend fun refresh(context: Context, owner: String): Boolean = mutex.withLock {
        if (MobsterSession.accountId.value != owner) return@withLock false
        val store = prefs(context, owner)
        try {
            var remote = decode(MobsterSession.authenticated("GET", PATH, expectedId = owner))
            if (MobsterSession.accountId.value != owner) return@withLock false
            store.edit().putStringSet(CLOUD, remote).apply()
            // Only explicitly hidden creators are transferred, including legacy local choices.
            // Union semantics prevent an older device from deleting another device's choices.
            val local = store.getStringSet(LOCAL, emptySet()).orEmpty().filter(::valid).toSet()
            for (batch in (local - remote).sorted().chunked(100)) {
                if (MobsterSession.accountId.value != owner) return@withLock false
                remote = decode(MobsterSession.authenticated("POST", PATH,
                    JSONObject().put("keys", JSONArray(batch)), expectedId = owner))
                if (MobsterSession.accountId.value != owner) return@withLock false
                store.edit().putStringSet(CLOUD, remote).apply()
            }
            true
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { false }
    }
}
