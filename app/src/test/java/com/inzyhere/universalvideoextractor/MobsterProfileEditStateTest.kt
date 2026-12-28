package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Test

class MobsterProfileEditStateTest {
    @Test fun photoOnlyChangeRequiresSave() {
        assertEquals(ProfilePhotoEditAction.Replace, profilePhotoEditAction(true, false, false))
        assertEquals(ProfilePhotoEditAction.Replace, profilePhotoEditAction(true, false, true))
    }

    @Test fun removalOnlyAppliesToCurrentAvatar() {
        assertEquals(ProfilePhotoEditAction.Remove, profilePhotoEditAction(false, true, true))
        assertEquals(ProfilePhotoEditAction.Keep, profilePhotoEditAction(false, true, false))
    }

    @Test fun untouchedOrUndonePhotoDoesNotPublish() {
        assertEquals(ProfilePhotoEditAction.Keep, profilePhotoEditAction(false, false, false))
        assertEquals(ProfilePhotoEditAction.Keep, profilePhotoEditAction(false, false, true))
        assertEquals(ProfilePhotoEditAction.Replace, profilePhotoEditAction(true, true, true))
    }
}
