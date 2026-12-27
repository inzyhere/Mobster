package com.inzyhere.universalvideoextractor

/** Shared queue transition guard, independent from Android/WorkManager. */
internal object MobsterBackgroundJobPolicy {
    fun active(state: String?) = state in setOf("queued","running","retrying","waiting_account")
    fun mayRun(owner: String, currentOwner: String?, generation: Long, currentGeneration: Long,
               state: String?, attempt: String, currentAttempt: String?): Boolean =
        owner == currentOwner && generation == currentGeneration && state == "running" && attempt == currentAttempt
    fun mayFinish(state: String?, attempt: String?, currentAttempt: String?, nextState: String): Boolean =
        (attempt == null || attempt == currentAttempt) && (active(state) || nextState == "published")
    fun confirmed(kind: String, publication: String, moderation: String): Boolean =
        kind in setOf("media","post","creatorRecovery","assetPublish") &&
            publication == "published" && moderation == "approved"
}
