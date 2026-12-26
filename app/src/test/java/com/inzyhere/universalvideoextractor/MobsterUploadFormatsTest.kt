package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterUploadFormatsTest {
    @Test fun aliasesAndGenericDocumentProviders() {
        assertEquals("audio/mpeg", MobsterUploadFormats.resolve("audio/x-mp3", "track.MP3"))
        assertEquals("audio/mpeg", MobsterUploadFormats.resolve("application/octet-stream", "track.MP3"))
        assertEquals("audio/mp4", MobsterUploadFormats.resolve("audio/x-m4a", "track.m4a"))
        assertEquals("video/x-matroska", MobsterUploadFormats.resolve(null, "movie.MKV"))
        assertEquals("audio/ogg", MobsterUploadFormats.resolve("application/ogg", "track.opus"))
        assertEquals("video/x-msvideo", MobsterUploadFormats.resolve("video/avi", "movie.avi"))
        assertNull(MobsterUploadFormats.resolve("application/pdf", "fake.mp4"))
        assertNull(MobsterUploadFormats.resolve("application/octet-stream", "archive.zip"))
    }
    @Test fun categorySelectionUsesMimeFamilies() {
        val filters = listOf("video/*", "audio/*")
        assertTrue(MobsterUploadFormats.accepts("audio/flac", filters))
        assertTrue(MobsterUploadFormats.accepts("video/x-matroska", filters))
        assertFalse(MobsterUploadFormats.accepts("image/png", filters))
        assertTrue(MobsterUploadFormats.accepts("image/png", emptyList()))
    }
}
