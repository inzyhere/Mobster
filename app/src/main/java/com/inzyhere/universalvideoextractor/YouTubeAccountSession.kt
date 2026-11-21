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
    val accessToken: StateFlow<String?> = mutableAccessToken.asStateFlow()

    fun updateAccessToken(token: String?) {
        mutableAccessToken.value = token?.takeIf { it.isNotBlank() }
    }
}
