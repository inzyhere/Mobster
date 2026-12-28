package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.ConnectivityManager
import androidx.room.withTransaction
import com.inzyhere.universalvideoextractor.data.local.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject
import java.io.File
import java.util.UUID

/** Durable, explicitly selected native social changes. Acknowledged and queued
 * results are distinct; the UI must not present a queued post as published.
 */
internal object MobsterSocialOutbox {
    private const val MAX_ROWS=1000
    private val lock=Mutex()
    private val io=CoroutineScope(SupervisorJob()+Dispatchers.IO)
    private lateinit var app:Context
    private val status=MutableStateFlow<String?>(null)
    val failures=status.asStateFlow()
    private val changes=MutableStateFlow(0L)
    val revision=changes.asStateFlow()
    data class Acknowledged(val owner:String,val generation:Long,val route:String,val target:String,val result:JSONObject)
    private val receipts=MutableSharedFlow<Acknowledged>(extraBufferCapacity=64)
    val acknowledgements=receipts.asSharedFlow()
    sealed interface Submission {
        data class Committed(val response:JSONObject):Submission
        data object Queued:Submission
    }
    fun initialize(context:Context) { app=context.applicationContext }
    fun clearStatus() { status.value=null }
    fun purge(activeScope:()->String?) {
        if(!::app.isInitialized) return
        io.launch {
            lock.withLock {
                if(!exists()) return@withLock
                val dao=MobsterSocialOutboxDatabase.get(app).outbox()
                val scope=activeScope()
                runCatching { if(scope==null) dao.clear() else dao.purgeOther(scope) }
            }
        }
    }
    private fun networkKnownUnavailable():Boolean=runCatching {
        app.getSystemService(ConnectivityManager::class.java)?.activeNetwork==null
    }.getOrDefault(false)
    private fun exists()=File(app.noBackupFilesDir,"mobster_social_outbox.db").exists()
    private fun scope(owner:String,generation:Long)=MobsterLibraryOutbox.socialScope(owner,generation)
    private fun enabled(owner:String,generation:Long)=MobsterLibraryOutbox.socialEnabled(owner,generation)
    private fun current(owner:String,generation:Long)=MobsterSession.accountId.value==owner &&
        MobsterSession.sessionGeneration.value==generation

    suspend fun submit(owner:String,route:String,body:JSONObject,guard:()->Boolean={true}):Submission {
        val generation=MobsterSession.sessionGeneration.value
        val valid={ current(owner,generation) && guard() }
        if(!valid()) throw CancellationException("Social session changed")
        return lock.withLock {
            if(!valid()) throw CancellationException("Social session changed")
            val bound=scope(owner,generation)
            val payload=MobsterSocialMutation.safePayload(route,body)
            if(!::app.isInitialized || bound==null || !enabled(owner,generation) || payload==null) {
                // Do not let an ordinary write overtake earlier queued work.
                if(::app.isInitialized && bound!=null && exists() &&
                    MobsterSocialOutboxDatabase.get(app).outbox().first(bound)!=null)
                    throw IllegalStateException("Pending social sync")
                val result=MobsterSession.authenticated("POST",route,body,expectedId=owner,requestGuard=valid)
                return@withLock Submission.Committed(result)
            }
            val mutationId=UUID.randomUUID().toString()
            val db=MobsterSocialOutboxDatabase.get(app)
            db.withTransaction {
                if(!valid() || scope(owner,generation)!=bound) throw CancellationException("Social session changed")
                val dao=db.outbox()
                dao.purgeOther(bound)
                check(dao.count(bound)<MAX_ROWS) { "Social sync queue is full" }
                dao.insert(SocialOutboxRow(scope=bound,mutationId=mutationId,route=route,
                    payload=payload.toString(),createdAt=System.currentTimeMillis()))
                if(!valid() || scope(owner,generation)!=bound) throw CancellationException("Social session changed")
            }
            // After durable insertion, replay is account-bound, not screen-bound.
            // Worker retains the same mutation ID if the response is lost.
            MobsterLibraryOutbox.scheduleSocial()
            if(networkKnownUnavailable()) return@withLock Submission.Queued
            val outcome=drainLocked(owner,generation,mutationId)
            outcome.second?.let { Submission.Committed(it) } ?: Submission.Queued
        }
    }

    suspend fun drain(owner:String,generation:Long)=lock.withLock { drainLocked(owner,generation,null).first }

    private suspend fun drainLocked(owner:String,generation:Long,requested:String?):Pair<Boolean,JSONObject?> {
        if(!::app.isInitialized || !exists()) return true to null
        val bound=scope(owner,generation) ?: return true to null
        val active={ scope(owner,generation)==bound && current(owner,generation) }
        val dao=MobsterSocialOutboxDatabase.get(app).outbox()
        var receipt:JSONObject?=null
        repeat(32) {
            if(!active()) return true to receipt
            val row=dao.first(bound) ?: return true to receipt
            val age=System.currentTimeMillis()-row.createdAt
            if(age !in 0 until MobsterLibraryOutbox.MAX_AGE) {
                if(!active()) return true to receipt
                dao.delete(bound,row.mutationId)
                if(active()) status.value="An offline social change expired. Please try again."
                if(row.mutationId==requested) throw IllegalStateException("Social change expired")
                return@repeat
            }
            if(!enabled(owner,generation)) return false to receipt
            val payload=runCatching { JSONObject(row.payload) }.getOrNull()
            if(payload==null || MobsterSocialMutation.safePayload(row.route,payload)?.toString()!=payload.toString()) {
                if(!active()) return true to receipt
                dao.delete(bound,row.mutationId)
                if(active()) status.value="An offline social change was invalid. Please try again."
                if(row.mutationId==requested) throw IllegalStateException("Invalid social change")
                return@repeat
            }
            val response=try {
                MobsterSession.authenticated("POST",row.route,payload,expectedId=owner,
                    idempotencyKey=row.mutationId,requestGuard=active)
            } catch(cancelled:CancellationException) { throw cancelled }
            catch(failure:AccountError) {
                if(!active()) return true to receipt
                if(failure.code=="social_outbox_disabled") {
                    MobsterLibraryOutbox.observeCapability(owner,generation,true,false)
                    return false to receipt
                }
                if(failure.status !in setOf(400,404,409,422) || failure.code=="stale_push_request") return false to receipt
                dao.delete(bound,row.mutationId)
                if(active()) status.value="An offline social change was rejected. Please try again."
                if(row.mutationId==requested) throw failure
                return@repeat
            } catch(_:Exception) { return false to receipt }
            if(!MobsterSocialMutation.validReceipt(row.route,payload,response)) return false to receipt
            if(!active()) return true to receipt
            dao.delete(bound,row.mutationId)
            if(active()) {
                changes.value++
                val target=payload.optString("postId").ifBlank { payload.optString("targetId").ifBlank { payload.optString("commentId") } }
                receipts.tryEmit(Acknowledged(owner,generation,row.route,target,response))
                if(row.mutationId==requested) receipt=response
            }
        }
        return (dao.first(bound)==null) to receipt
    }
}
