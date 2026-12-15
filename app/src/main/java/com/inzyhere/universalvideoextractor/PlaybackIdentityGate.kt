package com.inzyhere.universalvideoextractor

/** An inline surface must yield to the foreground watch host, even when it is compact. */
internal fun mayControlWatchSurface(isWatchSurface: Boolean, watchHostActive: Boolean): Boolean =
    isWatchSurface || !watchHostActive

/** Match the borrowed video source, not merely its URL. Main-looper callers
 * supply the currently attached media item and active catalogue identity.
 */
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
