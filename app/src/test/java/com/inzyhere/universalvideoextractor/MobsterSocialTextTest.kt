package com.inzyhere.universalvideoextractor

import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import org.junit.Assert.*
import org.junit.Test

class MobsterSocialTextTest {
    @Test fun exactEntitiesAndUtf16Offsets() {
        val body="😁 #Python #हिंदी @user_name x@user_mail https://example.com/#not_a_topic."
        val parts=MobsterSocialText.parse(body)
        assertEquals(listOf("python","हिंदी","user_name","https://example.com/#not_a_topic"),parts.map{it.target})
        assertEquals(listOf("#Python","#हिंदी","@user_name","https://example.com/#not_a_topic"),parts.map{body.substring(it.start,it.end)})
        assertEquals("video",MobsterSocialText.tag("#Ｖｉｄｅｏ"))
        assertEquals(1,MobsterSocialText.parse("x@alpha.com https://example.com/@alpha ftp://example.com/#foo @m_temp").size)
    }
    @Test fun safeUrlOnly() {
        for(value in listOf("javascript:alert(1)","file:///tmp/x","http://localhost/","https://example.com@evil.com/",
            "https://127.0.0.1/a","https://name.internal/","https://example.com/\u202efoo","https://example.com\\evil"))
            assertNull(value,MobsterSocialText.publicUrl(value))
        assertEquals("https://www.example.com/path",MobsterSocialText.publicUrl("www.example.com/path"))
        assertEquals("https://example.com/a(b)",MobsterSocialText.parse("(https://example.com/a(b)).").single().target)
    }
    @Test fun cursorAwareSuggestionAndReplacement() {
        val value=TextFieldValue("Hi @ali_xyz there",TextRange(7))
        val token=MobsterSocialText.activeDraft(value.text,value.selection.end)!!
        assertEquals("ali",token.prefix)
        val edited=MobsterSocialText.replace(value,token,"alice",500)
        assertEquals("Hi @alice there",edited.text)
        assertEquals(9,edited.selection.end)
        assertEquals(value,MobsterSocialText.replace(value,token,"alice",5))
        assertNull(MobsterSocialText.activeDraft("http://example.com/#cat",23))
        assertNull(MobsterSocialText.activeDraft("mail@abc",8))
        assertNull(MobsterSocialText.tag("a".repeat(65)))
    }
}
