package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterCommunitySwipeViewerTest {
    private fun row(id: Int) = CommunityLiveEntry.External(
        PlayerQueueItem(url="https://example.org/$id",title="Live $id"),
        "example",null,null)

    @Test fun selectedEntryRemainsInBoundedWindow() {
        val rows=(0..99).map(::row)
        val window=communityViewerWindow(rows,rows[50].key)
        assertEquals(40,window.size)
        assertEquals(rows[40].key,window.first().key)
        assertEquals(rows[50].key,window[10].key)
    }

    @Test fun duplicateRowsAndUnknownSelectionsAreHandled() {
        val rows=listOf(row(1),row(1),row(2))
        assertEquals(2,communityViewerWindow(rows,row(2).key).size)
        assertTrue(communityViewerWindow(rows,row(3).key).isEmpty())
    }
}
