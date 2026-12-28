package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/** Chaquopy calls are blocking: withContext(IO) alone cannot bound UI waiting.
 * A small bounded pool limits abandoned calls; cancellation discards any late result. */
internal object MobsterDownloadInspection {
    private val pool = ThreadPoolExecutor(2, 2, 30L, TimeUnit.SECONDS,
        ArrayBlockingQueue(2)).apply { allowCoreThreadTimeOut(true) }

    suspend fun <T : Any> run(timeoutMillis: Long = 20_000, block: () -> T): T? =
        withTimeoutOrNull(timeoutMillis) {
            suspendCancellableCoroutine { continuation ->
                try {
                    val future = pool.submit {
                        try {
                            val result = block()
                            if (continuation.isActive) continuation.resume(result)
                        } catch (error: Exception) {
                            if (continuation.isActive) continuation.resumeWithException(error)
                        }
                    }
                    continuation.invokeOnCancellation {
                        // Chaquopy may complete despite interrupt. Never surface a
                        // late value into a dismissed or timed-out sheet.
                        future.cancel(false)
                        pool.purge()
                    }
                } catch (error: java.util.concurrent.RejectedExecutionException) {
                    continuation.resumeWithException(error)
                }
            }
        }
}
