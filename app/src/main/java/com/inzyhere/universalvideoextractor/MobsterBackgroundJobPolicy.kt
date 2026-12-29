package com.inzyhere.universalvideoextractor

/** Shared queue transition guard, independent from Android/WorkManager. */
internal object MobsterBackgroundJobPolicy {
    fun active(state: String?) = state in setOf("queued","running","retrying","waiting_account")
    fun mayRun(owner: String, currentOwner: String?, generation: Long, currentGeneration: Long,
               state: String?, attempt: String, currentAttempt: String?): Boolean =
        owner == currentOwner && generation == currentGeneration && state == "running" && attempt == currentAttempt
    fun mayFinish(state: String?, attempt: String?, currentAttempt: String?, nextState: String): Boolean =
        (attempt == null || attempt == currentAttempt) && (active(state) || nextState == "published")
    const val STORY_DRAFT_TTL_MS = 6L * 60 * 60 * 1000
    fun storyDraftExpired(created: Long, now: Long) = created > 0 && now >= created && now-created >= STORY_DRAFT_TTL_MS
    fun retryable(kind: String, state: String?) = state == "failed" || (kind != "story" && state == "cancelled")
    fun confirmed(kind: String, publication: String, moderation: String): Boolean =
        publication == "published" && (kind != "post" || moderation == "approved")
}
