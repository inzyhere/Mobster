package com.inzyhere.universalvideoextractor

/** Match the borrowed video source, not merely its URL. Main-looper callers
 * supply the currently attached media item and active catalogue identity.
 */
internal fun mayControlWatchSurface(isWatchSurface: Boolean, watchHostActive: Boolean): Boolean =
    isWatchSurface || !watchHostActive

internal fun matchesActiveVideoIdentity(
    requestedKey: String,
    requestedContext: Any?,
    activeKey: String?,
    activeContext: Any?,
    attachedMediaId: String?,
    available: Boolean,
    accountScoped: Boolean,
    issuedGeneration: Long?,
    currentGeneration: Long
): Boolean =
    available && requestedKey.isNotBlank() && requestedKey == activeKey &&
        requestedKey == attachedMediaId && requestedContext == activeContext &&
        (!accountScoped || issuedGeneration == currentGeneration)
