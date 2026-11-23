package com.inzyhere.universalvideoextractor

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import com.google.firebase.auth.FirebaseAuth

/** Bounded, on-device engagement store used for feed ranking and download suggestions. */
object FeedEngagement {
    private const val PREFS = "mobster_engagement"
    private const val EVENTS = "events"

    fun record(
        context: Context,
        type: String,
        url: String,
        title: String,
        creator: String = "",
        platform: String = "",
        topic: String = "",
        value: Long = 0L,
        duration: Long = 0L,
        surface: String = "home",
        position: Int = -1,
        thumbnail: String = ""
    ) {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val rows = runCatching { JSONArray(prefs.getString(EVENTS, "[]")) }.getOrElse { JSONArray() }
        // Strictly increasing event timestamps make per-surface watermarks safe
        // even when two taps land in the same millisecond or the wall clock shifts.
        val eventAt = maxOf(
            System.currentTimeMillis(),
            prefs.getLong("last_event_at", 0L) + 1L
        )
        // Suppress only repeated visibility callbacks for the same item within a
        // short window. A later session must create a fresh impression sample.
        if (type == "impression") {
            for (i in rows.length() - 1 downTo 0) {
                val old = rows.optJSONObject(i) ?: continue
                val sameExposure = old.optString("type") == type &&
                    old.optString("url") == url &&
                    old.optString("surface", "home") == surface
                if (sameExposure && eventAt - old.optLong("at") < 30_000L) return
            }
        }
        // The player reports elapsed seconds periodically. Keep the latest
        // checkpoint per item/surface instead of filling the bounded log with ticks.
        if (type == "watch_duration") {
            for (i in rows.length() - 1 downTo 0) {
                val old = rows.optJSONObject(i) ?: continue
                if (old.optString("type") == type && old.optString("url") == url &&
                    old.optString("surface", "home") == surface) rows.remove(i)
            }
        }
        rows.put(JSONObject().put("type", type).put("url", url).put("title", title)
            .put("creator", creator).put("platform", platform).put("topic", topic)
            .put("query", topic).put("value", value).put("duration", duration)
            .put("surface", surface).put("position", position).put("thumbnail", thumbnail).put("at", eventAt))
        val bounded = JSONArray()
        for (i in (rows.length() - 1000).coerceAtLeast(0) until rows.length()) {
            bounded.put(rows.getJSONObject(i))
        }
        prefs.edit().putString(EVENTS, bounded.toString())
            .putLong("last_event_at", eventAt).apply()
        // Re-check smart download suggestions when meaningful local activity changes.
        // The worker is unique/debounced and never starts a download automatically.
        val shouldCheckDownloadSuggestion =
            type in setOf("save", "watch_complete", "replay") ||
                (type == "watch_duration" && value >= 30L && value % 30L == 0L)
        if (shouldCheckDownloadSuggestion) DownloadRecommendationWorker.scheduleCheck(context)
    }

    fun wasWatched(context: Context, url: String): Boolean {
        val rows = runCatching {
            JSONArray(context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(EVENTS, "[]"))
        }.getOrElse { JSONArray() }
        for (i in 0 until rows.length()) {
            val event = rows.optJSONObject(i) ?: continue
            if (event.optString("url") == url &&
                event.optString("type") in setOf("watch_start", "watch_duration", "watch_complete", "replay")) return true
        }
        return false
    }


    fun shouldRefreshFollowedCreators(context: Context): Boolean {
        val uid = FirebaseAuth.getInstance().currentUser?.uid ?: return false
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val key = "followed_creators_checked_" + uid
        return System.currentTimeMillis() - prefs.getLong(key, 0L) >= 15L * 60L * 1000L
    }

    fun markFollowedCreatorsRefreshAttempt(context: Context) {
        val uid = FirebaseAuth.getInstance().currentUser?.uid ?: return
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putLong("followed_creators_checked_" + uid, System.currentTimeMillis()).apply()
    }

    fun saveFollowedCreators(context: Context, names: List<String>) {
        val uid = FirebaseAuth.getInstance().currentUser?.uid ?: return
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        prefs.edit()
            .putString("followed_creators_" + uid, JSONArray(names.distinct().take(400)).toString())
            .putLong("followed_creators_checked_" + uid, System.currentTimeMillis())
            .apply()
    }

    /**
     * Adds the currently loaded candidates without discarding impressions from
     * earlier pages or app sessions. The list is bounded and ordered oldest to
     * newest so the ranker can use it as a durable novelty hint.
     */
    fun addSeenCandidates(profile: JSONObject, urls: Collection<String>, limit: Int = 1000) {
        val ordered = linkedSetOf<String>()
        val previous = profile.optJSONArray("seen_urls") ?: JSONArray()
        for (i in 0 until previous.length()) {
            previous.optString(i).takeIf { it.isNotBlank() }?.let(ordered::add)
        }
        urls.forEach { it.trim().takeIf(String::isNotBlank)?.let(ordered::add) }
        val bounded = ordered.toList().takeLast(limit.coerceAtLeast(1))
        profile.put("seen_urls", JSONArray(bounded))
    }

    fun profile(context: Context): JSONObject {
        val rows = runCatching {
            JSONArray(context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(EVENTS, "[]"))
        }.getOrElse { JSONArray() }
        val watched = JSONArray()
        val searched = JSONArray()
        val liked = JSONArray()
        val disliked = JSONArray()
        val skipped = JSONArray()
        val saved = JSONArray()
        val creators = JSONObject()
        val topics = JSONObject()
        val seen = JSONArray()
        val blocked = linkedSetOf<String>()
        // Keep the latest explicit skip state per video. Undoing "not interested"
        // must remove that negative signal, but a separate swipe-away remains.
        val skippedByUrl = linkedMapOf<String, MutableList<Pair<String, String>>>()
        for (i in 0 until rows.length()) {
            val e = rows.optJSONObject(i) ?: continue
            val title = e.optString("title")
            val creator = e.optString("creator")
            val topic = e.optString("topic")
            val url = e.optString("url")
            val type = e.optString("type")
            when (type) {
                "watch_start", "watch_complete", "replay" -> if (title.isNotBlank()) watched.put(title)
                "watch_duration" -> if (e.optLong("value") >= 8L && title.isNotBlank()) watched.put(title)
                "search" -> if (title.isNotBlank()) searched.put(title)
                "like" -> if (title.isNotBlank()) liked.put(title)
                "dislike" -> if (title.isNotBlank()) disliked.put(title)
                "swipe_away" -> if (title.isNotBlank()) {
                    skippedByUrl.getOrPut(url.ifBlank { "swipe:$i" }) { mutableListOf() }
                        .add("swipe_away" to title)
                }
                "not_interested" -> if (title.isNotBlank()) {
                    skippedByUrl.getOrPut(url.ifBlank { "not_interested:$i" }) { mutableListOf() }
                        .add("not_interested" to title)
                }
                "undo_not_interested" -> {
                    val previous = skippedByUrl[url]
                    val lastNotInterested = previous?.indexOfLast { it.first == "not_interested" } ?: -1
                    if (lastNotInterested >= 0) previous?.removeAt(lastNotInterested)
                    if (previous.isNullOrEmpty()) skippedByUrl.remove(url)
                }
                "save" -> if (title.isNotBlank()) saved.put(title)
            }
            if (type == "impression" && url.isNotBlank()) seen.put(url)
            if (type == "not_interested" && url.isNotBlank()) blocked.add(url)
            if (type == "undo_not_interested" && url.isNotBlank()) blocked.remove(url)
            val weight = when (type) {
                "watch_complete", "replay", "like", "save" -> 2
                "watch_start", "watch_duration" -> 1
                "dislike", "not_interested", "swipe_away" -> -2
                "unlike", "unsave", "undislike", "undo_not_interested" -> 2
                else -> 0
            }
            val adjustedWeight = when (type) {
                "unlike", "unsave" -> -2
                else -> weight
            }
            if (adjustedWeight != 0 && creator.isNotBlank()) {
                creators.put(creator, creators.optInt(creator, 0) + adjustedWeight)
            }
            if (adjustedWeight != 0 && topic.isNotBlank()) {
                topics.put(topic, topics.optInt(topic, 0) + adjustedWeight)
            }
        }
        skippedByUrl.values.flatten().forEach { (_, skippedTitle) -> skipped.put(skippedTitle) }
        val currentLiked = JSONArray()
        val currentDisliked = JSONArray()
        val currentSaved = JSONArray()
        val states = stateStore(context)
        val keys = states.keys()
        while (keys.hasNext()) {
            val state = states.optJSONObject(keys.next()) ?: continue
            val title = state.optString("title")
            if (title.isBlank()) continue
            if (state.optBoolean("liked")) currentLiked.put(title)
            if (state.optBoolean("disliked")) currentDisliked.put(title)
            if (state.optBoolean("saved")) currentSaved.put(title)
        }
        val feedbackEvents = JSONArray()
        val firstFeedback = (rows.length() - 500).coerceAtLeast(0)
        for (i in firstFeedback until rows.length()) {
            val event = rows.optJSONObject(i) ?: continue
            if (event.optString("type") in setOf(
                    "impression", "watch_start", "watch_duration", "watch_complete",
                    "replay", "like", "unlike", "dislike", "undislike", "save", "unsave",
                    "not_interested", "undo_not_interested", "swipe_away",
                    "satisfied", "not_satisfied", "undo_satisfaction", "share_intent"
                )) feedbackEvents.put(JSONObject(event.toString()))
        }
        val personalizationStrength = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getInt("personalization_strength", 65).coerceIn(0, 100) / 100.0
        val followedCreators = FirebaseAuth.getInstance().currentUser?.uid?.let { uid ->
            runCatching {
                JSONArray(context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                    .getString("followed_creators_" + uid, "[]"))
            }.getOrElse { JSONArray() }
        } ?: JSONArray()
        val followedCreatorKeys = context.getSharedPreferences(
            "mobster_creator_follows", Context.MODE_PRIVATE
        ).getStringSet("followed", mutableSetOf<String>()).orEmpty()
        val profile = JSONObject()
            .put("followed_creators", followedCreators)
            .put("followed_creator_keys", JSONArray(followedCreatorKeys.toList()))
            .put("personalization_strength", personalizationStrength)
            .put("watched_titles", watched).put("searched_queries", searched)
            .put("liked_titles", currentLiked).put("disliked_titles", currentDisliked)
            .put("skipped_titles", skipped).put("saved_titles", currentSaved)
            .put("seen_urls", seen).put("blocked_urls", JSONArray(blocked.toList()))
            .put("creator_affinity", creators).put("topic_affinity", topics)
            .put("feedback_events", feedbackEvents)
        prefsModel(context)?.let { profile.put("reference_ranker", it) }
        adaptiveModel(context)?.let { profile.put("adaptive_ranker", it) }
        // YouTube-derived interests influence both Home and Shorts, including
        // candidates from non-YouTube platforms. No OAuth token leaves the UI.
        val youtubeProfile = YouTubeAccountClient.recommendationProfile(context)
        val youtubeKeys = youtubeProfile.keys()
        while (youtubeKeys.hasNext()) {
            val key = youtubeKeys.next()
            profile.put(key, youtubeProfile.get(key))
        }
        return profile
    }

    private const val STATES = "video_states"
    private const val REFERENCE_MODEL = "vidmate_ranker_model"
    private const val ADAPTIVE_MODEL = "mobster_adaptive_ranker"

    private fun adaptiveModel(context: Context): JSONObject? = runCatching {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(ADAPTIVE_MODEL, null)?.let(::JSONObject)
    }.getOrNull()

    fun cloudLearningSyncEnabled(context: Context): Boolean {
        val uid = FirebaseAuth.getInstance().currentUser?.uid ?: return false
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        return prefs.getBoolean("cloud_learning_sync_enabled", false) &&
            prefs.getString("cloud_learning_sync_uid", null) == uid
    }

    fun setCloudLearningSyncEnabled(
        context: Context, enabled: Boolean, uid: String? = null,
        blockLocallyOnDisable: Boolean = true
    ) {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val editor = prefs.edit().putBoolean("cloud_learning_sync_enabled", enabled)
        if (!uid.isNullOrBlank()) {
            editor.putString("cloud_consent_checked_uid", uid)
                .putLong("cloud_consent_check_at", System.currentTimeMillis())
        }
        if (enabled && !uid.isNullOrBlank()) {
            editor.putString("cloud_learning_sync_uid", uid)
                .remove("cloud_learning_sync_blocked_$uid")
                .remove("cloud_revocation_pending_$uid")
            if (prefs.getString("cloud_learning_sync_blocked_uid", null) == uid) {
                editor.remove("cloud_learning_sync_blocked_uid")
            }
            if (prefs.getString("cloud_revocation_pending_uid", null) == uid) {
                editor.remove("cloud_revocation_pending_uid")
            }
        } else {
            editor.remove("cloud_learning_sync_uid")
            if (!uid.isNullOrBlank()) {
                if (blockLocallyOnDisable) editor.putBoolean("cloud_learning_sync_blocked_$uid", true)
                else editor.remove("cloud_learning_sync_blocked_$uid")
                if (prefs.getString("cloud_learning_sync_blocked_uid", null) == uid) {
                    editor.remove("cloud_learning_sync_blocked_uid")
                }
            }
        }
        editor.apply()
    }

    fun setCloudRevocationPending(context: Context, pending: Boolean, uid: String? = null) {
        if (uid.isNullOrBlank()) return
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val editor = prefs.edit().putBoolean("cloud_revocation_pending_$uid", pending)
        if (prefs.getString("cloud_revocation_pending_uid", null) == uid) {
            editor.remove("cloud_revocation_pending_uid")
        }
        editor.apply()
    }

    fun hasPendingCloudRevocation(context: Context): Boolean {
        val uid = FirebaseAuth.getInstance().currentUser?.uid ?: return false
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        return prefs.getBoolean("cloud_revocation_pending_$uid", false) ||
            prefs.getString("cloud_revocation_pending_uid", null) == uid
    }

    fun cloudLearningSyncLocallyBlocked(context: Context): Boolean {
        val uid = FirebaseAuth.getInstance().currentUser?.uid ?: return false
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        return prefs.getBoolean("cloud_learning_sync_blocked_$uid", false) ||
            prefs.getString("cloud_learning_sync_blocked_uid", null) == uid
    }

    fun shouldRefreshCloudSyncConsent(context: Context): Boolean {
        val uid = FirebaseAuth.getInstance().currentUser?.uid ?: return false
        if (cloudLearningSyncLocallyBlocked(context)) return false
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val checkedUid = prefs.getString("cloud_consent_checked_uid", null)
        val lastCheck = prefs.getLong("cloud_consent_check_at", 0L)
        val now = System.currentTimeMillis()
        val attemptUid = prefs.getString("cloud_consent_attempt_uid", null)
        val lastAttempt = prefs.getLong("cloud_consent_attempt_at", 0L)
        if (attemptUid == uid && now - lastAttempt < 15L * 60L * 1000L) return false
        return checkedUid != uid || now - lastCheck >= 15L * 60L * 1000L
    }

    fun markCloudConsentCheckAttempt(context: Context, uid: String) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("cloud_consent_attempt_uid", uid)
            .putLong("cloud_consent_attempt_at", System.currentTimeMillis()).apply()
    }

    fun markCloudConsentChecked(context: Context, uid: String) {
        val now = System.currentTimeMillis()
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("cloud_consent_checked_uid", uid)
            .putLong("cloud_consent_check_at", now)
            .putString("cloud_consent_attempt_uid", uid)
            .putLong("cloud_consent_attempt_at", now).apply()
    }

    fun shouldAttemptCloudModelSync(context: Context): Boolean {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val lastAttempt = prefs.getLong("cloud_model_sync_attempt_at", 0L)
        return System.currentTimeMillis() - lastAttempt >= 15L * 60L * 1000L
    }

    fun markCloudModelSyncAttempt(context: Context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putLong("cloud_model_sync_attempt_at", System.currentTimeMillis()).apply()
    }

    fun markCloudModelSyncSuccess(context: Context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putLong("cloud_model_sync_success_at", System.currentTimeMillis()).apply()
    }

    fun localAdaptiveRankerModel(context: Context): JSONObject? {
        val model = adaptiveModel(context) ?: return null
        return model.takeIf { (it.optJSONObject("weights")?.length() ?: 0) > 0 }
    }

    /** Import only model weights/aggregate metrics; local event watermarks never cross devices. */
    fun importAdaptiveRankerModel(context: Context, remote: JSONObject?): Boolean {
        remote ?: return false
        val imported = runCatching { JSONObject(remote.toString()) }.getOrNull() ?: return false
        val remoteWeights = imported.optJSONObject("weights") ?: return false
        val existing = adaptiveModel(context)
        val existingWeights = existing?.optJSONObject("weights")
        val mergedWeights = JSONObject()
        val aggregateFeatures = setOf(
            "bias", "has_thumbnail", "query_overlap", "history_overlap",
            "negative_history_overlap", "creator_affinity", "topic_affinity",
            "freshness", "popularity", "novelty"
        )
        for (surface in listOf("home", "shorts")) {
            val merged = JSONObject()
            val local = existingWeights?.optJSONObject(surface)
            if (local != null) {
                val keys = local.keys()
                while (keys.hasNext()) {
                    val key = keys.next()
                    // Preserve this device's private lexical preferences.
                    if (key !in aggregateFeatures &&
                        !key.matches(Regex("surface:(home|shorts)")) &&
                        !key.matches(Regex("duration:(unknown|short|medium|long)"))) {
                        merged.put(key, local.optDouble(key))
                    }
                }
            }
            val remote = remoteWeights.optJSONObject(surface)
            if (remote != null) {
                val keys = remote.keys()
                while (keys.hasNext()) {
                    val key = keys.next()
                    merged.put(key, remote.optDouble(key))
                }
            }
            if (merged.length() > 0) mergedWeights.put(surface, merged)
        }
        imported.put("weights", mergedWeights)
        val training = imported.optJSONObject("training") ?: return false
        for (surface in listOf("home", "shorts")) {
            training.optJSONObject(surface)?.let { row ->
                row.put("last_event_at", 0L)
                    .put("updated", false).put("promoted", false)
                    .put("rejected", false).put("rebuilt", false)
            }
        }
        imported.put("training", training)
        return saveAdaptiveRankerModel(context, imported)
    }

    /**
     * Persists only bounded local ranking weights and aggregate training
     * counts. Raw viewing events remain in the existing on-device event store.
     */
    fun saveAdaptiveRankerModel(context: Context, candidate: JSONObject?): Boolean {
        candidate ?: return false
        if (candidate.toString().length > 64 * 1024 ||
            candidate.optInt("version") != 1 ||
            candidate.optString("algorithm") != "mobster_local_pairwise_v1") return false
        val sourceWeights = candidate.optJSONObject("weights") ?: return false
        val safeWeights = JSONObject()
        var totalWeights = 0
        for (surface in listOf("home", "shorts")) {
            val source = sourceWeights.optJSONObject(surface) ?: continue
            val safe = JSONObject()
            val keys = source.keys()
            while (keys.hasNext() && totalWeights < 400) {
                val key = keys.next()
                if (key.length !in 1..120) continue
                val value = source.optDouble(key, Double.NaN)
                if (!value.isFinite()) continue
                safe.put(key, value.coerceIn(-5.0, 5.0))
                totalWeights++
            }
            if (safe.length() > 0) safeWeights.put(surface, safe)
        }
        val training = candidate.optJSONObject("training") ?: JSONObject()
        val safeTraining = JSONObject()
        for (surface in listOf("home", "shorts")) {
            val row = training.optJSONObject(surface) ?: continue
            safeTraining.put(surface, JSONObject()
                .put("examples", row.optInt("examples").coerceIn(0, 100_000))
                .put("positive", row.optInt("positive").coerceIn(0, 100_000))
                .put("negative", row.optInt("negative").coerceIn(0, 100_000))
                .put("pairs", row.optInt("pairs").coerceIn(0, 100_000))
                .put("updated", row.optBoolean("updated"))
                .put("promoted", row.optBoolean("promoted"))
                .put("rejected", row.optBoolean("rejected"))
                .put("rebuilt", row.optBoolean("rebuilt"))
                .put("candidate_accuracy", row.optDouble("candidate_accuracy", Double.NaN)
                    .takeIf { it.isFinite() }?.coerceIn(0.0, 1.0) ?: JSONObject.NULL)
                .put("incumbent_accuracy", row.optDouble("incumbent_accuracy", Double.NaN)
                    .takeIf { it.isFinite() }?.coerceIn(0.0, 1.0) ?: JSONObject.NULL)
                .put("holdout_pairs", row.optInt("holdout_pairs").coerceIn(0, 100_000))
                .put("candidate_loss", row.optDouble("candidate_loss", Double.NaN)
                    .takeIf { it.isFinite() && it >= 0.0 }?.coerceAtMost(100.0) ?: JSONObject.NULL)
                .put("incumbent_loss", row.optDouble("incumbent_loss", Double.NaN)
                    .takeIf { it.isFinite() && it >= 0.0 }?.coerceAtMost(100.0) ?: JSONObject.NULL)
                .put("last_event_at", row.optLong("last_event_at").coerceAtLeast(0L)))
        }
        if (safeTraining.length() == 0) return false
        val safeModel = JSONObject()
            .put("version", 1)
            .put("algorithm", "mobster_local_pairwise_v1")
            .put("trained_at", candidate.optString("trained_at").take(40))
            .put("weights", safeWeights)
            .put("training", safeTraining)
        return context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString(ADAPTIVE_MODEL, safeModel.toString()).commit()
    }

    private fun prefsModel(context: Context): JSONObject? = runCatching {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(REFERENCE_MODEL, null)?.let(::JSONObject)
    }.getOrNull()

    fun referenceRankerSummary(context: Context): String {
        val model = prefsModel(context)
            ?: return "Using Mobster's on-device learner; no VidMate reference model is installed."
        val weights = model.optJSONObject("weights") ?: return "Reference model file is invalid."
        val surfaces = listOf("home", "shorts").filter {
            (weights.optJSONObject(it)?.length() ?: 0) > 0
        }
        val training = model.optJSONObject("training")
        val sessions = training?.optInt("valid_sessions", model.optInt("sessions")) 
            ?: model.optInt("sessions")
        val surfaceLabel = surfaces.joinToString(" and ") {
            if (it == "home") "Home" else "Shorts"
        }
        return if (surfaces.isEmpty()) "Reference model has no supported feed weights."
        else "Reference model installed for $surfaceLabel · $sessions captured sessions."
    }

    /** Installs weights distilled from actual VidMate feed-order observations. */
    fun installReferenceRankerModel(context: Context, rawModel: String): Boolean {
        if (rawModel.length > 512 * 1024) return false
        val model = runCatching { JSONObject(rawModel) }.getOrNull() ?: return false
        if (model.optInt("version") != 1) return false
        val weights = model.optJSONObject("weights") ?: return false
        val hasSurfaceWeights = listOf("home", "shorts").any { surface ->
            val objectWeights = weights.optJSONObject(surface)
            objectWeights != null && objectWeights.length() > 0
        }
        if (!hasSurfaceWeights) return false
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString(REFERENCE_MODEL, model.toString()).apply()
        return true
    }

    private fun stateStore(context: Context): JSONObject = runCatching {
        JSONObject(context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(STATES, "{}") ?: "{}")
    }.getOrElse { JSONObject() }

    private fun writeState(context: Context, url: String, title: String, creator: String,
                           platform: String, liked: Boolean, disliked: Boolean, saved: Boolean,
                           thumbnail: String = "") {
        if (url.isBlank()) return
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val all = stateStore(context)
        val previous = all.optJSONObject(url) ?: JSONObject()
        previous.put("url", url).put("title", title).put("creator", creator)
            .put("platform", platform).put("liked", liked).put("disliked", disliked)
            .put("saved", saved)
            .put("thumbnail", thumbnail.ifBlank { previous.optString("thumbnail") })
            .put("updatedAt", System.currentTimeMillis())
        // Preserve the independent satisfaction signal when reaction/save state changes.
        all.put(url, previous)
        prefs.edit().putString(STATES, all.toString()).apply()
    }

    fun isLiked(context: Context, url: String): Boolean =
        stateStore(context).optJSONObject(url)?.optBoolean("liked", false) == true

    fun isDisliked(context: Context, url: String): Boolean =
        stateStore(context).optJSONObject(url)?.optBoolean("disliked", false) == true

    fun isSaved(context: Context, url: String): Boolean =
        stateStore(context).optJSONObject(url)?.optBoolean("saved", false) == true

    fun satisfaction(context: Context, url: String, surface: String = "home"): String =
        stateStore(context).optJSONObject(url)?.optString("satisfaction_$surface").orEmpty()

    /** Explicit, reversible satisfaction feedback; never inferred from watch time. */
    fun setSatisfaction(
        context: Context, url: String, title: String, creator: String = "",
        platform: String = "", surface: String = "home", duration: Long = 0L,
        position: Int = -1, thumbnail: String = "", positive: Boolean
    ): String {
        if (url.isBlank()) return ""
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val all = stateStore(context)
        val old = all.optJSONObject(url) ?: JSONObject()
        val next = if (positive) "positive" else "negative"
        val stateKey = "satisfaction_$surface"
        val previous = old.optString(stateKey)
        val eventType = if (previous == next) "undo_satisfaction"
            else if (positive) "satisfied" else "not_satisfied"
        old.put("url", url).put("title", title).put("creator", creator)
            .put("platform", platform).put("thumbnail", thumbnail.ifBlank { old.optString("thumbnail") })
            .put(stateKey, if (previous == next) "" else next)
            .put("updatedAt", System.currentTimeMillis())
        all.put(url, old)
        prefs.edit().putString(STATES, all.toString()).apply()
        record(context, eventType, url, title, creator, platform,
            duration = duration, surface = surface, position = position, thumbnail = thumbnail)
        return if (previous == next) "" else next
    }


    fun toggleReaction(context: Context, type: String, url: String, title: String,
                       creator: String = "", platform: String = "", topic: String = "",
                       surface: String = "home", duration: Long = 0L, position: Int = -1,
                       thumbnail: String = ""): Boolean {
        require(type == "like" || type == "dislike")
        val old = stateStore(context).optJSONObject(url) ?: JSONObject()
        val wasSelected = old.optBoolean(if (type == "like") "liked" else "disliked", false)
        val selected = !wasSelected
        val liked = if (type == "like") selected else false
        val disliked = if (type == "dislike") selected else false
        writeState(context, url, title, creator, platform, liked, disliked,
            old.optBoolean("saved", false), thumbnail)
        if (selected) record(context, type, url, title, creator, platform, topic,
            duration = duration, surface = surface, position = position, thumbnail = thumbnail)
        else record(context, "un$type", url, title, creator, platform, topic,
            duration = duration, surface = surface, position = position, thumbnail = thumbnail)
        return selected
    }

    fun toggleSaved(context: Context, url: String, title: String,
                    creator: String = "", platform: String = "", topic: String = "",
                    surface: String = "home", duration: Long = 0L, position: Int = -1,
                    thumbnail: String = ""): Boolean {
        val old = stateStore(context).optJSONObject(url) ?: JSONObject()
        val saved = !old.optBoolean("saved", false)
        writeState(context, url, title, creator, platform,
            old.optBoolean("liked", false), old.optBoolean("disliked", false), saved, thumbnail)
        record(context, if (saved) "save" else "unsave", url, title, creator, platform, topic,
            duration = duration, surface = surface, position = position, thumbnail = thumbnail)
        return saved
    }

    fun savedEntries(context: Context): List<WatchHistoryEntry> = stateEntries(context, "saved")
    fun likedEntries(context: Context): List<WatchHistoryEntry> = stateEntries(context, "liked")

    fun importSavedFromCloud(context: Context, url: String, title: String, creator: String,
                              platform: String, savedAt: Long) {
        if (!url.startsWith("https://") && !url.startsWith("http://")) return
        val old = stateStore(context).optJSONObject(url) ?: JSONObject()
        writeState(
            context, url, title, creator, platform,
            old.optBoolean("liked", false), old.optBoolean("disliked", false), true
        )
    }

    private fun stateEntries(context: Context, field: String): List<WatchHistoryEntry> {
        val all = stateStore(context)
        val eventRows = runCatching {
            JSONArray(context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(EVENTS, "[]"))
        }.getOrElse { JSONArray() }
        val eventThumbnails = mutableMapOf<String, String>()
        for (index in eventRows.length() - 1 downTo 0) {
            val event = eventRows.optJSONObject(index) ?: continue
            val url = event.optString("url")
            val thumbnail = event.optString("thumbnail")
            if (url.isNotBlank() && thumbnail.isNotBlank() && url !in eventThumbnails) {
                eventThumbnails[url] = thumbnail
            }
        }
        val result = mutableListOf<WatchHistoryEntry>()
        val keys = all.keys()
        while (keys.hasNext()) {
            val item = all.optJSONObject(keys.next()) ?: continue
            if (!item.optBoolean(field, false)) continue
            val url = item.optString("url")
            if (url.startsWith("https://") || url.startsWith("http://")) {
                result.add(WatchHistoryEntry(url, item.optString("title", "Video"),
                    thumbnail = item.optString("thumbnail").ifBlank { eventThumbnails[url].orEmpty() },
                    uploader = item.optString("creator"), platform = item.optString("platform", "Video"),
                    watchedAt = item.optLong("updatedAt", 0L)))
            }
        }
        return result.sortedByDescending { it.watchedAt }
    }

    fun removeSaved(context: Context, url: String) {
        val old = stateStore(context).optJSONObject(url) ?: return
        writeState(context, url, old.optString("title"), old.optString("creator"),
            old.optString("platform"), old.optBoolean("liked"), old.optBoolean("disliked"), false)
        record(context, "unsave", url, old.optString("title"), old.optString("creator"), old.optString("platform"))
    }

    fun removeLike(context: Context, url: String) {
        val old = stateStore(context).optJSONObject(url) ?: return
        writeState(context, url, old.optString("title"), old.optString("creator"),
            old.optString("platform"), false, old.optBoolean("disliked"), old.optBoolean("saved"))
        record(context, "unlike", url, old.optString("title"), old.optString("creator"), old.optString("platform"))
    }

}
