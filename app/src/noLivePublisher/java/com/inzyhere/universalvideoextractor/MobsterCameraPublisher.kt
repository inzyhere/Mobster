package com.inzyhere.universalvideoextractor

import androidx.compose.runtime.Composable
import androidx.compose.material3.Text
import androidx.compose.ui.Modifier

internal const val MobsterCameraPublisherAvailable = false

@Composable
internal fun MobsterCameraPublisher(owner:String,room:MobsterLiveStudioApi.Room,modifier:Modifier,onBack:()->Unit) {
    Text("Camera broadcasting unavailable.",modifier)
}
