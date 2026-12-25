package com.inzyhere.universalvideoextractor

/** Called while the account mutex is held. Rotate an explicitly rejected credential once;
 * never replay a mutation, and recheck request lifetime after suspended rotation. */
internal suspend fun <Credential, Result> recoverRejectedAccountRequest(
    method: String,
    failure: AccountError,
    requestGuard: (() -> Boolean)?,
    rotate: suspend () -> Credential,
    replay: suspend (Credential) -> Result
): Result {
    if (failure.status != 401 || failure.code != "unauthorized") throw failure
    val renewed = rotate()
    if (method !in setOf("GET", "HEAD")) throw failure
    if (requestGuard != null && !requestGuard())
        throw AccountError(409, "Stale request", "stale_push_request")
    return replay(renewed)
}
