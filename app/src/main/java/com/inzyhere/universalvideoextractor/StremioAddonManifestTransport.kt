package com.inzyhere.universalvideoextractor

import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.EOFException
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.URI
import java.net.Socket
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction
import java.nio.charset.StandardCharsets
import java.util.Locale
import javax.net.ssl.SNIHostName
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.SSLSocketFactory

/**
 * Minimal HTTPS/1.1 manifest client with address pinning and manual redirects.
 *
 * Only app-managed source URLs should reach this transport. No cookies, authorization headers,
 * proxy credentials or app browser state are sent. Only identity content encoding is accepted;
 * response size is capped.
 */
internal class StremioAddonManifestTransport(
    private val connectTimeoutMs: Int = 8_000,
    private val readTimeoutMs: Int = 10_000,
    private val maxRedirects: Int = 5,
    private val maxBodyBytes: Int = 512 * 1024
) {
    init {
        require(connectTimeoutMs in 1..30_000)
        require(readTimeoutMs in 1..30_000)
        require(maxRedirects in 0..10)
        require(maxBodyBytes in 1..(512 * 1024))
    }

    /** Call from a background thread; DNS and socket operations are blocking. */
    fun fetchManifest(initialUrl: String): String {
        require(StremioAddonNetworkPolicy.isAllowedHttpsUrl(initialUrl)) { "Manifest URL is not allowed" }
        var currentUrl = initialUrl
        repeat(maxRedirects + 1) { hop ->
            val response = executeSingleHop(currentUrl)
            if (response.status in REDIRECT_CODES) {
                val location = response.headers["location"]
                    ?: throw IllegalStateException("Redirect without Location")
                check(hop < maxRedirects) { "Too many redirects" }
                currentUrl = StremioAddonNetworkPolicy.resolveAllowedRedirect(currentUrl, location)
                    ?: throw IllegalStateException("Redirect destination is not allowed")
            } else {
                check(response.status == 200) { "Manifest server returned HTTP ${response.status}" }
                val contentType = response.headers["content-type"]?.substringBefore(';')
                    ?.trim()?.lowercase(Locale.ROOT)
                check(contentType == "application/json" || contentType?.endsWith("+json") == true) {
                    "Manifest response is not JSON"
                }
                return decodeUtf8(response.body)
            }
        }
        error("Redirect limit exceeded")
    }

    private data class HttpResponse(
        val status: Int,
        val headers: Map<String, String>,
        val body: ByteArray
    )

    fun fetchAndParse(initialUrl: String): StremioAddonManifest {
        val json = fetchManifest(initialUrl)
        return StremioAddonManifest.parse(initialUrl, json)
            ?: throw IllegalStateException("Manifest JSON is invalid or unsupported")
    }

    private fun executeSingleHop(url: String): HttpResponse {
        val uri = URI(url)
        val host = uri.host ?: error("Missing host")
        val addresses = InetAddress.getAllByName(host).toList()
        check(StremioAddonNetworkPolicy.hasOnlyPublicAddresses(addresses)) {
            "Manifest host resolved to a non-public address"
        }

        var lastFailure: Exception? = null
        for (address in addresses) {
            try {
                return executePinnedRequest(uri, host, address)
            } catch (failure: Exception) {
                lastFailure = failure
            }
        }
        throw IllegalStateException("Could not connect to the validated manifest host", lastFailure)
    }

    private fun executePinnedRequest(uri: URI, host: String, address: InetAddress): HttpResponse {
        val plain = Socket()
        try {
            plain.connect(InetSocketAddress(address, 443), connectTimeoutMs)
            plain.soTimeout = readTimeoutMs
            check(plain.inetAddress == address) { "Connected peer differs from validated DNS address" }

            val factory = SSLContext.getDefault().socketFactory
            val tls = factory.createSocket(plain, host, 443, true) as SSLSocket
            tls.soTimeout = readTimeoutMs
            val parameters = tls.sslParameters
            parameters.endpointIdentificationAlgorithm = "HTTPS"
            parameters.serverNames = listOf(SNIHostName(host))
            tls.sslParameters = parameters
            tls.startHandshake()
            check(tls.inetAddress == address) { "TLS peer differs from validated DNS address" }

            tls.use { secure ->
                val path = (uri.rawPath?.takeIf { it.isNotEmpty() } ?: "/") +
                    (uri.rawQuery?.let { "?$it" } ?: "")
                require(path.startsWith("/") && !path.contains('\r') && !path.contains('\n'))
                val output = secure.getOutputStream()
                val request = buildString {
                    append("GET ").append(path).append(" HTTP/1.1\r\n")
                    append("Host: ").append(host).append("\r\n")
                    append("Accept: application/json\r\n")
                    append("Accept-Encoding: identity\r\n")
                    append("Connection: close\r\n")
                    append("User-Agent: Mobster-Stremio/1.0\r\n\r\n")
                }
                output.write(request.toByteArray(StandardCharsets.US_ASCII))
                output.flush()

                val input = BufferedInputStream(secure.getInputStream())
                val statusLine = readAsciiLine(input, 8 * 1024)
                val statusParts = statusLine.split(' ', limit = 3)
                check(statusParts.size >= 2 && statusParts[0].startsWith("HTTP/1.")) {
                    "Invalid HTTP status line"
                }
                val status = statusParts[1].toIntOrNull() ?: error("Invalid HTTP status")
                check(status in 100..599) { "HTTP status is out of range" }
                val headers = readHeaders(input)
                check(!(headers.containsKey("transfer-encoding") && headers.containsKey("content-length"))) {
                    "Ambiguous HTTP response framing"
                }
                check(headers["content-encoding"].isNullOrBlank() ||
                    headers["content-encoding"]!!.equals("identity", true)) {
                    "Compressed manifest responses are not supported"
                }
                val body = when {
                    headers["transfer-encoding"]?.equals("chunked", true) == true ->
                        readChunkedBody(input, maxBodyBytes)
                    headers.containsKey("transfer-encoding") ->
                        error("Unsupported transfer encoding")
                    else -> readFixedOrEofBody(input, headers["content-length"], maxBodyBytes)
                }
                return HttpResponse(status, headers, body)
            }
        } catch (failure: Exception) {
            runCatching { plain.close() }
            throw failure
        }
    }

    private fun readHeaders(input: BufferedInputStream): Map<String, String> {
        val headers = linkedMapOf<String, String>()
        var total = 0
        repeat(100) {
            val line = readAsciiLine(input, 8 * 1024)
            total += line.length
            check(total <= 32 * 1024) { "HTTP headers too large" }
            if (line.isEmpty()) return headers
            val colon = line.indexOf(':')
            check(colon in 1 until line.length) { "Malformed HTTP header" }
            val name = line.substring(0, colon).trim().lowercase(Locale.ROOT)
            check(name.matches(Regex("[a-z0-9-]{1,128}"))) { "Invalid HTTP header name" }
            val value = line.substring(colon + 1).trim()
            check(value.length <= 8 * 1024 && !value.contains('\r') && !value.contains('\n'))
            check(name !in headers) { "Duplicate HTTP header: $name" }
            headers[name] = value
        }
        error("Too many HTTP headers")
    }

    private fun readAsciiLine(input: BufferedInputStream, limit: Int): String {
        val bytes = ByteArrayOutputStream()
        while (bytes.size() <= limit) {
            val value = input.read()
            if (value == -1) throw EOFException("Unexpected end of HTTP headers")
            if (value == 10) {
                val line = bytes.toByteArray()
                val length = if (line.isNotEmpty() && line.last() == 13.toByte()) line.size - 1 else line.size
                return String(line, 0, length, StandardCharsets.US_ASCII)
            }
            bytes.write(value)
        }
        error("HTTP line too long")
    }

    private fun readFixedOrEofBody(
        input: BufferedInputStream,
        contentLength: String?,
        limit: Int
    ): ByteArray {
        val expected = contentLength?.toLongOrNull()
        if (contentLength != null) {
            require(expected != null && expected in 0..limit.toLong()) { "Invalid or oversized Content-Length" }
        }
        val output = ByteArrayOutputStream()
        val buffer = ByteArray(8192)
        if (expected != null) {
            var remaining = expected
            while (remaining > 0) {
                val count = input.read(buffer, 0, minOf(buffer.size.toLong(), remaining).toInt())
                if (count < 0) throw EOFException("Truncated manifest response")
                output.write(buffer, 0, count)
                remaining -= count
            }
            return output.toByteArray()
        }
        while (true) {
            val count = input.read(buffer)
            if (count < 0) break
            check(output.size() + count <= limit) { "Manifest response exceeds size limit" }
            output.write(buffer, 0, count)
        }
        return output.toByteArray()
    }

    private fun readChunkedBody(input: BufferedInputStream, limit: Int): ByteArray {
        val output = ByteArrayOutputStream()
        while (true) {
            val sizeLine = readAsciiLine(input, 1024).substringBefore(';').trim()
            val size = sizeLine.toLongOrNull(16) ?: error("Invalid chunk size")
            check(size >= 0 && size <= (limit - output.size()).toLong()) {
                "Manifest response exceeds size limit"
            }
            if (size == 0L) {
                // Consume bounded trailer headers.
                var trailerBytes = 0
                repeat(32) {
                    val line = readAsciiLine(input, 2048)
                    trailerBytes += line.length
                    check(trailerBytes <= 8 * 1024) { "Chunk trailers too large" }
                    if (line.isEmpty()) return output.toByteArray()
                }
                error("Too many chunk trailers")
            }
            var remaining = size
            val buffer = ByteArray(8192)
            while (remaining > 0) {
                val count = input.read(buffer, 0, minOf(buffer.size.toLong(), remaining).toInt())
                if (count < 0) throw EOFException("Truncated chunk")
                output.write(buffer, 0, count)
                remaining -= count
            }
            check(input.read() == 13 && input.read() == 10) { "Invalid chunk terminator" }
        }
    }

    private fun decodeUtf8(bytes: ByteArray): String =
        StandardCharsets.UTF_8.newDecoder()
            .onMalformedInput(CodingErrorAction.REPORT)
            .onUnmappableCharacter(CodingErrorAction.REPORT)
            .decode(ByteBuffer.wrap(bytes)).toString()

    private companion object {
        val REDIRECT_CODES = setOf(301, 302, 303, 307, 308)
    }
}
