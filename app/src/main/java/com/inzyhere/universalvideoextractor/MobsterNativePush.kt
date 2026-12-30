package com.inzyhere.universalvideoextractor

import android.Manifest
import android.app.NotificationManager
import android.app.NotificationChannel
import android.app.PendingIntent
import android.content.Intent
import android.net.Uri
import androidx.core.app.NotificationCompat
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import androidx.work.OutOfQuotaPolicy
import android.graphics.Bitmap
import android.graphics.drawable.BitmapDrawable
import coil.imageLoader
import coil.request.ImageRequest
import coil.request.CachePolicy
import coil.request.SuccessResult
import com.google.firebase.messaging.FirebaseMessaging
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.tasks.await
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONObject
import java.util.UUID
import java.util.concurrent.TimeUnit

/** Local authorization gate; the registration token is never persisted here. */
internal object MobsterNativePush {
    private lateinit var context: Context
    private const val WORK = "mobster-native-push-sync"
    private const val RECONCILE = "mobster-native-push-reconcile"
    private const val CHANNEL = "mobster_native_activity"
    private var generation = 0L
    private var foreground = false
    private val prefs get() = context.getSharedPreferences("mobster_native_push", Context.MODE_PRIVATE)

    @Synchronized fun initialize(value: Context) {
        context = value.applicationContext
    }

    @Synchronized fun restore(owner: String) {
        val stored = prefs.getString("owner", null)
        if (stored != null && stored != owner) invalidate()
    }

    @Synchronized fun invalidate() {
        generation++
        if (!::context.isInitialized) return
        val rotate = prefs.getBoolean("rotate", false) || prefs.contains("binding") || prefs.getBoolean("tokenRequested", false)
        // Synchronous disk update prevents a killed process restoring an old binding.
        prefs.edit().remove("owner").remove("binding").remove("seen").putBoolean("rotate", rotate).commit()
        val manager = context.getSystemService(NotificationManager::class.java)
        manager?.activeNotifications?.filter { it.notification.channelId in setOf(CHANNEL,MobsterUploadNotice.CHANNEL) }?.forEach {
            manager.cancel(it.tag, it.id)
        }
    }

    @Synchronized fun snapshot(): Long = generation

    @Synchronized fun current(owner: String, epoch: Long): Boolean =
        generation == epoch && MobsterSession.accountId.value == owner

    @Synchronized fun invalidateCurrent(owner: String, epoch: Long): Long? {
        if (!current(owner,epoch)) return null
        invalidate()
        return generation
    }

    @Synchronized fun rotationRequired(): Boolean = prefs.getBoolean("rotate", false)

    @Synchronized fun tokenRequested(owner: String, epoch: Long): Boolean {
        if (!current(owner,epoch)) return false
        return prefs.edit().putBoolean("tokenRequested",true).commit()
    }

    @Synchronized fun rotated(owner: String, epoch: Long): Boolean {
        if (!current(owner,epoch)) return false
        return prefs.edit().putBoolean("rotate",false).remove("tokenRequested").commit()
    }

    @Synchronized fun store(owner: String, epoch: Long, binding: String): Boolean {
        if (!current(owner,epoch) || runCatching { UUID.fromString(binding).toString() }.getOrNull()!=binding) return false
        val editor=prefs.edit().putString("owner",owner).putString("binding",binding).putBoolean("rotate",false)
        if(prefs.getString("binding",null)!=binding) editor.remove("seen")
        return editor.commit()
    }

    @Synchronized fun binding(owner: String): String? =
        prefs.getString("binding",null).takeIf { prefs.getString("owner",null)==owner }

    @Synchronized fun setForeground(value: Boolean) {
        foreground=value
    }

    @Synchronized fun tapAllowed(intent: Intent): Boolean {
        if(intent.action!=NativePushEnvelope.ACTION) return false
        val envelope=NativePushEnvelope.parse(mapOf(
            "schema" to (intent.getStringExtra("native_notification_schema") ?: NativePushEnvelope.SCHEMA),
            "notificationId" to (intent.getStringExtra("native_notification_id") ?: ""),
            "bindingId" to (intent.getStringExtra("native_binding_id") ?: ""))) ?: return false
        if(envelope.statusUpdate&&intent.getStringExtra("native_status_destination") !in setOf("account_status","rights_claims"))return false
        val owner=MobsterSession.accountId.value ?: return false
        return binding(owner)==envelope.bindingId
    }

    @Synchronized fun receive(envelope: NativePushEnvelope) {
        val owner=MobsterSession.accountId.value ?: return
        if(binding(owner)!=envelope.bindingId || !permitted(context)) return
        if(foreground && !envelope.moderation && !envelope.statusUpdate) {
            MobsterRealtime.pushHint(owner)
            return
        }
        if (alreadySeen(envelope)) return
        val request=OneTimeWorkRequestBuilder<MobsterNoticeDeliveryWorker>()
            .setInputData(workDataOf("id" to envelope.notificationId, "binding" to envelope.bindingId,"schema" to envelope.schema,
                "received" to System.currentTimeMillis()))
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .apply { if(Build.VERSION.SDK_INT>=31) setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST) }
            .build()
        runCatching { WorkManager.getInstance(context).enqueueUniqueWork(
            "mobster-notice-"+envelope.bindingId+"-"+envelope.seenKey,ExistingWorkPolicy.KEEP,request) }
    }

    private fun alreadySeen(envelope: NativePushEnvelope): Boolean =
        envelope.seenKey in prefs.getString("seen","").orEmpty().split(',')

    @Synchronized fun deliveryOwner(envelope: NativePushEnvelope): String? =
        MobsterSession.accountId.value?.takeIf { binding(it)==envelope.bindingId && permitted(context) && !alreadySeen(envelope) }

    @Synchronized fun deliver(envelope: NativePushEnvelope, owner: String, notice: MobsterActivityNotice, avatar: Bitmap?) {
        if(envelope.moderation || envelope.statusUpdate || deliveryOwner(envelope)!=owner || notice.id!=envelope.notificationId || notice.read) return
        if(foreground) {
            MobsterRealtime.pushHint(owner)
            return
        }
        val manager=context.getSystemService(NotificationManager::class.java) ?: return
        manager.createNotificationChannel(NotificationChannel(CHANNEL,"Mobster activity",
            NotificationManager.IMPORTANCE_DEFAULT).apply { description="Activity in your notification inbox" })
        val intent=Intent(context,MainActivity::class.java).apply {
            action=NativePushEnvelope.ACTION
            data=Uri.parse("mobster-notification://inbox/"+envelope.notificationId)
            flags=Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
            putExtra("native_notification_id",envelope.notificationId)
            putExtra("native_binding_id",envelope.bindingId)
            putExtra("native_notification_schema",envelope.schema)
        }
        val pending=PendingIntent.getActivity(context,0,intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val notification=NotificationCompat.Builder(context,CHANNEL)
            .setSmallIcon(R.drawable.ic_mobster_notification)
            .setContentTitle(notice.name)
            .setContentText(listOf(notice.handle,notice.action).filter { it.isNotBlank() }.joinToString(" "))
            .setStyle(NotificationCompat.BigTextStyle().bigText(notice.title))
            .setPublicVersion(NotificationCompat.Builder(context,CHANNEL)
                .setSmallIcon(R.drawable.ic_mobster_notification).setContentTitle("Mobster")
                .setContentText("You have new activity.").build())
            .apply { if(avatar!=null) setLargeIcon(avatar) }
            .setContentIntent(pending)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setOnlyAlertOnce(true).setAutoCancel(true).build()
        // Hold the local authorization lock through posting: logout cannot
        // invalidate/cancel then have this old notification appear afterwards.
        if(postMobsterNotification(context, 1, notification, tag = envelope.notificationId)) {
            val seen=prefs.getString("seen","").orEmpty().split(',').filter { it.isNotBlank() }
            prefs.edit().putString("seen",(seen+envelope.seenKey).takeLast(256).joinToString(",")).commit()
        }
    }

    /** Only called after a current native bearer and binding verified an
     * unread recipient notice. The OS UI is intentionally generic. */
    @Synchronized fun deliverModeration(envelope:NativePushEnvelope,owner:String,destination:String="account_status"){
        if((!envelope.moderation&&!envelope.statusUpdate)||deliveryOwner(envelope)!=owner||
            destination !in setOf("account_status","rights_claims")||(envelope.moderation&&destination!="account_status"))return
        val manager=context.getSystemService(NotificationManager::class.java)?:return
        manager.createNotificationChannel(NotificationChannel(CHANNEL,"Mobster activity",NotificationManager.IMPORTANCE_DEFAULT)
            .apply{description="Activity in your notification inbox"})
        val intent=Intent(context,MainActivity::class.java).apply{
            action=NativePushEnvelope.ACTION
            data=Uri.parse("mobster-notification://"+(if(envelope.statusUpdate)"status" else "moderation")+"/"+envelope.notificationId)
            flags=Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
            putExtra("native_notification_id",envelope.notificationId)
            putExtra("native_binding_id",envelope.bindingId)
            putExtra("native_notification_schema",envelope.schema)
            if(envelope.statusUpdate)putExtra("native_status_destination",destination)
        }
        val pending=PendingIntent.getActivity(context,0,intent,PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val notification=NotificationCompat.Builder(context,CHANNEL)
            .setSmallIcon(R.drawable.ic_mobster_notification).setContentTitle("Mobster")
            .setContentText("You have a status update.")
            .setPublicVersion(NotificationCompat.Builder(context,CHANNEL)
                .setSmallIcon(R.drawable.ic_mobster_notification).setContentTitle("Mobster").setContentText("You have new activity.").build())
            .setContentIntent(pending).setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setOnlyAlertOnce(true).setAutoCancel(true).build()
        if(postMobsterNotification(context,1,notification,tag=envelope.seenKey)){
            val seen=prefs.getString("seen","").orEmpty().split(',').filter{it.isNotBlank()}
            prefs.edit().putString("seen",(seen+envelope.seenKey).takeLast(256).joinToString(",")).commit()
        }
    }

    fun permitted(context: Context): Boolean =
        (Build.VERSION.SDK_INT < 33 || ContextCompat.checkSelfPermission(context,Manifest.permission.POST_NOTIFICATIONS)==PackageManager.PERMISSION_GRANTED) &&
            NotificationManagerCompat.from(context).areNotificationsEnabled()

    /** Start one serialized registration chain, plus a durable low-frequency
     * reconciliation trigger. No extra app confirmation is needed. */
    fun schedule(followUp: Boolean = false) {
        enqueue(followUp, periodic = true)
    }

    fun reconcile(): Boolean = enqueue(followUp = false, periodic = false)

    private fun enqueue(followUp: Boolean, periodic: Boolean): Boolean {
        if (!::context.isInitialized || MobsterSession.accountId.value == null) return true
        val constraints = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()
        return runCatching {
            val manager = WorkManager.getInstance(context)
            val request = OneTimeWorkRequestBuilder<MobsterNativePushWorker>()
                .setConstraints(constraints)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                .build()
            manager.enqueueUniqueWork(WORK,
                if (followUp) ExistingWorkPolicy.APPEND_OR_REPLACE else ExistingWorkPolicy.KEEP, request)
            if (periodic) {
                val reconcile = PeriodicWorkRequestBuilder<MobsterNativePushReconcileWorker>(6, TimeUnit.HOURS)
                    .setConstraints(constraints).setInitialDelay(6, TimeUnit.HOURS).build()
                manager.enqueueUniquePeriodicWork(RECONCILE, ExistingPeriodicWorkPolicy.KEEP, reconcile)
            }
            true
        }.getOrElse {
            // No token, account identifier, exception message or credentials in logs.
            android.util.Log.w("MobsterNativePush", "registration_schedule_failed class=" + it.javaClass.simpleName)
            false
        }
    }

}

/** Periodic work only enqueues the unique chain; it never registers concurrently. */
class MobsterNativePushReconcileWorker(context: Context, params: WorkerParameters): CoroutineWorker(context, params) {
    override suspend fun doWork(): Result = if (MobsterNativePush.reconcile()) Result.success() else Result.retry()
}

class MobsterNativePushWorker(context: Context, params: WorkerParameters): CoroutineWorker(context,params) {
    override suspend fun doWork(): Result {
        val owner=MobsterSession.accountId.value ?: return Result.success()
        val epoch=MobsterNativePush.snapshot()
        fun retryRegistration(): Result = if (runAttemptCount < 5) Result.retry() else Result.failure()
        var stage = "permission"
        try {
            val guard={ MobsterNativePush.current(owner,epoch) }
            if(!MobsterNativePush.current(owner,epoch)) return Result.success()
            if(!MobsterNativePush.permitted(applicationContext)) {
                val old=MobsterNativePush.binding(owner)
                val disabledEpoch=MobsterNativePush.invalidateCurrent(owner,epoch) ?: return Result.success()
                if(old!=null) MobsterSession.authenticated("POST","/me/notifications/devices",
                    JSONObject().put("action","revoke").put("bindingId",old),expectedId=owner,
                    requestGuard={MobsterNativePush.current(owner,disabledEpoch)})
                return Result.success()
            }
            stage = "firebase_client"
            val messaging=FirebaseMessaging.getInstance()
            if(MobsterNativePush.rotationRequired()) {
                stage = "token_rotation"
                if (withTimeoutOrNull(30_000L) { messaging.deleteToken().await(); true } != true) {
                    android.util.Log.w("MobsterNativePush", "registration_timeout stage=" + stage)
                    return retryRegistration()
                }
                if(!MobsterNativePush.rotated(owner,epoch)) return Result.success()
            }
            if(!MobsterNativePush.tokenRequested(owner,epoch)) return Result.success()
            stage = "firebase_token"
            val token = withTimeoutOrNull(30_000L) { messaging.token.await() } ?: run {
                android.util.Log.w("MobsterNativePush", "registration_timeout stage=" + stage)
                return retryRegistration()
            }
            if(!MobsterNativePush.current(owner,epoch)) return Result.success()
            stage = "server_registration"
            val result=MobsterSession.authenticated("POST","/me/notifications/devices",
                JSONObject().put("action","register").put("token",token),expectedId=owner,requestGuard=guard)
            if(!MobsterNativePush.current(owner,epoch)) return Result.success()
            if(result.optBoolean("registered")) {
                if(!MobsterNativePush.store(owner,epoch,result.getString("bindingId"))) return Result.success()
            } else if(result.optString("reason")=="registration_unavailable") {
                // An offline logout or reinstall can leave the old token bound.
                // Generate a new provider token rather than taking over a session.
                MobsterNativePush.invalidateCurrent(owner,epoch) ?: return Result.success()
                return if(runAttemptCount<5) Result.retry() else Result.failure()
            } else {
                MobsterNativePush.invalidateCurrent(owner,epoch)
                return retryRegistration()
            }
            return Result.success()
        } catch(cancelled:CancellationException) {
            throw cancelled
        } catch(failure:AccountError) {
            android.util.Log.w("MobsterNativePush", "registration_failed stage=" + stage + " status=" + failure.status)
            if (!nativePushRetryable(failure.status, failure.code)) return Result.success()
            return retryRegistration()
        } catch(failure:Exception) {
            android.util.Log.w("MobsterNativePush", "registration_failed stage=" + stage + " class=" + failure.javaClass.simpleName)
            return retryRegistration()
        }
    }
}

/** Fetch current recipient-authorized details; opaque FCM IDs alone reveal nothing. */
class MobsterNoticeDeliveryWorker(context: Context, params: WorkerParameters): CoroutineWorker(context,params) {
    override suspend fun doWork(): Result {
        val envelope=NativePushEnvelope.parse(mapOf("schema" to (inputData.getString("schema")?:NativePushEnvelope.SCHEMA),
            "notificationId" to inputData.getString("id").orEmpty(),"bindingId" to inputData.getString("binding").orEmpty()))
            ?: return Result.success()
        val elapsed=System.currentTimeMillis()-inputData.getLong("received",0)
        if(elapsed !in 0L..300_000L) return Result.success()
        val owner=MobsterNativePush.deliveryOwner(envelope) ?: return Result.success()
        return try {
            if(envelope.statusUpdate){
                val path="/me/status-updates/"+envelope.notificationId+"/push?bindingId="+envelope.bindingId
                val result=MobsterSession.authenticated("GET",path,expectedId=owner,
                    requestGuard={MobsterNativePush.deliveryOwner(envelope)==owner})
                if(result.keys().asSequence().toSet()==setOf("destination")){
                    val destination=result.getString("destination")
                    if(destination in setOf("account_status","rights_claims"))MobsterNativePush.deliverModeration(envelope,owner,destination)
                }
                return Result.success()
            }
            if(envelope.moderation){
                val path="/me/moderation/notices/"+envelope.notificationId+"/push?bindingId="+envelope.bindingId
                val result=MobsterSession.authenticated("GET",path,expectedId=owner,
                    requestGuard={MobsterNativePush.deliveryOwner(envelope)==owner})
                if(result.keys().asSequence().toSet()==setOf("unread")&&result.get("unread")==true)
                    MobsterNativePush.deliverModeration(envelope,owner)
                return Result.success()
            }
            val notice=MobsterActivityNotice.get(owner,envelope.notificationId) ?: return Result.success()
            if(notice.read || MobsterNativePush.deliveryOwner(envelope)!=owner) return Result.success()
            val avatar=notice.avatarId?.let { id ->
                try {
                    val grant=MobsterCommunityMedia.grant(owner,id,asset=true)
                    if(grant.optString("mediaType")!="image") null else {
                        val result=applicationContext.imageLoader.execute(ImageRequest.Builder(applicationContext)
                            .data(grant.getString("url")).size(96).allowHardware(false)
                            .diskCachePolicy(CachePolicy.DISABLED).memoryCachePolicy(CachePolicy.DISABLED).build())
                        ((result as? SuccessResult)?.drawable as? BitmapDrawable)?.bitmap
                    }
                } catch(cancelled:CancellationException) { throw cancelled }
                catch(_:Exception) { null }
            }
            // Recheck visibility again after optional avatar I/O.
            val latest=MobsterActivityNotice.get(owner,envelope.notificationId) ?: return Result.success()
            MobsterNativePush.deliver(envelope,owner,latest,avatar.takeIf { latest.avatarId==notice.avatarId })
            Result.success()
        } catch(cancelled:CancellationException) { throw cancelled }
        catch(error:AccountError) {
            if(error.status in setOf(400,401,403,404)) Result.success()
            else if(runAttemptCount<2) Result.retry() else Result.failure()
        } catch(_:Exception) { if(runAttemptCount<2) Result.retry() else Result.failure() }
    }
}
