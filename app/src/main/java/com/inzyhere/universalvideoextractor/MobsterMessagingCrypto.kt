package com.inzyhere.universalvideoextractor

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject
import org.matrix.rustcomponents.sdk.crypto.*
import uniffi.matrix_sdk_crypto.CollectStrategy
import uniffi.matrix_sdk_crypto.DecryptionSettings
import uniffi.matrix_sdk_crypto.TrustRequirement
import java.io.File
import java.security.KeyStore
import java.security.SecureRandom
import java.util.Base64
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** The relay never receives this vault, SDK store password or decrypted content. */
internal class MessageVault(context:Context,owner:String) {
    val root=File(context.noBackupFilesDir,"messages/"+UUID.fromString(owner)).apply {mkdirs()}
    private val alias="mobster.dm.$owner"
    private val key by lazy {
        val store=KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        store.getKey(alias,null) as? SecretKey ?: KeyGenerator.getInstance("AES","AndroidKeyStore").run {
            init(KeyGenParameterSpec.Builder(alias,KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256).build())
            generateKey()
        }
    }
    fun read(name:String):JSONObject? {
        val file=AtomicFile(File(root,name))
        if(!file.baseFile.exists()) return null
        val bytes=file.readFully()
        val cipher=Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE,key,GCMParameterSpec(128,bytes,0,12))
        cipher.updateAAD(name.toByteArray())
        return JSONObject(String(cipher.doFinal(bytes,12,bytes.size-12),Charsets.UTF_8))
    }
    fun save(name:String,value:JSONObject) {
        val file=AtomicFile(File(root,name))
        val cipher=Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE,key)
        cipher.updateAAD(name.toByteArray())
        val stream=file.startWrite()
        try {
            stream.write(cipher.iv)
            stream.write(cipher.doFinal(value.toString().toByteArray()))
            file.finishWrite(stream)
        } catch(e:Exception) { file.failWrite(stream);throw e }
    }
    fun remove(name:String)=AtomicFile(File(root,name)).delete()
}

/** Only opened on an opted-in account. Matrix handles identity, session ratchets and SAS. */
internal class MobsterMessagingCrypto(context:Context,private val owner:String):AutoCloseable {
    private val gate=Mutex()
    private val vault=MessageVault(context,owner)
    private val user=mx(owner)
    private val credentials=vault.read("device") ?: JSONObject().put("id",UUID.randomUUID().toString())
        .put("password",Base64.getEncoder().encodeToString(ByteArray(32).also { SecureRandom().nextBytes(it) }))
        .also {vault.save("device",it)}
    val id=credentials.getString("id")
    private val sdk=OlmMachine(user,id,File(vault.root,"sdk").apply{mkdirs()}.absolutePath,
        credentials.getString("password"))
    private val settings=DecryptionSettings(TrustRequirement.CROSS_SIGNED)
    private var sas:Sas?=null
    private fun mx(account:String)="@$account:mobster.online"
    private suspend fun post(route:String,payload:JSONObject,operation:String?=null)=
        MobsterSession.authenticated("POST","/dm/$route",payload,owner,idempotencyKey=operation)
    private suspend fun get(route:String)=MobsterSession.authenticated("GET","/dm/$route",expectedId=owner)
    private fun ingest(events:JSONArray,changed:List<String> = emptyList())=sdk.receiveSyncChanges(
        events.toString(),DeviceLists(changed, emptyList()),emptyMap(),null,UUID.randomUUID().toString(),settings)
    private fun mark(key:String,type:RequestType,response:JSONObject) =
        sdk.markRequestAsSent(key,type,response.toString())
    suspend fun enroll():String=gate.withLock {
        val pending=vault.read("enroll") ?: run {
            // Second devices must not generate a replacement account master key.
            // Enroll only their own device keys, then let a trusted device cross-sign.
            val initialized=get("devices").getBoolean("identityInitialized")
            val payload=JSONObject().put("deviceId",id)
            val upload:Request.KeysUpload
            if(initialized) {
                ingest(JSONArray())
                upload=sdk.outgoingRequests().filterIsInstance<Request.KeysUpload>().first()
                payload.put("device_keys",JSONObject(upload.body).getJSONObject("device_keys"))
            } else {
                val boot=sdk.bootstrapCrossSigning()
                val signing=boot.uploadSigningKeysRequest
                upload=boot.uploadKeysRequest as? Request.KeysUpload
                    ?:sdk.outgoingRequests().filterIsInstance<Request.KeysUpload>().first()
                val signed=JSONObject(boot.uploadSignatureRequest.body).getJSONObject(user).getJSONObject(id)
                payload.put("device_keys",signed)
                    .put("identity",JSONObject().put("master_keys",JSONObject(signing.masterKey))
                        .put("self_signing_keys",JSONObject(signing.selfSigningKey))
                        .put("user_signing_keys",JSONObject(signing.userSigningKey)))
            }
            payload.put("one_time_keys",JSONObject(upload.body).optJSONObject("one_time_keys")?:JSONObject())
            JSONObject().put("requestId",upload.requestId).put("payload",payload).also {vault.save("enroll",it)}
        }
        val response=post("devices",pending.getJSONObject("payload"))
        mark(pending.getString("requestId"),RequestType.KEYS_UPLOAD,response)
        vault.remove("enroll")
        response.getString("state")
    }
    private suspend fun directory(peer:String,link:Boolean=false,claim:Boolean=true):JSONObject {
        val users=listOf(user,mx(peer)).distinct()
        sdk.updateTrackedUsers(users)
        ingest(JSONArray(),users)
        val reply=if(link) get("verification/directory") else post("keys/query",JSONObject().put("peerId",peer))
        for(request in sdk.outgoingRequests().filterIsInstance<Request.KeysQuery>()) {
            if(request.users.all { it in users }) mark(request.requestId,RequestType.KEYS_QUERY,reply)
        }
        if(link) return reply
        val master=reply.getJSONObject("master_keys").getJSONObject(mx(peer)).getJSONObject("keys")
        val pin="pin-"+UUID.fromString(peer)
        val stored=vault.read(pin)
        if(stored==null) vault.save(pin,master) else check(master.toString()==stored.toString()) {"Identity changed"}
        val missing=if(claim) sdk.getMissingSessions(users) as? Request.KeysClaim else null
        if(missing!=null) {
            val destinations=missing.oneTimeKeys.values.flatMap { it.keys }
            val response=post("keys/claim",JSONObject().put("peerId",peer).put("devices",JSONArray(destinations)))
            mark(missing.requestId,RequestType.KEYS_CLAIM,response)
        }
        return reply
    }

    private fun targetBody(body:String,target:String,device:String):JSONObject {
        val json=JSONObject(body)
        return (json.optJSONObject("messages")?:json).getJSONObject(target).getJSONObject(device)
    }
    private fun encrypt(target:String,device:String,event:String,content:JSONObject):JSONObject {
        val sent=sdk.createEncryptedToDeviceRequest(target,device,event,content.toString(),
            CollectStrategy.IDENTITY_BASED_STRATEGY) as Request.ToDevice
        require(sent.eventType=="m.room.encrypted")
        return targetBody(sent.body,target,device)
    }
    private fun historyFile(conv:String)="thread-"+UUID.fromString(conv)
    fun history(conv:String)=vault.read(historyFile(conv))?.optJSONArray("items")?.objects().orEmpty()
    private fun record(conv:String,msg:JSONObject) {
        val prior=history(conv)
        if(prior.any { it.optString("messageId")==msg.getString("messageId") }) return
        vault.save(historyFile(conv),JSONObject().put("items",JSONArray(prior+msg)))
    }
    private suspend fun flush() {
        val pending=vault.read("outbox")?:return
        val body=pending.getJSONObject("payload")
        val conv=pending.getString("conversation")
        post("conversations/$conv/messages",body,body.getString("messageId"))
        record(conv,pending.getJSONObject("message"))
        vault.remove("outbox")
    }
    suspend fun send(conv:String,peer:String,text:String,story:String?=null,mention:Boolean=false)=gate.withLock {
        require(text.isNotBlank() && text.length<=2000)
        val pending=vault.read("outbox")
        if(pending!=null) {
            val prior=pending.getJSONObject("message")
            val same=pending.getString("conversation")==conv && prior.optString("text")==text &&
                prior.optString("storySegmentId").ifBlank { null }==story &&
                prior.optString("type")==when { mention->"story_mention";story!=null->"story_reply";else->"text" }
            flush()
            if(same)return@withLock
        }
        val message=UUID.randomUUID().toString()
        val content=JSONObject().put("conversationId",conv).put("messageId",message).put("sender",user)
            .put("text",text).put("type",when { mention->"story_mention";story!=null->"story_reply";else->"text" })
        if(story!=null) content.put("storySegmentId",UUID.fromString(story).toString())
        val directory=directory(peer).getJSONObject("device_keys")
        val envelopes=JSONArray()
        for(target in listOf(user,mx(peer))) {
            val devices=directory.getJSONObject(target)
            check(devices.length()>0)
            for(device in devices.keys()) if(device!=id) {
                envelopes.put(JSONObject().put("deviceId",device)
                    .put("ciphertext",encrypt(target,device,"online.mobster.message",content)))
            }
        }
        val payload=JSONObject().put("messageId",message).put("envelopes",envelopes)
        vault.save("outbox",JSONObject().put("payload",payload).put("message",content).put("conversation",conv))
        flush()
    }
    suspend fun sync():Int=gate.withLock {
        // Unreadable ciphertext must neither be acknowledged nor stall later
        // messages. Start from the beginning each refresh; bounded pages give
        // correct devices a chance to retry missing keys without losing data.
        var after=0L
        var unavailable=0
        val queried=mutableSetOf<String>()
        repeat(10) {
            val incoming=get("sync?after=$after").getJSONArray("items").objects()
            if(incoming.isEmpty()) {
                replenishKeys()
                return@withLock unavailable
            }
            val ids=JSONArray()
            for(row in incoming) {
                after=row.getLong("seq")
                val message=row.getString("messageId")
                val conv=row.getString("conversationId")
                try {
                    UUID.fromString(message);UUID.fromString(conv)
                    if(history(conv).none { it.optString("messageId")==message }) {
                        val sender=row.getString("sender")
                        val peer=UUID.fromString(sender.removePrefix("@").substringBefore(":")).toString()
                        check(sender==mx(peer))
                        if(peer !in queried) {
                            directory(peer,claim=false)
                            queried.add(peer)
                        }
                        val event=JSONObject().put("type","m.room.encrypted").put("sender",sender)
                            .put("content",row.getJSONObject("ciphertext"))
                        val result=ingest(JSONArray().put(event)).toDeviceEvents.single()
                        val decrypted=JSONObject(result)
                        check(decrypted.getString("type")=="online.mobster.message")
                        val content=decrypted.getJSONObject("content")
                        check(content.getString("messageId")==message && content.getString("conversationId")==conv &&
                            content.getString("sender")==sender)
                        check(content.getString("text").length<=2000)
                        record(conv,content)
                    }
                    ids.put(message)
                } catch(e:CancellationException){throw e}
                catch(_:Exception){unavailable++}
            }
            if(ids.length()>0) post("ack",JSONObject().put("messageIds",ids))
            if(incoming.size<10) {
                replenishKeys()
                return@withLock unavailable
            }
        }
        replenishKeys()
        unavailable
    }
    private suspend fun replenishKeys() {
        for(request in sdk.outgoingRequests().filterIsInstance<Request.KeysUpload>()) {
            val keys=JSONObject(request.body).optJSONObject("one_time_keys")?:JSONObject()
            val response=post("keys/upload",JSONObject().put("one_time_keys",keys))
            mark(request.requestId,RequestType.KEYS_UPLOAD,response)
        }
    }

    // A history page is encrypted by the existing Matrix Olm machine for the
    // specific linked device. The relay never receives the account's vault or
    // SDK credentials. Persist each encrypted retry until acknowledged.
    suspend fun sendHistory(destination:String)=gate.withLock {
        val target=UUID.fromString(destination).toString()
        require(target!=id)
        var plan=vault.read("historyTransfer")
        if(plan==null) {
            val roster=directory(owner).getJSONObject("device_keys").getJSONObject(user)
            check(roster.has(target))
            val transfer=post("transfers",JSONObject().put("destination",target)).getString("transferId")
            val pages=JSONArray()
            var page=JSONArray()
            val files=vault.root.listFiles()?.filter { it.name.startsWith("thread-") }?.sortedBy { it.name }.orEmpty()
            for(file in files) {
                val conv=file.name.removePrefix("thread-")
                if(runCatching { UUID.fromString(conv) }.isFailure) continue
                for(message in history(conv)) {
                    val item=JSONObject().put("conversationId",conv).put("message",message)
                    if(page.length()>0 && page.toString().toByteArray().size+item.toString().toByteArray().size>12000) {
                        pages.put(page);page=JSONArray()
                    }
                    check(item.toString().toByteArray().size<12000)
                    page.put(item)
                }
            }
            if(page.length()>0) pages.put(page)
            check(pages.length()<=256) { "History is too large for one transfer" }
            plan=JSONObject().put("destination",target).put("transferId",transfer).put("pages",pages).put("next",0)
            vault.save("historyTransfer",plan)
        }
        val state=requireNotNull(plan)
        check(state.getString("destination")==target)
        val transfer=state.getString("transferId")
        val pages=state.getJSONArray("pages")
        while(state.getInt("next")<pages.length()) {
            val index=state.getInt("next")
            val pending=state.optJSONObject("pending") ?: run {
                directory(owner)
                encrypt(user,target,"online.mobster.history",JSONObject()
                    .put("transferId",transfer).put("page",index).put("items",pages.getJSONArray(index)))
                    .also {state.put("pending",it);vault.save("historyTransfer",state)}
            }
            MobsterSession.authenticated("PUT","/dm/transfers/$transfer/pages/$index",
                JSONObject().put("ciphertext",pending),owner)
            state.remove("pending")
            state.put("next",index+1)
            vault.save("historyTransfer",state)
        }
        post("transfers/$transfer/finish",JSONObject().put("pageCount",pages.length()))
        vault.remove("historyTransfer")
    }

    suspend fun receiveHistory()=gate.withLock {
        val incoming=get("transfers").getJSONArray("items").objects().filter {
            it.optString("destination")==id && !it.isNull("pageCount")
        }
        for(row in incoming) {
            val transfer=UUID.fromString(row.getString("transferId")).toString()
            val count=row.getInt("pageCount")
            val source=UUID.fromString(row.getString("source")).toString()
            val roster=directory(owner).getJSONObject("device_keys").getJSONObject(user)
            check(source!=id && roster.has(source) && count in 0..256)
            val key=roster.getJSONObject(source).getJSONObject("keys").getString("curve25519:"+source)
            for(page in row.getInt("acknowledged")+1 until count) {
                val receipt="transfer-$transfer-$page"
                if(vault.read(receipt)==null) {
                    val cipher=get("transfers/$transfer/pages/$page").getJSONObject("ciphertext")
                    check(cipher.getString("sender_key")==key)
                    val event=JSONObject().put("type","m.room.encrypted").put("sender",user).put("content",cipher)
                    val decrypted=JSONObject(ingest(JSONArray().put(event)).toDeviceEvents.single())
                    check(decrypted.getString("type")=="online.mobster.history")
                    val content=decrypted.getJSONObject("content")
                    check(content.getString("transferId")==transfer && content.getInt("page")==page)
                    for(item in content.getJSONArray("items").objects()) {
                        val conv=UUID.fromString(item.getString("conversationId")).toString()
                        val message=item.getJSONObject("message")
                        check(message.getString("conversationId")==conv)
                        UUID.fromString(message.getString("messageId"))
                        record(conv,message)
                    }
                    vault.save(receipt,JSONObject().put("received",true))
                }
                post("transfers/$transfer/ack",JSONObject().put("page",page))
                vault.remove(receipt)
            }
            MobsterSession.authenticated("DELETE","/dm/transfers/$transfer",expectedId=owner)
        }
    }

    private suspend fun forward(request:OutgoingVerificationRequest,device:String) {
        val msg=request as OutgoingVerificationRequest.ToDevice
        post("verification/events",JSONObject().put("destination",device).put("type",msg.eventType)
            .put("content",targetBody(msg.body,user,device)))
    }
    suspend fun startVerification(device:String)=gate.withLock {
        directory(owner,true)
        val result=requireNotNull(sdk.startSasWithDevice(user,device))
        sas=result.sas
        forward(result.request,device)
    }
    suspend fun verifyStep(confirm:Boolean=false):List<Int>? = gate.withLock {
        val items=get("verification/events").getJSONArray("items").objects()
        if(items.isNotEmpty()) {
            directory(owner,true)
            for(row in items) {
                ingest(JSONArray().put(row))
                val flow=row.getJSONObject("content").optString("transaction_id")
                if(sas==null) sas=sdk.getVerification(user,flow)?.asSas()
                val current=sas?:continue
                if(current.state() is SasState.Started) current.accept()?.let {forward(it,current.otherDeviceId())}
            }
            post("verification/ack",JSONObject().put("ids",JSONArray(items.map {it.getLong("id")})))
        }
        val current=sas ?:return@withLock null
        val device=current.otherDeviceId()
        if(confirm && current.state() is SasState.KeysExchanged)
            current.confirm()?.requests?.forEach { forward(it,device) }
        for(msg in sdk.outgoingRequests().filterIsInstance<Request.ToDevice>()) {
            if(msg.eventType.startsWith("m.key.verification.")) {
                forward(OutgoingVerificationRequest.ToDevice(msg.requestId,msg.eventType,msg.body),device)
                mark(msg.requestId,RequestType.TO_DEVICE,JSONObject())
            }
        }
        if(current.isDone()) {
            val target=get("devices").getJSONArray("items").objects().firstOrNull {
                it.getString("deviceId")==device && it.getString("state")=="pending" }
            if(target!=null) {
                val signature=JSONObject(sdk.verifyDevice(user,device).body).getJSONObject(user).getJSONObject(device)
                post("devices/$device/verify",JSONObject().put("device_keys",signature))
            }
            sas=null
        }
        (current.state() as? SasState.KeysExchanged)?.decimals
    }
    override fun close(){sdk.close()}
}
