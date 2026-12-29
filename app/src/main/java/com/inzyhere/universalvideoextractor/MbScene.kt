package com.inzyhere.universalvideoextractor

import androidx.annotation.DrawableRes

internal data class MbPose(val time: Float, val x: Float, val y: Float, val degrees: Float)
internal data class MbArtLayer(
    @DrawableRes val light: Int,
    @DrawableRes val dark: Int,
    val pivotX: Float = 160f,
    val pivotY: Float = 112f,
    val duration: Int = 0,
    val keys: List<MbPose> = emptyList()
)
internal enum class MbScene(val layers: List<MbArtLayer>) {
    OFFLINE(listOf(
        MbArtLayer(R.drawable.mb_scene_offline_ground, R.drawable.mb_scene_offline_ground_dark),
        MbArtLayer(R.drawable.mb_scene_offline_feet, R.drawable.mb_scene_offline_feet_dark),
        MbArtLayer(R.drawable.mb_scene_offline_cable, R.drawable.mb_scene_offline_cable_dark),
        MbArtLayer(R.drawable.mb_scene_offline_player, R.drawable.mb_scene_offline_player_dark,
            144f, 163f, 3600, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -2.2f, 2f),
                MbPose(1f, 0f, 0f, 0f)
            )),
        MbArtLayer(R.drawable.mb_scene_offline_hand, R.drawable.mb_scene_offline_hand_dark,
            214f, 134f, 3700, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.12f, 0f, 0f, 5f),
                MbPose(0.26f, 0f, 0f, -2.6f),
                MbPose(0.38f, 0f, 0f, 1f),
                MbPose(0.52f, 0f, 0f, 0f),
                MbPose(1f, 0f, 0f, 0f)
            )),
        MbArtLayer(R.drawable.mb_scene_offline_signal, R.drawable.mb_scene_offline_signal_dark,
            127f, 45f, 3700, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -4f, 0f),
                MbPose(1f, 0f, 0f, 0f)
            )),
        MbArtLayer(R.drawable.mb_scene_offline_spark, R.drawable.mb_scene_offline_spark_dark,
            224f, 100f, 4100, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -3f, 5f),
                MbPose(1f, 0f, 0f, 0f)
            ))
    )),
    EMPTY_SEARCH(listOf(
        MbArtLayer(R.drawable.mb_scene_empty_search_ground, R.drawable.mb_scene_empty_search_ground_dark),
        MbArtLayer(R.drawable.mb_scene_empty_search_feet, R.drawable.mb_scene_empty_search_feet_dark),
        MbArtLayer(R.drawable.mb_scene_empty_search_trail, R.drawable.mb_scene_empty_search_trail_dark,
            140f, 100f, 4400, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -4f, -2f),
                MbPose(1f, 0f, 0f, 0f)
            )),
        MbArtLayer(R.drawable.mb_scene_empty_search_player, R.drawable.mb_scene_empty_search_player_dark),
        MbArtLayer(R.drawable.mb_scene_empty_search_lens, R.drawable.mb_scene_empty_search_lens_dark,
            164f, 111f, 3550, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 4f, -4f, -5f),
                MbPose(1f, 0f, 0f, 0f)
            )),
        MbArtLayer(R.drawable.mb_scene_empty_search_query, R.drawable.mb_scene_empty_search_query_dark,
            178f, 74f, 3600, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.12f, 0f, 0f, 9f),
                MbPose(0.26f, 0f, 0f, -4.68f),
                MbPose(0.38f, 0f, 0f, 1.8f),
                MbPose(0.52f, 0f, 0f, 0f),
                MbPose(1f, 0f, 0f, 0f)
            ))
    )),
    DOWNLOADS(listOf(
        MbArtLayer(R.drawable.mb_scene_downloads_ground, R.drawable.mb_scene_downloads_ground_dark),
        MbArtLayer(R.drawable.mb_scene_downloads_box_back, R.drawable.mb_scene_downloads_box_back_dark),
        MbArtLayer(R.drawable.mb_scene_downloads_player, R.drawable.mb_scene_downloads_player_dark,
            145f, 156f, 3500, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -8f, 4f),
                MbPose(1f, 0f, 0f, 0f)
            )),
        MbArtLayer(R.drawable.mb_scene_downloads_box, R.drawable.mb_scene_downloads_box_dark),
        MbArtLayer(R.drawable.mb_scene_downloads_arrow, R.drawable.mb_scene_downloads_arrow_dark,
            236f, 95f, 2550, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -11f, 0f),
                MbPose(1f, 0f, 0f, 0f)
            )),
        MbArtLayer(R.drawable.mb_scene_downloads_marks, R.drawable.mb_scene_downloads_marks_dark,
            150f, 95f, 3200, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -3f, 2f),
                MbPose(1f, 0f, 0f, 0f)
            ))
    )),
    NOTIFICATIONS(listOf(
        MbArtLayer(R.drawable.mb_scene_notifications_ground, R.drawable.mb_scene_notifications_ground_dark),
        MbArtLayer(R.drawable.mb_scene_notifications_bed, R.drawable.mb_scene_notifications_bed_dark),
        MbArtLayer(R.drawable.mb_scene_notifications_player, R.drawable.mb_scene_notifications_player_dark,
            140f, 169f, 4200, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -3f, 1f),
                MbPose(1f, 0f, 0f, 0f)
            )),
        MbArtLayer(R.drawable.mb_scene_notifications_bell, R.drawable.mb_scene_notifications_bell_dark,
            227f, 135f, 5400, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.12f, 0f, 0f, 5f),
                MbPose(0.26f, 0f, 0f, -2.6f),
                MbPose(0.38f, 0f, 0f, 1f),
                MbPose(0.52f, 0f, 0f, 0f),
                MbPose(1f, 0f, 0f, 0f)
            )),
        MbArtLayer(R.drawable.mb_scene_notifications_rest, R.drawable.mb_scene_notifications_rest_dark,
            180f, 36f, 3750, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 4f, -7f, -2f),
                MbPose(1f, 0f, 0f, 0f)
            ))
    )),
    PRIVATE_PROFILE(listOf(
        MbArtLayer(R.drawable.mb_scene_private_profile_ground, R.drawable.mb_scene_private_profile_ground_dark),
        MbArtLayer(R.drawable.mb_scene_private_profile_feet, R.drawable.mb_scene_private_profile_feet_dark),
        MbArtLayer(R.drawable.mb_scene_private_profile_player, R.drawable.mb_scene_private_profile_player_dark,
            138f, 160f, 4100, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -2f, -1.15f),
                MbPose(1f, 0f, 0f, 0f)
            )),
        MbArtLayer(R.drawable.mb_scene_private_profile_lock, R.drawable.mb_scene_private_profile_lock_dark),
        MbArtLayer(R.drawable.mb_scene_private_profile_marks, R.drawable.mb_scene_private_profile_marks_dark,
            140f, 86f, 4000, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -4f, 3f),
                MbPose(1f, 0f, 0f, 0f)
            ))
    )),
    PLAYBACK_ERROR(listOf(
        MbArtLayer(R.drawable.mb_scene_playback_error_ground, R.drawable.mb_scene_playback_error_ground_dark),
        MbArtLayer(R.drawable.mb_scene_playback_error_feet, R.drawable.mb_scene_playback_error_feet_dark),
        MbArtLayer(R.drawable.mb_scene_playback_error_player, R.drawable.mb_scene_playback_error_player_dark,
            143f, 158f, 4500, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.12f, 0f, 0f, -3.2f),
                MbPose(0.26f, 0f, 0f, 1.6640000000000001f),
                MbPose(0.38f, 0f, 0f, -0.6400000000000001f),
                MbPose(0.52f, 0f, 0f, 0f),
                MbPose(1f, 0f, 0f, 0f)
            )),
        MbArtLayer(R.drawable.mb_scene_playback_error_warning, R.drawable.mb_scene_playback_error_warning_dark),
        MbArtLayer(R.drawable.mb_scene_playback_error_break, R.drawable.mb_scene_playback_error_break_dark,
            120f, 80f, 3200, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.12f, 0f, 0f, 6f),
                MbPose(0.26f, 0f, 0f, -3.12f),
                MbPose(0.38f, 0f, 0f, 1.2000000000000002f),
                MbPose(0.52f, 0f, 0f, 0f),
                MbPose(1f, 0f, 0f, 0f)
            ))
    )),
    SAVED(listOf(
        MbArtLayer(R.drawable.mb_scene_saved_ground, R.drawable.mb_scene_saved_ground_dark),
        MbArtLayer(R.drawable.mb_scene_saved_feet, R.drawable.mb_scene_saved_feet_dark),
        MbArtLayer(R.drawable.mb_scene_saved_player, R.drawable.mb_scene_saved_player_dark),
        MbArtLayer(R.drawable.mb_scene_saved_bookmark, R.drawable.mb_scene_saved_bookmark_dark,
            185f, 136f, 3400, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -3.5f, 4f),
                MbPose(1f, 0f, 0f, 0f)
            )),
        MbArtLayer(R.drawable.mb_scene_saved_marks, R.drawable.mb_scene_saved_marks_dark,
            158f, 67f, 3900, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -5f, 3f),
                MbPose(1f, 0f, 0f, 0f)
            ))
    )),
    CAUGHT_UP(listOf(
        MbArtLayer(R.drawable.mb_scene_caught_up_ground, R.drawable.mb_scene_caught_up_ground_dark),
        MbArtLayer(R.drawable.mb_scene_caught_up_feet, R.drawable.mb_scene_caught_up_feet_dark),
        MbArtLayer(R.drawable.mb_scene_caught_up_player, R.drawable.mb_scene_caught_up_player_dark,
            150f, 153f, 2400, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -5f, 1.5f),
                MbPose(1f, 0f, 0f, 0f)
            )),
        MbArtLayer(R.drawable.mb_scene_caught_up_check, R.drawable.mb_scene_caught_up_check_dark,
            153f, 46f, 2650, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -6f, 5f),
                MbPose(1f, 0f, 0f, 0f)
            )),
        MbArtLayer(R.drawable.mb_scene_caught_up_celebrate, R.drawable.mb_scene_caught_up_celebrate_dark,
            156f, 105f, 2950, listOf(
                MbPose(0f, 0f, 0f, 0f),
                MbPose(0.5f, 0f, -4f, 4f),
                MbPose(1f, 0f, 0f, 0f)
            ))
    ))
}
