package com.inzyhere.universalvideoextractor

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.Modifier

/** Opens a selected search result inside the immersive vertical Shorts feed. */
class ShortsPlayerActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val extras = intent
        setContent {
            val dark = getSharedPreferences("vidzap_settings", MODE_PRIVATE)
                .getBoolean("dark_mode", false)
            VidzapTheme(dark) {
                ShortsFeedScreen(
                    modifier = Modifier.fillMaxSize(),
                    initialVideoUrl = extras.getStringExtra(EXTRA_VIDEO_URL).orEmpty(),
                    initialVideoTitle = extras.getStringExtra(EXTRA_VIDEO_TITLE).orEmpty(),
                    initialVideoThumbnail = extras.getStringExtra(EXTRA_VIDEO_THUMBNAIL).orEmpty(),
                    initialVideoUploader = extras.getStringExtra(EXTRA_VIDEO_UPLOADER).orEmpty(),
                    initialVideoPlatform = extras.getStringExtra(EXTRA_VIDEO_PLATFORM).orEmpty(),
                    initialVideoDuration = extras.getIntExtra(EXTRA_VIDEO_DURATION, 0),
                    initialVideoViewCount = extras.getLongExtra(EXTRA_VIDEO_VIEWS, 0L),
                    initialVideoLikeCount = extras.getLongExtra(EXTRA_VIDEO_LIKES, 0L),
                    initialVideoSubscriberCount = extras.getLongExtra(EXTRA_VIDEO_SUBSCRIBERS, 0L),
                    initialVideoChannelHandle = extras.getStringExtra(EXTRA_VIDEO_CHANNEL_HANDLE).orEmpty(),
                    initialVideoAvatar = extras.getStringExtra(EXTRA_VIDEO_AVATAR).orEmpty(),
                    initialVideoCreatorUrl = extras.getStringExtra(EXTRA_VIDEO_CREATOR_URL).orEmpty(),
                    initialVideoChannelId = extras.getStringExtra(EXTRA_VIDEO_CHANNEL_ID).orEmpty()
                )
            }
        }
    }

    companion object {
        const val EXTRA_VIDEO_URL = "com.inzyhere.mobster.SHORT_URL"
        const val EXTRA_VIDEO_TITLE = "com.inzyhere.mobster.SHORT_TITLE"
        const val EXTRA_VIDEO_THUMBNAIL = "com.inzyhere.mobster.SHORT_THUMBNAIL"
        const val EXTRA_VIDEO_UPLOADER = "com.inzyhere.mobster.SHORT_UPLOADER"
        const val EXTRA_VIDEO_PLATFORM = "com.inzyhere.mobster.SHORT_PLATFORM"
        const val EXTRA_VIDEO_DURATION = "com.inzyhere.mobster.SHORT_DURATION"
        const val EXTRA_VIDEO_VIEWS = "com.inzyhere.mobster.SHORT_VIEWS"
        const val EXTRA_VIDEO_LIKES = "com.inzyhere.mobster.SHORT_LIKES"
        const val EXTRA_VIDEO_SUBSCRIBERS = "com.inzyhere.mobster.SHORT_SUBSCRIBERS"
        const val EXTRA_VIDEO_CHANNEL_HANDLE = "com.inzyhere.mobster.SHORT_CHANNEL_HANDLE"
        const val EXTRA_VIDEO_AVATAR = "com.inzyhere.mobster.SHORT_AVATAR"
        const val EXTRA_VIDEO_CREATOR_URL = "com.inzyhere.mobster.SHORT_CREATOR_URL"
        const val EXTRA_VIDEO_CHANNEL_ID = "com.inzyhere.mobster.SHORT_CHANNEL_ID"
    }
}
