package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.assertNotEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
class MobsterOfflinePlaylistIndexTest {
    @Test fun completionOrderDoesNotChangeSourceOrder() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val id = UUID.randomUUID().toString()
        val first = Uri.parse("content://media/external/downloads/101")
        val third = Uri.parse("content://media/external/downloads/102")
        MobsterOfflinePlaylistIndex.capture(context, id, "https://example.test/playlist", "source",
            "Course", 3, listOf(
                MobsterOfflinePlaylistIndex.Entry(1, "Repeated"),
                MobsterOfflinePlaylistIndex.Entry(2, "Unavailable source item"),
                MobsterOfflinePlaylistIndex.Entry(3, "Repeated")
            ), setOf(1, 3))
        MobsterOfflinePlaylistIndex.complete(context, id, 3, third)
        MobsterOfflinePlaylistIndex.complete(context, id, 1, first)
        val entries = MobsterOfflinePlaylistIndex.groups(context).single { it.id == id }.entries
        assertEquals(listOf(1, 2, 3), entries.map { it.position })
        assertEquals(first, entries[0].uri)
        assertNull(entries[1].uri)
        assertEquals(third, entries[2].uri)
    }

    @Test fun sameTitleCannotRebindToDifferentSource() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val id = UUID.randomUUID().toString()
        fun entry(url: String) = MobsterOfflinePlaylistIndex.Entry(1, "Same title",
            sourceFingerprint = MobsterOfflinePlaylistIndex.entryFingerprint("source", url))
        val first = entry("https://example.test/one")
        MobsterOfflinePlaylistIndex.capture(context, id, "https://example.test/playlist", "playlist-id",
            "Course", 1, listOf(first), setOf(1))
        val changed = runCatching {
            MobsterOfflinePlaylistIndex.capture(context, id, "https://example.test/playlist", "playlist-id",
                "Course", 1, listOf(entry("https://example.test/two")), setOf(1))
        }
        assertTrue(changed.isFailure)
        assertEquals(first.sourceFingerprint,
            MobsterOfflinePlaylistIndex.groups(context).single { it.id == id }.entries.single().sourceFingerprint)
    }

    @Test fun removingOccurrenceLeavesSharedAssetReference() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val uri = Uri.parse("content://media/external/downloads/22")
        val ids = List(2) { UUID.randomUUID().toString() }
        ids.forEach { id ->
            MobsterOfflinePlaylistIndex.capture(context, id, "https://example.test/playlist", "playlist-id",
                "Course", 1, listOf(MobsterOfflinePlaylistIndex.Entry(1, "Title")), setOf(1))
            MobsterOfflinePlaylistIndex.complete(context, id, 1, uri)
        }
        // No physical content provider is registered; this operation can only succeed by
        // dropping one membership without asking the resolver to delete the shared asset.
        assertTrue(MobsterOfflinePlaylistIndex.remove(context, ids.first(), 1, uri))
        val groups = MobsterOfflinePlaylistIndex.groups(context).associateBy { it.id }
        assertNull(groups.getValue(ids.first()).entries.single().uri)
        assertEquals(uri, groups.getValue(ids.last()).entries.single().uri)
    }

    @Test fun explicitDuplicateOccurrencesShareOneTransferAndKeepIndependentProgress() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val id = UUID.randomUUID().toString()
        val source = MobsterOfflinePlaylistIndex.entryFingerprint("id", "https://example.test/same")
        MobsterOfflinePlaylistIndex.capture(context, id, "https://example.test/list", "list-id",
            "Course", 3, listOf(1, 3).map {
                MobsterOfflinePlaylistIndex.Entry(it, "Repeat", sourceFingerprint = source)
            }, setOf(1, 3))
        assertEquals(MobsterOfflinePlaylistIndex.TransferDecision.QUEUE,
            MobsterOfflinePlaylistIndex.prepareTransfer(context, id, 1, "format-a", true))
        assertEquals(MobsterOfflinePlaylistIndex.TransferDecision.ALIAS_PENDING,
            MobsterOfflinePlaylistIndex.prepareTransfer(context, id, 3, "format-a", true, 1))
        val uri = Uri.parse("content://media/external/downloads/303")
        MobsterOfflinePlaylistIndex.complete(context, id, 1, uri)
        val group = MobsterOfflinePlaylistIndex.groups(context).single { it.id == id }
        assertEquals(listOf(uri, uri), group.entries.map { it.uri })
        val keyOne = MobsterOfflinePlaylistIndex.progressKey(id, 1)
        val keyThree = MobsterOfflinePlaylistIndex.progressKey(id, 3)
        assertNotEquals(keyOne, keyThree)
        LocalPlaybackProgressStore.save(context, keyOne, 10000L, 50000L, completed = true)
        LocalPlaybackProgressStore.save(context, keyThree, 20000L, 50000L)
        MobsterOfflinePlaylistIndex.markPlayed(context, id, 1)
        assertEquals(3, MobsterOfflinePlaylistIndex.resumeEntry(context, group, setOf(1, 3))?.position)
        assertEquals(20000L, LocalPlaybackProgressStore.get(context, keyThree)?.resumePositionMs())
    }

    @Test fun unlinkSingleForeignDocumentNeverDeletesPhysicalFile() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val id = UUID.randomUUID().toString()
        val document = Uri.parse("content://com.android.externalstorage.documents/tree/primary%3ADownload/document/primary%3ADownload%2Fmovie.mp4")
        MobsterOfflinePlaylistIndex.capture(context, id, "https://example.test/list", "list-id",
            "Course", 1, listOf(MobsterOfflinePlaylistIndex.Entry(1, "Film")), setOf(1))
        MobsterOfflinePlaylistIndex.complete(context, id, 1, document)
        // This test has no document provider registered, so physical deletion could not succeed.
        // Even a sole reference must be removed as metadata only.
        assertTrue(MobsterOfflinePlaylistIndex.remove(context, id, 1, document))
        val remaining = MobsterOfflinePlaylistIndex.groups(context).single { it.id == id }.entries.single()
        assertNull(remaining.uri)
        assertEquals(1, remaining.position)
    }

    @Test fun differentFormatsAndAuthenticatedTransfersDoNotAlias() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val id = UUID.randomUUID().toString()
        val source = MobsterOfflinePlaylistIndex.entryFingerprint("id", "https://example.test/same")
        MobsterOfflinePlaylistIndex.capture(context, id, "https://example.test/list", "list-id",
            "Course", 3, listOf(1, 2, 3).map {
                MobsterOfflinePlaylistIndex.Entry(it, "Repeat", sourceFingerprint = source)
            }, setOf(1, 2, 3))
        assertEquals(MobsterOfflinePlaylistIndex.TransferDecision.QUEUE,
            MobsterOfflinePlaylistIndex.prepareTransfer(context, id, 1, "format-a", true))
        assertEquals(MobsterOfflinePlaylistIndex.TransferDecision.QUEUE,
            MobsterOfflinePlaylistIndex.prepareTransfer(context, id, 2, "format-b", true, 1))
        assertEquals(MobsterOfflinePlaylistIndex.TransferDecision.QUEUE,
            MobsterOfflinePlaylistIndex.prepareTransfer(context, id, 3, "format-a", false, 1))
    }

    @Test fun mediaStoreAliasesMatchOnlySameVolumeAndRow() {
        assertEquals(
            MobsterOfflinePlaylistIndex.mediaKey(Uri.parse("content://media/external/downloads/10")),
            MobsterOfflinePlaylistIndex.mediaKey(Uri.parse("content://media/external/file/10"))
        )
        assertNotEquals(
            MobsterOfflinePlaylistIndex.mediaKey(Uri.parse("content://media/external/downloads/10")),
            MobsterOfflinePlaylistIndex.mediaKey(Uri.parse("content://media/other-volume/file/10"))
        )
    }
}
