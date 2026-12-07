package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.InetAddress

class StremioAddonNetworkPolicyTest {
    @Test fun acceptsOnlyHttpsDnsOrigins() {
        assertTrue(StremioAddonNetworkPolicy.isAllowedHttpsUrl("https://addons.example.org/manifest.json"))
        assertTrue(StremioAddonNetworkPolicy.isAllowedHttpsUrl("https://addons.example.org:443/manifest.json"))
        assertFalse(StremioAddonNetworkPolicy.isAllowedHttpsUrl("http://addons.example.org/manifest.json"))
        assertFalse(StremioAddonNetworkPolicy.isAllowedHttpsUrl("https://user:pass@addons.example.org/manifest.json"))
        assertFalse(StremioAddonNetworkPolicy.isAllowedHttpsUrl("https://addons.example.org:8443/manifest.json"))
        assertFalse(StremioAddonNetworkPolicy.isAllowedHttpsUrl("https://localhost/manifest.json"))
        assertFalse(StremioAddonNetworkPolicy.isAllowedHttpsUrl("https://127.0.0.1/manifest.json"))
        assertFalse(StremioAddonNetworkPolicy.isAllowedHttpsUrl("https://addons.example.org/manifest.json#fragment"))
    }

    @Test fun rejectsPrivateAndSpecialIpv4Answers() {
        val public = address(8, 8, 8, 8)
        assertTrue(StremioAddonNetworkPolicy.hasOnlyPublicAddresses(listOf(public)))
        assertFalse(StremioAddonNetworkPolicy.hasOnlyPublicAddresses(listOf(public, address(10, 0, 0, 1))))
        assertFalse(StremioAddonNetworkPolicy.hasOnlyPublicAddresses(listOf(address(100, 64, 0, 1))))
        assertFalse(StremioAddonNetworkPolicy.hasOnlyPublicAddresses(listOf(address(169, 254, 1, 1))))
        assertFalse(StremioAddonNetworkPolicy.hasOnlyPublicAddresses(listOf(address(192, 168, 1, 1))))
        assertFalse(StremioAddonNetworkPolicy.hasOnlyPublicAddresses(emptyList()))
    }

    @Test fun rejectsIpv6SpecialPurposeAndDocumentationAnswers() {
        assertTrue(StremioAddonNetworkPolicy.isPublicAddress(InetAddress.getByName("2606:4700:4700::1111")))
        assertFalse(StremioAddonNetworkPolicy.isPublicAddress(InetAddress.getByName("2001:db8::1")))
        assertFalse(StremioAddonNetworkPolicy.isPublicAddress(InetAddress.getByName("2001:20::1")))
        assertFalse(StremioAddonNetworkPolicy.isPublicAddress(InetAddress.getByName("3fff::1")))
        assertFalse(StremioAddonNetworkPolicy.isPublicAddress(InetAddress.getByName("fd00::1")))
    }

    @Test fun redirectsAreResolvedAndRevalidated() {
        assertEquals("https://cdn.example.org/manifest.json",
            StremioAddonNetworkPolicy.resolveAllowedRedirect(
                "https://addons.example.org/path/start", "https://cdn.example.org/manifest.json"))
        assertEquals("https://addons.example.org/path/next",
            StremioAddonNetworkPolicy.resolveAllowedRedirect(
                "https://addons.example.org/path/start", "next"))
        assertNull(StremioAddonNetworkPolicy.resolveAllowedRedirect(
            "https://addons.example.org/path/start", "http://cdn.example.org/file"))
        assertNull(StremioAddonNetworkPolicy.resolveAllowedRedirect(
            "https://addons.example.org/path/start", "//127.0.0.1/private"))
    }

    private fun address(a: Int, b: Int, c: Int, d: Int): InetAddress =
        InetAddress.getByAddress(byteArrayOf(a.toByte(), b.toByte(), c.toByte(), d.toByte()))
}
