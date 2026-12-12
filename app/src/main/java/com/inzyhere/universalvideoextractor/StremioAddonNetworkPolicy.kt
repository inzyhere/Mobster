package com.inzyhere.universalvideoextractor

import java.net.Inet4Address
import java.net.Inet6Address
import java.net.InetAddress
import java.net.URI
import java.util.Locale

/**
 * URL, DNS-answer and redirect policy for Mobster-managed Stremio sources.
 *
 * DNS validation alone does not prevent rebinding. A transport must connect to a
 * validated address while retaining TLS SNI/hostname verification, then validate
 * the actual peer. An ordinary URLConnection/Cronet request is not SSRF-safe merely
 * because this policy was checked before starting it.
 */
internal object StremioAddonNetworkPolicy {
    private const val MAX_URL_LENGTH = 2048

    fun isAllowedHttpsUrl(raw: String): Boolean {
        if (raw.isBlank() || raw.length > MAX_URL_LENGTH ||
            raw.any { it.isWhitespace() || it.isISOControl() }
        ) return false
        val uri = runCatching { URI(raw) }.getOrNull() ?: return false
        if (!uri.scheme.equals("https", ignoreCase = true) ||
            uri.rawUserInfo != null || uri.rawFragment != null ||
            uri.port !in listOf(-1, 443)
        ) return false

        val host = uri.host?.lowercase(Locale.ROOT)?.removeSuffix(".") ?: return false
        if (host.length !in 3..253 || !host.contains('.') ||
            host == "localhost" || host.endsWith(".localhost") ||
            host.endsWith(".local") || host.endsWith(".internal") ||
            host.endsWith(".test") || host.endsWith(".invalid")
        ) return false
        if (host.contains(':') || host.matches(Regex("\\d{1,3}(?:\\.\\d{1,3}){3}"))) return false

        return host.split('.').all { label ->
            label.length in 1..63 &&
                label.first().isLetterOrDigit() &&
                label.last().isLetterOrDigit() &&
                label.all { it.isLetterOrDigit() || it == '-' }
        }
    }

    /** Reject the entire DNS set if any answer is non-public. Pin validated IPs at connect time. */
    fun hasOnlyPublicAddresses(addresses: List<InetAddress>): Boolean =
        addresses.isNotEmpty() && addresses.all(::isPublicAddress)

    fun isPublicAddress(address: InetAddress): Boolean = when (address) {
        is Inet4Address -> isPublicIpv4(address.address)
        is Inet6Address -> isPublicIpv6(address.address) &&
            !address.isAnyLocalAddress && !address.isLoopbackAddress &&
            !address.isLinkLocalAddress && !address.isSiteLocalAddress &&
            !address.isMulticastAddress
        else -> false
    }

    /** Resolve relative Location headers and reapply HTTPS/host/port policy on every hop. */
    fun resolveAllowedRedirect(currentUrl: String, location: String): String? {
        if (!isAllowedHttpsUrl(currentUrl) || location.isBlank() ||
            location.length > MAX_URL_LENGTH || location.any { it.isWhitespace() || it.isISOControl() }
        ) return null
        val resolved = runCatching { URI(currentUrl).resolve(URI(location)).toASCIIString() }.getOrNull()
            ?: return null
        return resolved.takeIf(::isAllowedHttpsUrl)
    }

    private fun isPublicIpv4(bytes: ByteArray): Boolean {
        if (bytes.size != 4) return false
        val a = bytes[0].toInt() and 0xff
        val b = bytes[1].toInt() and 0xff
        val c = bytes[2].toInt() and 0xff
        return when {
            a == 0 || a == 10 || a == 127 -> false
            a == 100 && b in 64..127 -> false
            a == 169 && b == 254 -> false
            a == 172 && b in 16..31 -> false
            a == 192 && b == 0 -> false
            a == 192 && b == 2 -> false
            a == 192 && b == 88 && c == 99 -> false
            a == 192 && b == 168 -> false
            a == 198 && b in 18..19 -> false
            a == 198 && b == 51 && c == 100 -> false
            a == 203 && b == 0 && c == 113 -> false
            a >= 224 -> false
            else -> true
        }
    }

    private fun isPublicIpv6(bytes: ByteArray): Boolean {
        if (bytes.size != 16) return false
        val first = bytes[0].toInt() and 0xff
        if (first !in 0x20..0x3f) return false // Global-unicast 2000::/3 only.
        val second = bytes[1].toInt() and 0xff
        val third = bytes[2].toInt() and 0xff
        val fourth = bytes[3].toInt() and 0xff
        if (first == 0x20 && second == 0x01) {
            if (third == 0x0d && fourth == 0xb8) return false // Documentation.
            if (third == 0x00 && (fourth and 0x80) == 0) return false // IETF special-purpose 2001::/23.
        }
        if (first == 0x20 && second == 0x02) return false // 6to4 embeds IPv4.
        if (first == 0x3f && second == 0xff && (third and 0xf0) == 0) return false // Documentation 3fff::/20.
        if ((0 until 10).all { bytes[it].toInt() == 0 }) return false // Mapped/compatible IPv4.
        return true
    }
}
