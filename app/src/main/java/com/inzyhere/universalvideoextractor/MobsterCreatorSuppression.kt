package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.SharedPreferences
import android.widget.Toast
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject

internal fun effectiveCreatorSuppressions(cloud: Set<String>, adds: Set<String>, removes: Set<String>) =
    (cloud + adds) - removes

/** Only explicit preferences sync; acknowledged operations are never replayed by a stale device. */
internal object MobsterCreatorSuppression {
    private const val PATH = "/me/recommendations/hidden-creators"
    private const val LEGACY = "hidden_creators"
    private const val CLOUD = "hidden_creators_cloud"
    private const val ADD = "hidden_creators_pending_add"
    private const val REMOVE = "hidden_creators_pending_remove"
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val mutex = Mutex()
    private val stateLock = Any()
    private val revision = MutableStateFlow(0L)
    val changes = revision.asStateFlow()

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

    private fun SharedPreferences.keys(name: String) = getStringSet(name, emptySet()).orEmpty().toSet()

    private fun migrate(store: SharedPreferences) {
        if (!store.contains(LEGACY)) return
        val legacy = store.keys(LEGACY).filter(::valid).toSet()
        store.edit().putStringSet(ADD, (store.keys(ADD) + legacy - store.keys(CLOUD)) - store.keys(REMOVE))
            .remove(LEGACY).apply()
    }

    fun cached(context: Context, owner: String): Set<String> = synchronized(stateLock) {
        val store = prefs(context, owner)
        migrate(store)
        effectiveCreatorSuppressions(store.keys(CLOUD), store.keys(ADD), store.keys(REMOVE))
    }

    fun hide(context: Context, owner: String, key: String) = change(context, owner, key, true)
    fun restore(context: Context, owner: String, key: String) = change(context, owner, key, false)

    private fun change(context: Context, owner: String, key: String, hidden: Boolean) {
        if (!valid(key) || MobsterSession.accountId.value != owner) return
        val app = context.applicationContext
        synchronized(stateLock) {
            val store = prefs(app, owner)
            migrate(store)
            val adds = store.keys(ADD)
            val removes = store.keys(REMOVE)
            store.edit().putStringSet(ADD, if (hidden) adds + key else adds - key)
                .putStringSet(REMOVE, if (hidden) removes - key else removes + key).apply()
            revision.update { it + 1 }
        }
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
            val remote = decode(MobsterSession.authenticated("GET", PATH, expectedId = owner))
            if (MobsterSession.accountId.value != owner) return@withLock false
            synchronized(stateLock) {
                migrate(store)
                if (store.keys(CLOUD) != remote) {
                    store.edit().putStringSet(CLOUD, remote).apply()
                    revision.update { it + 1 }
                }
            }
            // Snapshot operations before I/O. Opposite edits made during the request remain pending.
            val pending = synchronized(stateLock) { listOf(ADD to store.keys(ADD), REMOVE to store.keys(REMOVE)) }
            for ((operation, keys) in pending) for (batch in keys.sorted().chunked(100)) {
                if (MobsterSession.accountId.value != owner) return@withLock false
                val active = synchronized(stateLock) { batch.filter { it in store.keys(operation) } }
                if (active.isEmpty()) continue
                val body = JSONObject().put("keys", JSONArray(active))
                if (operation == REMOVE) body.put("action", "remove")
                val updated = decode(MobsterSession.authenticated("POST", PATH, body, expectedId = owner))
                if (MobsterSession.accountId.value != owner) return@withLock false
                synchronized(stateLock) {
                    store.edit().putStringSet(CLOUD, updated)
                        .putStringSet(operation, store.keys(operation) - active.toSet()).apply()
                    revision.update { it + 1 }
                }
            }
            true
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { false }
    }
}
