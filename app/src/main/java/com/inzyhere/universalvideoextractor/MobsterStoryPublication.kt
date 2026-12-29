@file:androidx.annotation.OptIn(markerClass = [androidx.media3.common.util.UnstableApi::class])
package com.inzyhere.universalvideoextractor

import android.content.Context
import android.graphics.Bitmap
import android.graphics.ImageDecoder
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.transformer.*
import androidx.media3.effect.Presentation
import kotlinx.coroutines.*
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/** Deterministic staging paths survive a retry. A receipt is the only authority for completed parts. */
internal object MobsterStoryPublication {
    private fun folder(context:Context, item:MobsterBackgroundUploads.Item) =
        File(context.noBackupFilesDir,"stories/${item.owner}/${item.id}")

    fun discard(context:Context, item:MobsterBackgroundUploads.Item) {
        folder(context,item).deleteRecursively()
    }

    // WorkManager holds the shared transfer mutex while this sweep runs.
    // Only derived files under the private Story staging tree are removed.
    fun discardExpired(context:Context,now:Long=System.currentTimeMillis()) {
        File(context.noBackupFilesDir,"stories").listFiles()?.filter { it.isDirectory }?.forEach { account ->
            account.listFiles()?.filter { it.isDirectory &&
                MobsterBackgroundJobPolicy.storyDraftExpired(it.lastModified(),now) }?.forEach { it.deleteRecursively() }
        }
    }

    private suspend fun prepareVideo(context:Context, attachment:PostAttachment, edit:JSONObject, target:File) =
        withContext(Dispatchers.Main) {
            suspendCancellableCoroutine { continuation ->
                val start = edit.optLong("from") * 1000
                val end = start + edit.optLong("seconds",60).coerceIn(1,60) * 1000
                val item = MediaItem.Builder().setUri(attachment.file!!.uri)
                    .setClippingConfiguration(MediaItem.ClippingConfiguration.Builder()
                        .setStartPositionMs(start).setEndPositionMs(end).build()).build()
                val presentation = if(edit.optBoolean("portrait")) Presentation.createForWidthAndHeight(
                    720,1280,Presentation.LAYOUT_SCALE_TO_FIT_WITH_CROP) else Presentation.createForHeight(720)
                val output = EditedMediaItem.Builder(item).setEffects(Effects(emptyList(),listOf(presentation))).build()
                val transformer = Transformer.Builder(context).setVideoMimeType(MimeTypes.VIDEO_H264)
                    .setAudioMimeType(MimeTypes.AUDIO_AAC).addListener(object: Transformer.Listener {
                        override fun onCompleted(composition:Composition,exportResult:ExportResult) {
                            if(continuation.isActive) continuation.resume(Unit)
                        }
                        override fun onError(composition:Composition,exportResult:ExportResult,exportException:ExportException) {
                            if(continuation.isActive) continuation.resumeWithException(exportException)
                        }
                    }).build()
                continuation.invokeOnCancellation { android.os.Handler(context.mainLooper).post { transformer.cancel() } }
                transformer.start(output,target.absolutePath)
            }
        }

    private fun photo(context:Context, attachment:PostAttachment, portrait:Boolean, target:File) {
        val source=ImageDecoder.createSource(context.contentResolver,attachment.file!!.uri)
        val original=ImageDecoder.decodeBitmap(source) { decoder,info,_ ->
            val w=info.size.width
            val h=info.size.height
            require(w.toLong()*h<=100_000_000 && !info.isAnimated)
            decoder.allocator=ImageDecoder.ALLOCATOR_SOFTWARE
            decoder.setTargetSampleSize(((maxOf(w,h)+2047)/2048).coerceAtLeast(1))
        }
        val w=minOf(original.width,(original.height*9/16).coerceAtLeast(1))
        val h=minOf(original.height,(original.width*16/9).coerceAtLeast(1))
        val image=if(portrait) Bitmap.createBitmap(original,(original.width-w)/2,(original.height-h)/2,w,h) else original
        try { target.outputStream().use { check(image.compress(Bitmap.CompressFormat.JPEG,90,it)) } }
        finally { if(image!==original) image.recycle(); original.recycle() }
    }

    suspend fun process(context:Context,item:MobsterBackgroundUploads.Item,progress:(Float)->Unit,
                        running:()->Boolean):JSONObject = withContext(Dispatchers.IO) {
        val root=folder(context,item).apply { mkdirs() }
        val owner=item.owner
        val files=PostAttachment.read(item.payload)
        val edits=item.payload.getJSONObject("edits")
        val policy=MobsterSession.authenticated("GET","/stories/policy",expectedId=owner)
        require(files.size in 1..policy.getInt("maxItems"))
        val segments=JSONArray()
        val sources=files.mapIndexed { index,file ->
            check(running())
            val edit=edits.optJSONObject(file.key)?:JSONObject()
            val target=File(root,"$index.media")
            val video=file.kind=="video"
            if(!target.exists()) {
                val partial=File(root,"$index.tmp")
                partial.delete()
                if(video) prepareVideo(context,file,edit,partial)
                else photo(context,file,edit.optBoolean("portrait"),partial)
                check(running() && partial.renameTo(target))
            }
            require(target.length() in 1L..policy.getLong(if(video) "videoBytes" else "photoBytes"))
            val digest=target.inputStream().use { MessageDigest.getInstance("SHA-256").digestStream(it) }
            segments.put(JSONObject().put("position",index).put("mimeType",if(video) "video/mp4" else "image/jpeg")
                .put("sizeBytes",target.length()).put("sha256",digest).put("caption",edit.optString("caption"))
                .put("altText",edit.optString("altText")))
            target
        }
        val total=sources.sumOf { it.length() }
        require(total<=policy.getLong("batchBytes"))
        val batch=MobsterSession.authenticated("POST","/stories/batches",JSONObject()
            .put("segments",segments).put("audience",item.payload.getString("audience")),owner,
            idempotencyKey=item.id,requestGuard=running)
        val id=java.util.UUID.fromString(batch.getString("batchId")).toString()
        check(File(root,"batch").apply { writeText(id) }.exists())
        val uploads=batch.getJSONArray("uploads")
        require(uploads.length()==files.size)
        var bytes=0L
        for(index in sources.indices) {
            val row=uploads.getJSONObject(index)
            require(row.getInt("position")==index)
            val route="/stories/uploads/"+java.util.UUID.fromString(row.getString("uploadId"))
            val partSize=row.getInt("partSizeBytes").also { require(it in 1..16*1024*1024) }
            val done=row.getJSONArray("parts").let { a -> List(a.length()){a.getInt(it)}.toSet() }
            sources[index].inputStream().buffered().use { source ->
                var part=1
                var left=sources[index].length()
                while(left>0) {
                    check(running())
                    val buffer=ByteArray(minOf(left,partSize.toLong()).toInt())
                    java.io.DataInputStream(source).readFully(buffer)
                    if(!row.getBoolean("verified") && part !in done)
                        MobsterSession.authenticated("POST","$route/chunk",expectedId=owner,
                            chunk=buffer,part=part,requestGuard=running)
                    left-=buffer.size
                    bytes+=buffer.size
                    progress((bytes.toFloat()/total).coerceAtMost(.99f))
                    part++
                }
            }
            if(!row.getBoolean("verified")) MobsterSession.authenticated("POST","$route/complete",JSONObject(),
                owner,requestGuard=running)
        }
        val result=MobsterSession.authenticated("POST","/stories/batches/$id/publish",JSONObject(),
            owner,idempotencyKey=item.id,requestGuard=running)
        check(result.getString("state")=="published" && result.getString("batchId")==id)
        result.put("publicationState","published")
    }

    suspend fun cancel(context:Context,item:MobsterBackgroundUploads.Item) {
        val id=File(folder(context,item),"batch").takeIf { it.isFile }?.readText() ?: return
        val route="/stories/batches/"+java.util.UUID.fromString(id)
        val batch=MobsterSession.authenticated("GET",route,expectedId=item.owner)
        if(batch.optString("state")=="uploading")
            MobsterSession.authenticated("DELETE","$route/cancel",expectedId=item.owner)
    }

    private fun MessageDigest.digestStream(input:java.io.InputStream):String {
        val bytes=ByteArray(65536)
        while(true) {
            val n=input.read(bytes)
            if(n<0) break
            update(bytes,0,n)
        }
        return digest().joinToString("") { "%02x".format(it.toInt() and 255) }
    }
}
