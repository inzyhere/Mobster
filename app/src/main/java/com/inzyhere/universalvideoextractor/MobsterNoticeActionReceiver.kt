package com.inzyhere.universalvideoextractor

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.work.*
import kotlinx.coroutines.CancellationException
import org.json.JSONObject

/** Explicit immutable OS action; only a currently bound account can act. */
class MobsterNoticeActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACTION) return
        val envelope = NativePushEnvelope.parse(mapOf(
            "schema" to NativePushEnvelope.SCHEMA,
            "notificationId" to intent.getStringExtra("id").orEmpty(),
            "bindingId" to intent.getStringExtra("binding").orEmpty())) ?: return
        val mutation = intent.getStringExtra("mutation")?.takeIf { it in setOf("read","dismiss") } ?: return
        if (MobsterNativePush.actionOwner(envelope) == null) return
        val request = OneTimeWorkRequestBuilder<MobsterNoticeActionWorker>()
            .setInputData(workDataOf("id" to envelope.notificationId, "binding" to envelope.bindingId, "mutation" to mutation))
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork(
            "mobster-notice-action-${envelope.bindingId}-${envelope.notificationId}-$mutation",
            ExistingWorkPolicy.KEEP, request)
    }

    companion object {
        private const val ACTION = "online.mobster.NOTIFICATION_ACTION"
        internal fun pending(context: Context, envelope: NativePushEnvelope, mutation: String): PendingIntent {
            require(mutation in setOf("read","dismiss"))
            val intent = Intent(context, MobsterNoticeActionReceiver::class.java).apply {
                action = ACTION
                data = Uri.parse("mobster-notification://action/${envelope.bindingId}/${envelope.notificationId}/$mutation")
                putExtra("id", envelope.notificationId)
                putExtra("binding", envelope.bindingId)
                putExtra("mutation", mutation)
            }
            return PendingIntent.getBroadcast(context, 0, intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        }
    }
}

class MobsterNoticeActionWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val envelope = NativePushEnvelope.parse(mapOf("schema" to NativePushEnvelope.SCHEMA,
            "notificationId" to inputData.getString("id").orEmpty(),
            "bindingId" to inputData.getString("binding").orEmpty())) ?: return Result.success()
        val mutation = inputData.getString("mutation")?.takeIf { it in setOf("read", "dismiss") } ?: return Result.success()
        val owner = MobsterNativePush.actionOwner(envelope) ?: return Result.success()
        return try {
            // The server revalidates current recipient ownership and notice
            // visibility, even if the original notification has gone stale.
            if (MobsterActivityNotice.get(owner, envelope.notificationId) != null) {
                MobsterSession.authenticated("POST","/me/notifications",
                    JSONObject().put("id",envelope.notificationId).put("action",mutation),
                    expectedId=owner,requestGuard={ MobsterNativePush.actionOwner(envelope)==owner })
            }
            MobsterNativePush.cancelNotice(envelope,owner)
            Result.success()
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (error: AccountError) {
            if (error.status in setOf(400,401,403,404)) Result.success()
            else if (runAttemptCount < 2) Result.retry() else Result.failure()
        } catch (_: Exception) { if (runAttemptCount < 2) Result.retry() else Result.failure() }
    }
}
