package com.inzyhere.universalvideoextractor

import androidx.compose.material3.Icon as MaterialIcon
import androidx.compose.material3.LocalContentColor
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.painter.Painter
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.painterResource

/** One artwork resolver for all Compose screens. Preserve caller sizing, tint, semantics, and actions. */
internal fun mobsterIconResource(name: String): Int? {
    val symbol = name.substringAfterLast('.')
    val filled = name.startsWith("Filled.") || name.startsWith("AutoMirrored.Filled.")
    val glyph = when (symbol) {
        "PlayArrow" -> MbGlyph.PLAY
        "Download" -> MbGlyph.DOWNLOAD
        "MusicNote" -> MbGlyph.MUSIC
        "MoreVert" -> MbGlyph.MORE
        "Close" -> MbGlyph.CLOSE
        "ArrowBack" -> MbGlyph.BACK
        "Person" -> MbGlyph.ME
        "BookmarkBorder" -> MbGlyph.SAVE
        "Search" -> MbGlyph.SEARCH
        "Refresh" -> MbGlyph.REFRESH
        "History" -> MbGlyph.HISTORY
        "ThumbUp" -> MbGlyph.LIKE
        "DeleteOutline" -> MbGlyph.DELETE
        "ChatBubbleOutline" -> MbGlyph.COMMENT
        "Share" -> MbGlyph.SHARE
        "Settings" -> MbGlyph.SETTINGS
        "Pause" -> MbGlyph.PAUSE
        "Image" -> MbGlyph.IMAGE
        "ThumbDown" -> MbGlyph.DISLIKE
        "SmartDisplay" -> MbGlyph.VIDEO
        "Schedule" -> MbGlyph.SCHEDULE
        "KeyboardArrowDown" -> MbGlyph.CHEVRON_DOWN
        "VolumeUp" -> MbGlyph.VOLUME
        "VolumeOff" -> MbGlyph.MUTE
        "Security" -> MbGlyph.SECURITY
        "Notifications" -> MbGlyph.NOTIFICATIONS
        "Info" -> MbGlyph.INFO
        "FavoriteBorder" -> MbGlyph.LIKE
        "Favorite" -> MbGlyph.LIKE
        "ClosedCaption" -> MbGlyph.CAPTIONS
        "SkipNext" -> MbGlyph.NEXT
        "PlaylistPlay" -> MbGlyph.PLAYLIST
        "Lock" -> MbGlyph.PRIVATE
        "Groups" -> MbGlyph.PEOPLE
        "Flag" -> MbGlyph.FLAG
        "CloudUpload" -> MbGlyph.UPLOAD
        "Clear" -> MbGlyph.CLOSE
        "ChevronRight" -> MbGlyph.CHEVRON_RIGHT
        "Check" -> MbGlyph.CHECK
        "Block" -> MbGlyph.BLOCK
        "Add" -> MbGlyph.ADD
        "Tune" -> MbGlyph.FILTERS
        "SkipPrevious" -> MbGlyph.PREVIOUS
        "QueueMusic" -> MbGlyph.QUEUE
        "PersonSearch" -> MbGlyph.PEOPLE
        "PersonOutline" -> MbGlyph.ME
        "Movie" -> MbGlyph.MOVIES
        "InsertDriveFile" -> MbGlyph.FILE
        "FullscreenExit" -> MbGlyph.EXIT_FULLSCREEN
        "Fullscreen" -> MbGlyph.FULLSCREEN
        "Forum" -> MbGlyph.COMMENT
        "FolderOpen" -> MbGlyph.FOLDER
        "Edit" -> MbGlyph.EDIT
        "Cloud" -> MbGlyph.CLOUD
        "ArrowForward" -> MbGlyph.FORWARD
        "AddCircleOutline" -> MbGlyph.CREATE
        "AccountCircle" -> MbGlyph.ME
        "Wifi" -> MbGlyph.WIFI
        "VisibilityOff" -> MbGlyph.HIDDEN
        "Videocam" -> MbGlyph.VIDEO
        "Sort" -> MbGlyph.SORT
        "Shuffle" -> MbGlyph.SHUFFLE
        "Shield" -> MbGlyph.SECURITY
        "Send" -> MbGlyph.SEND
        "Replay10" -> MbGlyph.REPLAY_10
        "Repeat" -> MbGlyph.REPEAT
        "PersonAdd" -> MbGlyph.FOLLOW
        "Lyrics" -> MbGlyph.LYRICS
        "LiveTv" -> MbGlyph.LIVE
        "Language" -> MbGlyph.GLOBE
        "Home" -> MbGlyph.HOME
        "Gif" -> MbGlyph.GIF
        "Forward10" -> MbGlyph.FORWARD_10
        "Folder" -> MbGlyph.FOLDER
        "ExpandMore" -> MbGlyph.CHEVRON_DOWN
        "Equalizer" -> MbGlyph.EQUALIZER
        "EmojiEmotions" -> MbGlyph.EMOJI
        "Email" -> MbGlyph.MAIL
        "DragHandle" -> MbGlyph.DRAG
        "Description" -> MbGlyph.FILE
        "Collections" -> MbGlyph.CAROUSEL
        "CloudQueue" -> MbGlyph.CLOUD
        "Bookmark" -> MbGlyph.SAVE
        "Bedtime" -> MbGlyph.DARK_MODE
        "Article" -> MbGlyph.TEXT
        "AlternateEmail" -> MbGlyph.MENTION
        else -> null
    }
    if (glyph != null) return if (filled || symbol == "Favorite" || symbol == "Bookmark") glyph.selected else glyph.normal
    return when (symbol) {
        "OpenInNew" -> R.drawable.mb_ic_external_link
        "RepeatOne" -> R.drawable.mb_ic_repeat_one
        "BookmarkRemove" -> R.drawable.mb_ic_bookmark_remove
        "RemoveCircleOutline" -> R.drawable.mb_ic_remove_circle
        "PersonRemove" -> R.drawable.mb_ic_person_remove
        "ContentPaste" -> R.drawable.mb_ic_paste
        "Bolt" -> R.drawable.mb_ic_bolt
        "Subscriptions" -> R.drawable.mb_ic_subscriptions
        "PlayCircle" -> R.drawable.mb_ic_play_circle
        "MoreHoriz" -> R.drawable.mb_ic_more_horizontal
        "PlayCircleOutline" -> R.drawable.mb_ic_play_circle
        else -> null
    }
}

@Composable
internal fun MobsterArtworkIcon(imageVector: ImageVector, contentDescription: String?,
    modifier: Modifier = Modifier, tint: Color = LocalContentColor.current) {
    val resource = mobsterIconResource(imageVector.name)
    if (resource != null) MaterialIcon(painterResource(resource), contentDescription, modifier, tint)
    else MaterialIcon(imageVector, contentDescription, modifier, tint)
}
@Composable
internal fun MobsterArtworkIcon(painter: Painter, contentDescription: String?,
    modifier: Modifier = Modifier, tint: Color = LocalContentColor.current) {
    MaterialIcon(painter, contentDescription, modifier, tint)
}
@Composable
internal fun MobsterArtworkIcon(bitmap: ImageBitmap, contentDescription: String?,
    modifier: Modifier = Modifier, tint: Color = LocalContentColor.current) {
    MaterialIcon(bitmap, contentDescription, modifier, tint)
}
