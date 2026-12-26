package com.inzyhere.universalvideoextractor

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import java.io.Closeable
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.time.Instant
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/** Opt-in camera adapter: audited encoder -> private loopback -> authenticated TLS WSS.
 * No external plaintext RTMP, arbitrary endpoint, file cache or server credential. */
internal class MobsterLiveRtmpTunnel(
    origin: String, hlsOrigin: String, room: String,
    private val grant: String, private val expiry: Instant,
    private val onFailure: () -> Unit
) : Closeable {
    private val remote=MobsterLiveWssEndpoint.remote(origin,hlsOrigin,room).also {
        require(grant.matches(Regex("[A-Za-z0-9_-]{43}")) && expiry.isAfter(Instant.now()))
    }
    private val closed=AtomicBoolean(false)
    private val listener=ServerSocket().apply {
        bind(InetSocketAddress(InetAddress.getByName("127.0.0.1"),0),1)
        soTimeout=15_000
    }
    val encoderEndpoint=MobsterLiveWssEndpoint.local(listener.localPort,room,grant)
    @Volatile private var socket:Socket?=null
    @Volatile private var web:WebSocket?=null
    private val openLatch=CountDownLatch(1)
    private val opened=AtomicBoolean(false)

    // No custom trust manager or hostname verifier; platform TLS verification stays on.
    // Explicitly disable redirects: a publisher bearer must never change origins.
    private val client=OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
        .connectTimeout(10,TimeUnit.SECONDS).readTimeout(0,TimeUnit.MILLISECONDS)
        .pingInterval(10,TimeUnit.SECONDS).build()

    init {
        Thread({ relay() },"MobsterLiveTunnel").apply { isDaemon=true;start() }
    }

    private fun valid() = !closed.get() && Instant.now().isBefore(expiry)
    private fun relay() {
        try {
            check(valid())
            val local=listener.accept()
            socket=local
            if(!valid()) { local.close(); return }
            listener.close() // One local connection only.
            check(local.inetAddress.isLoopbackAddress && valid())
            local.tcpNoDelay=true
            local.soTimeout=20_000
            val request=Request.Builder().url(remote).header("Authorization","Bearer $grant").build()
            val ws=client.newWebSocket(request,object:WebSocketListener() {
                override fun onOpen(webSocket:WebSocket,response:Response) {
                    if(!valid()) { webSocket.cancel(); openLatch.countDown(); return }
                    opened.set(true);openLatch.countDown()
                }
                override fun onMessage(webSocket:WebSocket,bytes:ByteString) {
                    if(!valid() || bytes.size !in 1..65536) { fail(); return }
                    try { local.getOutputStream().write(bytes.toByteArray()) }
                    catch(_:Exception) { fail() }
                }
                override fun onMessage(webSocket:WebSocket,text:String) { fail() }
                override fun onClosing(webSocket:WebSocket,code:Int,reason:String) { fail() }
                override fun onFailure(webSocket:WebSocket,t:Throwable,response:Response?) { fail() }
            })
            web=ws
            if(!valid()) { ws.cancel();return }
            check(openLatch.await(15,TimeUnit.SECONDS) && opened.get() && valid())
            val input=local.getInputStream()
            val buffer=ByteArray(64*1024)
            while(valid()) {
                val n=input.read(buffer)
                if(n<0) break
                if(n==0) continue
                // Do not buffer a backlog of camera frames.
                check(ws.queueSize() <= 512*1024 && ws.send(buffer.toByteString(0,n)))
            }
        } catch(_:Exception) {
            // Do not expose grant-bearing URLs or transport errors in logs.
        } finally { fail() }
    }
    private fun release() {
        openLatch.countDown()
        runCatching { listener.close() }
        runCatching { socket?.close() }
        runCatching { web?.cancel() }
        runCatching { client.dispatcher.executorService.shutdown() }
        runCatching { client.connectionPool.evictAll() }
    }
    private fun fail() {
        if(closed.compareAndSet(false,true)) {
            release()
            onFailure()
        }
    }
    override fun close() {
        if(closed.compareAndSet(false,true)) release()
    }
    override fun toString() = "MobsterLiveRtmpTunnel(redacted)"
}
