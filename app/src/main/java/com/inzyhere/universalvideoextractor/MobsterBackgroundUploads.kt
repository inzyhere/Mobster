package com.inzyhere.universalvideoextractor

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.work.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject
import java.util.UUID
import java.util.concurrent.TimeUnit

/** WorkManager owns execution; the app-private account journal owns durable user intent and UI status. */
internal object MobsterBackgroundUploads {
    data class Item(val owner: String, val id: String, val title: String, val kind: String, val payload: JSONObject)
    data class Status(val item: Item, val state: String, val percent: Int, val message: String)
    private val gate = Any()
    private val change = MutableStateFlow(0L)
    val revision = change.asStateFlow()
    private val appScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var started = false
    internal val transferLock = Mutex()
    private fun canonical(value: String): String = UUID.fromString(value).toString().also { require(it == value) }
    private fun prefs(context: Context, owner: String) = context.applicationContext
        .getSharedPreferences("mobster_background_uploads_" + canonical(owner), Context.MODE_PRIVATE)
    private fun workName(owner: String, id: String) = "mobster-publication:$owner:$id"
    internal fun active(state: String?) = MobsterBackgroundJobPolicy.active(state)
    private fun changed() { change.value = change.value + 1 }
    private fun encode(item: Item) = JSONObject().put("owner",item.owner).put("id",item.id)
        .put("title",item.title).put("kind",item.kind).put("payload",item.payload).toString()
    private fun digest(value: String): String =
        java.security.MessageDigest.getInstance("SHA-256").digest(value.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it.toInt() and 255) }
    private fun decode(owner: String,id: String,value: String): Item {
        val j = JSONObject(value)
        require(j.getString("owner")==owner && j.getString("id")==id)
        val kind = j.getString("kind"); require(kind in setOf("media","post","story","creatorRecovery","assetPublish"))
        return Item(owner,canonical(id),j.getString("title"),kind,j.getJSONObject("payload"))
    }
    internal fun read(context: Context, owner: String, id: String): Item? = synchronized(gate) {
        prefs(context,owner).getString("item:$id",null)?.let { decode(owner,id,it) }
    }
    fun items(context: Context, owner: String): List<Status> = synchronized(gate) {
        if (MobsterSession.accountId.value != owner) return@synchronized emptyList()
        val p = prefs(context,owner)
        p.all.entries.filter { it.key.startsWith("item:") }.mapNotNull { entry ->
            val id = entry.key.removePrefix("item:")
            runCatching { Status(decode(owner,id,entry.value as String),p.getString("state:$id","failed")!!,
                p.getInt("percent:$id",0),p.getString("message:$id","")!!) }.getOrNull()
        }.sortedByDescending { p.getLong("created:${it.item.id}",0L) }
    }
    private fun holdUri(context: Context, raw: String) {
        val uri = Uri.parse(raw); require(uri.scheme == "content")
        val resolver = context.contentResolver
        if (resolver.persistedUriPermissions.none { it.uri == uri && it.isReadPermission })
            resolver.takePersistableUriPermission(uri,Intent.FLAG_GRANT_READ_URI_PERMISSION)
        check(resolver.persistedUriPermissions.any { it.uri == uri && it.isReadPermission }) {
            "Select this file again; persistent access is unavailable."
        }
    }
    suspend fun enqueue(context: Context, owner: String, items: List<Item>): Unit = withContext(Dispatchers.IO + NonCancellable) {
        require(items.isNotEmpty() && MobsterSession.accountId.value == owner)
        canonical(owner)
        require(items.map { it.id }.distinct().size == items.size)
        // Persist read access before committing intent. Never store authorization tokens or signed URLs.
        items.forEach { item ->
            canonical(item.id); require(item.owner == owner && item.kind in setOf("media","post","story","creatorRecovery","assetPublish"))
            require(item.title.isNotBlank() && item.title.length <= 255)
            if (item.kind == "media") holdUri(context,item.payload.getString("uri"))
            if (item.kind in setOf("post","story")) PostAttachment.read(item.payload).forEach { attachment ->
                attachment.file?.let { holdUri(context, it.uri.toString()) }
            }
        }
        synchronized(gate) {
            check(MobsterSession.accountId.value == owner)
            val p=prefs(context,owner); val editor=p.edit()
            items.forEach { item ->
                val encoded=encode(item); val prior=p.getString("item:${item.id}",null)
                if (prior == null) editor.putString("item:${item.id}",encoded).putString("state:${item.id}","queued")
                    .putInt("percent:${item.id}",0).putLong("created:${item.id}",System.currentTimeMillis())
                else require(prior == encoded ||
                    (p.getString("state:${item.id}",null) == "published" &&
                        p.getString("receipt:${item.id}",null) == digest(encoded))) {
                    "Upload ID already belongs to another submission."
                }
            }
            check(editor.commit()) { "Could not save upload queue." }; changed()
        }
        // Reconcile at startup if process death occurs between journal commit and scheduling.
        items.forEach { item ->
            if (isActive(context,item)) try { schedule(context,item) }
            catch (_: Exception) { finish(context,item,"failed","Could not start background upload. Retry.") }
        }
    }
    private fun isActive(context: Context,item: Item) = active(prefs(context,item.owner).getString("state:${item.id}",null))
    private fun schedule(context: Context,item: Item) {
        val request=OneTimeWorkRequestBuilder<MobsterBackgroundUploadWorker>()
            .setInputData(workDataOf("owner" to item.owner,"id" to item.id))
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL,30,TimeUnit.SECONDS).build()
        WorkManager.getInstance(context.applicationContext).enqueueUniqueWork(
            workName(item.owner,item.id),ExistingWorkPolicy.KEEP,request).result.get()
    }
    @Synchronized fun start(context: Context) {
        if(started) return; started=true
        val application=context.applicationContext
        appScope.launch {
            while(isActive) {
                transferLock.withLock {
                    MobsterStoryPublication.discardExpired(application)
                    MobsterSession.accountId.value?.let { expireStoryDrafts(application,it) }
                }
                delay(60L*60*1000)
            }
        }
        appScope.launch { MobsterSession.accountId.collect { owner ->
            MobsterUploadNotice.cancel(application)
            if(owner!=null) {
                transferLock.withLock { expireStoryDrafts(application,owner) }
                // Migrate explicitly consented, old screen-local auto-publications to durable jobs.
                val legacy=application.getSharedPreferences("mobster_auto_publish_"+owner,Context.MODE_PRIVATE)
                val old=legacy.getStringSet("asset_ids",emptySet()).orEmpty().toSet()
                val pending=old.mapNotNull { asset ->
                    runCatching { existingAssetItem(owner,canonical(asset)) }.getOrNull()
                }
                if(pending.isNotEmpty()) runCatching {
                    enqueue(application,owner,pending)
                    legacy.edit().remove("asset_ids").commit()
                }
                items(application,owner).filter { active(it.state) }.forEach {
                    runCatching { schedule(application,it.item) }
                }
            }
        } }
    }
    private fun expireStoryDrafts(context:Context,owner:String) {
        val p=prefs(context,owner)
        items(context,owner).filter { it.item.kind=="story" && (active(it.state) || it.state=="failed") &&
            MobsterBackgroundJobPolicy.storyDraftExpired(p.getLong("created:${it.item.id}",0),System.currentTimeMillis())
        }.forEach { expireStoryDraft(context,it.item) }
    }
    private fun expireStoryDraft(context:Context,item:Item) = synchronized(gate) {
        val p=prefs(context,item.owner)
        if(p.getString("state:${item.id}",null)=="published") return@synchronized
        MobsterStoryPublication.discard(context,item)
        check(p.edit().putString("state:${item.id}","cancelled")
            .putString("message:${item.id}","Story draft expired. Create a new Story.")
            .putString("item:${item.id}",encode(item.copy(payload=JSONObject())))
            .remove("attempt:${item.id}").commit());changed()
    }
    internal fun begin(context:Context,item:Item,attempt:String):Boolean = synchronized(gate) {
        if(item.kind=="story" && MobsterBackgroundJobPolicy.storyDraftExpired(
                prefs(context,item.owner).getLong("created:${item.id}",0),System.currentTimeMillis())) {
            expireStoryDraft(context,item);return@synchronized false
        }
        if (!isActive(context,item) || MobsterSession.accountId.value != item.owner) return@synchronized false
        val p=prefs(context,item.owner)
        val ok=p.edit().putString("attempt:${item.id}",attempt).putString("state:${item.id}","running")
            .putInt("percent:${item.id}",0).putString("message:${item.id}","Preparing upload…").commit()
        if(ok) changed();ok
    }
    internal fun mayRun(context:Context,item:Item,attempt:String,generation:Long):Boolean {
        val p=prefs(context,item.owner)
        return MobsterBackgroundJobPolicy.mayRun(item.owner,MobsterSession.accountId.value,generation,
            MobsterSession.sessionGeneration.value,p.getString("state:${item.id}",null),attempt,
            p.getString("attempt:${item.id}",null))
    }
    internal fun progress(context:Context,item:Item,attempt:String,percent:Int) = synchronized(gate) {
        if (!mayRun(context,item,attempt,MobsterSession.sessionGeneration.value)) return@synchronized
        val p=prefs(context,item.owner); val n=percent.coerceIn(0,100)
        if (p.getInt("percent:${item.id}",0)==n) return@synchronized
        p.edit().putInt("percent:${item.id}",n)
            .putString("message:${item.id}",if(n==100) "Verifying publication…" else "Uploading $n%").apply();changed()
    }
    internal fun finish(context:Context,item:Item,state:String,message:String,attempt:String?=null) = synchronized(gate) {
        val p=prefs(context,item.owner)
        // A completed server response is authoritative even if cancel raced after the final request.
        if(!MobsterBackgroundJobPolicy.mayFinish(p.getString("state:${item.id}",null),attempt,
                p.getString("attempt:${item.id}",null),state)) return@synchronized
        val editor=p.edit().putString("state:${item.id}",state).putString("message:${item.id}",message)
            .putInt("percent:${item.id}",if(state=="published") 100 else p.getInt("percent:${item.id}",0))
            .remove("attempt:${item.id}")
        if(state=="published") {
            // Keep a minimal receipt and digest, not the draft body, file URI or encoded cover.
            editor.putString("receipt:${item.id}",digest(encode(item)))
                .putString("item:${item.id}",encode(item.copy(payload=JSONObject())))
            p.all.keys.filter { it.startsWith("sha:${item.id}:") }.forEach { editor.remove(it) }
            editor.remove("autoPoster:${item.id}")
        }
        check(editor.commit())
        changed()
    }
    suspend fun cancel(context: Context,owner:String,id:String):Unit = withContext(Dispatchers.IO) {
        check(MobsterSession.accountId.value==owner); val item=read(context,owner,canonical(id))?:return@withContext
        synchronized(gate) {
            val p=prefs(context,owner)
            if(isActive(context,item) || (item.kind=="story" && p.getString("state:$id",null)=="failed")) {
                check(p.edit().putString("state:$id","cancelled")
                    .putString("message:$id","Cancelled. Check My uploads if publication had already started.").commit());changed()
            }
        }
        WorkManager.getInstance(context.applicationContext).cancelUniqueWork(workName(owner,id)).result.get()
        if(item.kind=="story") transferLock.withLock {
            // A cancelled Story is terminal. A new draft needs a fresh operation ID;
            // reusing a server-cancelled batch cannot publish it and retains private media.
            val p=prefs(context,owner)
            if(p.getString("state:$id",null)=="cancelled") {
                try { MobsterStoryPublication.cancel(context,item) }
                catch(e:CancellationException) { throw e }
                catch(_:Exception) { /* server reconciliation expires an abandoned batch */ }
                finally {
                    MobsterStoryPublication.discard(context,item)
                    synchronized(gate) {
                        if(p.getString("state:$id",null)=="cancelled") {
                            check(p.edit().putString("item:$id",encode(item.copy(payload=JSONObject())))
                                .putString("message:$id","Story cancelled. Create a new Story to publish again.")
                                .remove("attempt:$id").commit());changed()
                        }
                    }
                }
            }
        }
        // No URI grant revocation: another queued job or legacy recovery may share it.
    }
    suspend fun retry(context: Context,owner:String,id:String):Unit = withContext(Dispatchers.IO) {
        check(MobsterSession.accountId.value==owner); val item=read(context,owner,canonical(id))?:return@withContext
        synchronized(gate) {
            val p=prefs(context,owner)
            if(item.kind=="story" && MobsterBackgroundJobPolicy.storyDraftExpired(p.getLong("created:$id",0),System.currentTimeMillis())) {
                expireStoryDraft(context,item);return@withContext
            }
            require(MobsterBackgroundJobPolicy.retryable(item.kind,p.getString("state:$id",null)))
            check(p.edit().putString("state:$id","queued").putString("message:$id","")
                .putInt("percent:$id",0).remove("attempt:$id").commit());changed()
        }
        try { schedule(context,item) } catch (e:CancellationException) { throw e }
        catch (_:Exception) { finish(context,item,"failed","Could not start background upload. Retry.") }
    }
    fun existingAssetItem(owner:String,assetId:String,rights:JSONObject?=null):Item {
        val id = UUID.nameUUIDFromBytes(("asset-publication:"+owner+":"+canonical(assetId)).toByteArray()).toString()
        return Item(owner, if(rights==null) id else UUID.randomUUID().toString(), "Publish existing media", "assetPublish",
            JSONObject().put("contentId",canonical(assetId)).put("rightsDeclaration",rights))
    }

    fun nativeItem(owner:String,file:MobsterNativeUpload.Selection,title:String,poster:ByteArray?,connection:String?,terabox:Boolean):Item =
        Item(owner,file.key,title,"media",JSONObject().put("uri",file.uri.toString()).put("name",file.name)
            .put("mime",file.mime).put("bytes",file.bytes).put("poster",MobsterUploadPoster.encoded(poster))
            .put("connection",connection).put("terabox",terabox))
    internal suspend fun fingerprint(context: Context,item: Item,file: MobsterNativeUpload.Selection,
                                     shouldContinue: () -> Boolean): String {
        val key = "sha:${item.id}:${file.key}"
        val p = prefs(context,item.owner)
        p.getString(key,null)?.let { return it }
        check(shouldContinue())
        val hash = MobsterCreatorMultipartUpload.fingerprint(context,item.owner,file.uri,file.bytes,shouldContinue)
            .joinToString("") { "%02x".format(it.toInt() and 255) }
        synchronized(gate) {
            check(shouldContinue())
            val prior=p.getString(key,null)
            if(prior!=null) { check(prior==hash); return prior }
            check(p.edit().putString(key,hash).commit())
        }
        return hash
    }
    private suspend fun automaticPoster(context: Context, item: Item, file: MobsterNativeUpload.Selection,
                                        shouldContinue: () -> Boolean): ByteArray? {
        if (!file.mime.startsWith("video/")) return null
        val p = prefs(context, item.owner)
        val key = "autoPoster:${item.id}"
        fun decode(value: String) = value.takeIf { it.isNotBlank() }?.let {
            android.util.Base64.decode(it, android.util.Base64.NO_WRAP)
        }
        p.getString(key, null)?.let { return decode(it) }
        check(shouldContinue())
        val generated = MobsterUploadPoster.fromVideo(context, file.uri)
        // Pin the exact chosen bytes (including "no usable poster") before
        // the first request. A retry never changes the operation's metadata.
        synchronized(gate) {
            check(shouldContinue())
            p.getString(key, null)?.let { return decode(it) }
            check(p.edit().putString(key, MobsterUploadPoster.encoded(generated).orEmpty()).commit())
        }
        return generated
    }
    internal suspend fun process(context:Context,item:Item,onProgress:(Float)->Unit,shouldContinue:()->Boolean):JSONObject {
        check(shouldContinue())
        if(item.kind=="story") return MobsterStoryPublication.process(context,item,onProgress,shouldContinue)
        if(item.kind=="post") return MobsterBackgroundPost.process(context,item,onProgress,shouldContinue)
        if(item.kind=="assetPublish") {
            val asset=canonical(item.payload.getString("contentId"))
            val route="/catalogue/assets/$asset"
            var status=MobsterSession.authenticated("GET",route,expectedId=item.owner,requestGuard=shouldContinue)
            if(status.optString("publicationState")=="published") return status
            val rights=item.payload.optJSONObject("rightsDeclaration")
            if(rights!=null) {
                MobsterSession.authenticated("POST","$route/rights-declarations",rights,expectedId=item.owner,
                    idempotencyKey=item.id+"-rights",requestGuard=shouldContinue)
                status=MobsterSession.authenticated("GET",route,expectedId=item.owner,requestGuard=shouldContinue)
            }
            if(status.optBoolean("publishable")) return MobsterSession.authenticated("POST","$route/publish",
                expectedId=item.owner,idempotencyKey=item.id,requestGuard=shouldContinue)
            if(status.optString("publicationState")=="removed" || status.optString("rightsState")=="restricted" ||
                status.optString("safetyState")=="quarantined" || status.optString("moderationState")=="removed")
                return JSONObject().put("state","rejected")
            return status.put("state","pending_approval")
        }
        if(item.kind=="creatorRecovery") return MobsterCreatorUploadRecovery.resumeAndPublish(
            context,item.owner,item.id,shouldContinue,onProgress,retainRecovery=true)
        val p=item.payload
        val file=MobsterNativeUpload.Selection(Uri.parse(p.getString("uri")),p.getString("name"),
            p.getString("mime"),p.getLong("bytes"),item.id)
        val poster=p.optString("poster").takeIf { !p.isNull("poster") && it.isNotBlank() }
            ?.let { android.util.Base64.decode(it,android.util.Base64.NO_WRAP) }
        val connection=p.optString("connection").takeIf { !p.isNull("connection") && it.isNotBlank() }
        if(connection==null) {
            val hash=fingerprint(context,item,file,shouldContinue)
            val automatic = if (poster == null) automaticPoster(context,item,file,shouldContinue) else null
            return MobsterNativeUpload.upload(context,item.owner,file,item.title,poster,
                shouldContinue=shouldContinue,expectedSha256=hash,automaticPoster=automatic,onProgress=onProgress)
        }
        val entry=MobsterCreatorUploadRecovery.prepare(context,item.owner,connection,file.uri,file.bytes,file.mime,
            item.title,true,p.optBoolean("terabox"),poster,stableUploadId=item.id,shouldContinue=shouldContinue)
        check(shouldContinue())
        return MobsterCreatorUploadRecovery.resumeAndPublish(context,item.owner,entry.uploadId,shouldContinue,onProgress,retainRecovery=true)
    }
}

class MobsterBackgroundUploadWorker(context:Context,params:WorkerParameters):CoroutineWorker(context,params) {
    override suspend fun doWork():Result = MobsterBackgroundUploads.transferLock.withLock {
        val owner=inputData.getString("owner") ?: return@withLock Result.failure()
        val id=inputData.getString("id") ?: return@withLock Result.failure()
        val item=runCatching { MobsterBackgroundUploads.read(applicationContext,owner,id) }.getOrNull()
            ?: return@withLock Result.failure()
        if(MobsterSession.accountId.value != owner) {
            MobsterBackgroundUploads.finish(applicationContext,item,"waiting_account","Waiting for the original account.")
            return@withLock Result.retry()
        }
        val attempt=UUID.randomUUID().toString(); val generation=MobsterSession.sessionGeneration.value
        if(!MobsterBackgroundUploads.begin(applicationContext,item,attempt)) return@withLock Result.success()
        val shouldContinue={ !isStopped && MobsterBackgroundUploads.mayRun(applicationContext,item,attempt,generation) }
        val notificationId=0x50000000 or (id.hashCode() and 0x0fffffff)
        var foreground=false; var last=-1
        try {
            // Long-running transfers require a real foreground execution context.
            if(item.kind in setOf("media","story","creatorRecovery") ||
                (item.kind=="post" && PostAttachment.read(item.payload).any { it.file != null })) {
                try {
                    val n=notice(0)
                    setForeground(if(Build.VERSION.SDK_INT>=29)
                        ForegroundInfo(notificationId,n,ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
                        else ForegroundInfo(notificationId,n));foreground=true
                } catch(e:CancellationException) { throw e }
                catch(_:Exception) {
                    if(runAttemptCount < 5) {
                        MobsterBackgroundUploads.finish(applicationContext,item,"retrying",
                            "Android deferred background transfer. Retrying.",attempt)
                        return@withLock Result.retry()
                    }
                    MobsterBackgroundUploads.finish(applicationContext,item,"failed",
                        "Android deferred background transfer. Open My uploads and retry.",attempt)
                    return@withLock Result.success()
                }
            }
            val result=MobsterBackgroundUploads.process(applicationContext,item,{ fraction ->
                if(shouldContinue()) {
                    val percent=(fraction.coerceIn(0f,1f)*100).toInt()
                    if(last!=percent) {
                        last=percent;MobsterBackgroundUploads.progress(applicationContext,item,attempt,percent)
                        if(foreground) postMobsterNotification(applicationContext,notificationId,notice(percent))
                        else MobsterUploadNotice.publish(applicationContext,owner,fraction,
                            if(percent==100) "Verifying publication…" else "Publishing…")
                    }
                }
            },shouldContinue)
            when {
                MobsterBackgroundJobPolicy.confirmed(item.kind,result.optString("publicationState"),result.optString("moderationState")) -> {
                    MobsterBackgroundUploads.finish(applicationContext,item,"published","Published.",attempt)
                    if(item.kind=="story") MobsterStoryPublication.discard(applicationContext,item)
                    if(MobsterSession.accountId.value==owner) {
                        if(item.kind=="creatorRecovery" || (item.kind=="media" &&
                            !item.payload.isNull("connection") && item.payload.optString("connection").isNotBlank()))
                            runCatching { MobsterCreatorUploadRecovery.discardCompleted(applicationContext,owner,id) }
                        MobsterHomePublication.published()
                        MobsterUploadNotice.publish(applicationContext,owner,null,"Published.",complete=true)
                    }
                    Result.success()
                }
                result.optString("state")=="pending_approval" && runAttemptCount<8 -> {
                    MobsterBackgroundUploads.finish(applicationContext,item,"retrying","Waiting for publication approval.",attempt)
                    Result.retry()
                }
                result.optString("state")=="pending_approval" -> {
                    MobsterBackgroundUploads.finish(applicationContext,item,"failed","Approval still pending. Retry from My uploads when ready.",attempt)
                    Result.success()
                }
                result.optString("state")=="rejected" -> {
                    val position = result.optInt("failedPosition")
                    val label = if (position > 0) "Attachment $position" else "Upload"
                    MobsterBackgroundUploads.finish(applicationContext,item,"failed","$label rejected. Review your media before retrying.",attempt)
                    Result.success()
                }
                else -> {
                    MobsterBackgroundUploads.finish(applicationContext,item,"failed","Publication not confirmed. Retry checks the same upload.",attempt)
                    Result.success()
                }
            }
        } catch(e:CancellationException) { throw e }
        catch(e:Exception) {
            if(!shouldContinue()) {
                MobsterBackgroundUploads.finish(applicationContext,item,"waiting_account","Waiting for the original account.",attempt)
                if(MobsterSession.accountId.value!=owner || MobsterSession.sessionGeneration.value!=generation) Result.retry()
                else Result.success()
            } else if((e is java.io.IOException || e is AccountError && (e.status==429 || e.status>=500)) && runAttemptCount<5) {
                MobsterBackgroundUploads.finish(applicationContext,item,"retrying","Connection interrupted. Retrying automatically.",attempt)
                Result.retry()
            } else {
                MobsterBackgroundUploads.finish(applicationContext,item,"failed","Could not confirm publication. Retry checks the same upload.",attempt)
                if(MobsterSession.accountId.value==owner) MobsterUploadNotice.publish(
                    applicationContext,owner,null,"Upload needs attention. Open My uploads.",complete=true)
                Result.success()
            }
        }
    }
    private fun notice(percent:Int):Notification {
        val context=applicationContext
        context.getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(MobsterUploadNotice.CHANNEL,"Mobster uploads",NotificationManager.IMPORTANCE_LOW))
        val pending=PendingIntent.getActivity(context,8312,Intent(context,MainActivity::class.java).apply {
            flags=Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
            putExtra(MainActivity.EXTRA_OPEN_TAB,14)
        },PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        return NotificationCompat.Builder(context,MobsterUploadNotice.CHANNEL).setSmallIcon(R.drawable.ic_mobster_notification)
            .setContentTitle("Mobster uploads").setContentText(if(percent==100) "Verifying publication…" else "Uploading $percent%")
            .setContentIntent(pending).setProgress(100,percent,false).setOngoing(true).setOnlyAlertOnce(true)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE).build()
    }
}
