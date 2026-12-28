package com.inzyhere.universalvideoextractor

/** An explicit selection or removal is pending until Save; an untouched draft is not published. */
internal enum class ProfilePhotoEditAction { Keep, Replace, Remove }

internal fun profilePhotoEditAction(selected: Boolean, remove: Boolean, hasAvatar: Boolean): ProfilePhotoEditAction =
    when {
        selected -> ProfilePhotoEditAction.Replace
        remove && hasAvatar -> ProfilePhotoEditAction.Remove
        else -> ProfilePhotoEditAction.Keep
    }
