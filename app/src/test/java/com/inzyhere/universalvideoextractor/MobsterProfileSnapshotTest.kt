package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class MobsterProfileSnapshotTest {
    @Test fun ownProfileOnlyPreservesVisiblePresentationFields() {
        val source = JSONObject().put("displayName", "Inzy").put("username", "inzy")
            .put("bio", "hello").put("publishedCount", 12).put("followerCount", 3)
            .put("avatarAssetId", "asset-1").put("email", "private@example.invalid")
            .put("token", "secret").put("photoDraft", "private")
        val encoded = MobsterProfileSnapshot.encode(source)!!
        val snapshot = MobsterProfileSnapshot.decode(encoded)!!
        assertEquals("Inzy", snapshot.getString("displayName"))
        assertEquals(12, snapshot.getInt("publishedCount"))
        assertEquals("asset-1", snapshot.getString("avatarAssetId"))
        assertFalse(snapshot.has("email")); assertFalse(snapshot.has("token")); assertFalse(snapshot.has("photoDraft"))
        assertNull(MobsterProfileSnapshot.encode(JSONObject().put("email", "secret")))
        assertFalse(JSONObject(MobsterProfileSnapshot.encode(source.put("avatarAssetId", "https://private.invalid/grant"))!!).has("avatarAssetId"))
    }
    @Test fun onlyExactAccountMetadataValidatorsCanBeStored() {
        val tag="\""+"a".repeat(64)+"\""
        assertEquals(tag,MobsterProfileSnapshot.validator(tag))
        assertNull(MobsterProfileSnapshot.validator("W/"+tag))
        assertNull(MobsterProfileSnapshot.validator("Bearer secret"))
        val profile=JSONObject().put("displayName","Creator").put("username","creator").put("_etag",tag)
        assertEquals(tag,JSONObject(MobsterProfileSnapshot.encode(profile)!!).getString("_etag"))
        profile.put("_etag","private token")
        assertFalse(JSONObject(MobsterProfileSnapshot.encode(profile)!!).has("_etag"))
    }
}
