package com.inzyhere.universalvideoextractor

/** Only the Android-owned permission prompt, never an in-app activation gate. */
internal fun shouldPromptForNativePush(api: Int, granted: Boolean, asked: Boolean): Boolean =
    api >= 33 && !granted && !asked

/** A temporary service outage must resume automatically; authorization and
 * malformed/stale requests must never be transferred to another session. */
internal fun nativePushRetryable(status: Int, code: String?): Boolean =
    status !in setOf(400, 401, 403) && code != "stale_push_request"
