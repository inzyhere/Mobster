package com.inzyhere.universalvideoextractor

import android.app.Application
import android.content.Intent
import androidx.work.Data
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33], application = Application::class)
class MobsterDownloadFlowTest {
    private fun data(format: String = "best", owner: String = "", group: String = "", position: Int = 0,
                     conversion: String = "", url: String = "https://example.test/silent.mp4") =
        Data.Builder().putString(DownloadWorker.KEY_URL, url)
            .putString(DownloadWorker.KEY_FORMAT, format)
            .putString(DownloadWorker.KEY_NATIVE_OWNER, owner)
            .putString(DownloadWorker.KEY_AUDIO_CONVERSION, conversion)
            .putString(DownloadWorker.KEY_OFFLINE_PLAYLIST_ID, group)
            .putInt(DownloadWorker.KEY_OFFLINE_PLAYLIST_POSITION, position)
            .putString(DownloadWorker.KEY_JOB_DIR, UUID.randomUUID().toString())
            .build()

    @Test fun duplicateTapIgnoresWorkFolderButKeepsFormatOwnerAndPlaylistIdentity() {
        assertTrue(DownloadTaskManager.sameTransfer(data(), data()))
        assertFalse(DownloadTaskManager.sameTransfer(data(), data(format = "720")))
        assertFalse(DownloadTaskManager.sameTransfer(data(), data(owner = "other")))
        assertFalse(DownloadTaskManager.sameTransfer(data(), data(group = "playlist", position = 1)))
        assertFalse(DownloadTaskManager.sameTransfer(data(group = "playlist", position = 1),
            data(group = "playlist", position = 2)))
        assertFalse(DownloadTaskManager.sameTransfer(data(), data(conversion = "wav")))
        assertFalse(DownloadTaskManager.sameTransfer(data(), data(url = "https://example.test/other.mp4")))
    }

    @Test fun notificationTapUsesExplicitSingleTopDownloadsNavigation() {
        val context = RuntimeEnvironment.getApplication()
        val pending = DownloadActionReceiver.downloadScreenIntent(context, UUID.randomUUID())
        val intent = shadowOf(pending).savedIntent
        assertEquals(MainActivity::class.java.name, intent.component?.className)
        assertEquals(3, intent.getIntExtra(MainActivity.EXTRA_OPEN_TAB, -1))
        assertTrue(intent.flags and Intent.FLAG_ACTIVITY_CLEAR_TOP != 0)
        assertTrue(intent.flags and Intent.FLAG_ACTIVITY_SINGLE_TOP != 0)
    }

    @Test fun blockingResolverTimesOutWithoutWaitingForNativeCompletion() = runBlocking {
        val entered = CountDownLatch(1)
        val release = CountDownLatch(1)
        try {
            val result = MobsterDownloadInspection.run(timeoutMillis = 250) {
                entered.countDown()
                release.await(5, TimeUnit.SECONDS)
                "late result"
            }
            assertNull(result)
            assertEquals(0L, entered.count)
        } finally {
            release.countDown()
        }
    }
}
