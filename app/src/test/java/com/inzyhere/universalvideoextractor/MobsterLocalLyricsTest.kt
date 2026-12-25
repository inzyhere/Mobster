package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterLocalLyricsTest {
    @Test fun timedUserFilePreservesRepeatedLinesAndActiveTime() {
        val lines = MobsterLocalLyrics.parse("[ar:Fixture]\n[00:12.3][00:24.30]First line\n[00:02.50]Intro")
        assertEquals(listOf(2500L,12300L,24300L), lines.map { it.atMs })
        assertEquals(-1, MobsterLocalLyrics.activeIndex(lines, 0))
        assertEquals(1, MobsterLocalLyrics.activeIndex(lines, 13000))
        assertEquals("First line", lines.last().text)
    }
    @Test fun plainTextAndBoundedInput() {
        assertEquals(listOf("one", "two"), MobsterLocalLyrics.parse("one\ntwo").map { it.text })
        assertEquals(-1, MobsterLocalLyrics.activeIndex(MobsterLocalLyrics.parse("one"), 100))
        assertTrue(MobsterLocalLyrics.parse("a".repeat(128001)).isEmpty())
        assertTrue(MobsterLocalLyrics.parse("binary\u0000").isEmpty())
    }
}
