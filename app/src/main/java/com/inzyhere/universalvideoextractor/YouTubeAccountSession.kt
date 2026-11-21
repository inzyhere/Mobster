package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Process-lifetime YouTube access token handoff for feed actions.
 * Tokens are deliberately never persisted by Mobster.
 */
internal object YouTubeAccountSession {
    private val mutableAccessToken = MutableStateFlow<String?>(null)
    private val mutableProfileRevision = MutableStateFlow(0)
    val accessToken: StateFlow<String?> = mutableAccessToken.asStateFlow()
    val profileRevision: StateFlow<Int> = mutableProfileRevision.asStateFlow()

    fun notifyProfileUpdated() {
        mutableProfileRevision.value += 1
    }

    fun updateAccessToken(token: String?) {
        mutableAccessToken.value = token?.takeIf { it.isNotBlank() }
    }
}
