package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Test

class MobsterProviderFeedApiTest {
    private val session = "00000000-0000-4000-8000-000000000001"

    @Test fun longSharedCursorIsAccepted() {
        val cursor = "a".repeat(6600)
        val value = MobsterProviderFeedApi.Continuation(
            MobsterProviderFeedApi.Source.OPEN_MUSIC, null, "jazz", cursor, session)
        assertEquals(cursor, value.cursor)
    }

    @Test(expected = IllegalArgumentException::class)
    fun oversizedSharedCursorIsRejected() {
        MobsterProviderFeedApi.Continuation(
            MobsterProviderFeedApi.Source.HOME_VIDEO, null, "news", "a".repeat(6601), session)
    }

    @Test(expected = IllegalArgumentException::class)
    fun videoCannotUseLegacyMusicRoute() {
        MobsterProviderFeedApi.Continuation(
            MobsterProviderFeedApi.Source.LIVE_VIDEO, null, "news", "abc", null, true)
    }

    @Test(expected = IllegalArgumentException::class)
    fun sharedCursorRequiresSession() {
        MobsterProviderFeedApi.Continuation(
            MobsterProviderFeedApi.Source.OPEN_MUSIC, null, "jazz", "abc", null)
    }
}
