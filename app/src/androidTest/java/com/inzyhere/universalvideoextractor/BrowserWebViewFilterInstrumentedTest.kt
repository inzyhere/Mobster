package com.inzyhere.universalvideoextractor

import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

@RunWith(AndroidJUnit4::class)
class BrowserWebViewFilterInstrumentedTest {
    @Test
    fun webViewKeepsPageLoadingBlocksAdSubresourceAndPassesMediaHost() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val callbacks = CountDownLatch(3)
        val adWasBlocked = AtomicBoolean(false)
        val mediaWasAllowed = AtomicBoolean(false)
        val pageFinished = AtomicBoolean(false)
        lateinit var webView: WebView

        instrumentation.runOnMainSync {
            webView = WebView(instrumentation.targetContext).apply {
                settings.javaScriptEnabled = true
                webViewClient = object : WebViewClient() {
                    override fun shouldInterceptRequest(
                        view: WebView?,
                        request: WebResourceRequest?
                    ): WebResourceResponse? {
                        val uri = request?.url ?: return null
                        val blocked = BrowserRequestFilter.shouldBlock(
                            isMainFrame = request.isForMainFrame,
                            scheme = uri.scheme,
                            host = uri.host.orEmpty()
                        )
                        if (uri.host == "doubleclick.net") {
                            adWasBlocked.set(blocked)
                            callbacks.countDown()
                            if (blocked) return BrowserRequestFilter.blockedResponse()
                        }
                        if (uri.host == "r1---sn.googlevideo.com") {
                            mediaWasAllowed.set(
                                !blocked && BrowserRequestFilter.isMediaCandidate(
                                    uri.host.orEmpty(),
                                    uri.encodedPath.orEmpty(),
                                    uri.encodedQuery.orEmpty()
                                )
                            )
                            callbacks.countDown()
                        }
                        return null
                    }

                    override fun onPageFinished(view: WebView?, url: String?) {
                        pageFinished.set(true)
                        callbacks.countDown()
                    }
                }
                loadDataWithBaseURL(
                    "https://mobster-test.invalid/",
                    """
                    <!doctype html>
                    <html><head></head><body>
                      <h1 id="loaded">Mobster test page</h1>
                      <script src="https://doubleclick.net/mobster-filter-probe.js"></script>
                      <script src="https://r1---sn.googlevideo.com/videoplayback"></script>
                    </body></html>
                    """.trimIndent(),
                    "text/html",
                    "UTF-8",
                    null
                )
            }
        }

        try {
            assertTrue("WebView callbacks did not complete", callbacks.await(20, TimeUnit.SECONDS))
            assertTrue("Main test page did not finish loading", pageFinished.get())
            assertTrue("Known ad subresource was not blocked", adWasBlocked.get())
            assertTrue("Media host was incorrectly blocked", mediaWasAllowed.get())
        } finally {
            instrumentation.runOnMainSync {
                webView.stopLoading()
                webView.destroy()
            }
        }
    }
}
