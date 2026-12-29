package com.inzyhere.universalvideoextractor

import android.widget.Toast
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.graphics.Color
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.UUID

/** Same account-owned follow graph for playback and search. External identity
 * never falls back to a display name, and native follows never use provider IDs. */
internal data class CreatorFollowTarget(val externalKey:String?=null,val nativeId:String?=null) {
    companion object {
        fun resolve(platform:String,channelId:String,channelUrl:String,allowNative:Boolean):CreatorFollowTarget? {
            if(platform.equals("Mobster",true)) {
                if(!allowNative) return null
                val id=runCatching { UUID.fromString(channelId).toString() }.getOrNull()
                return id?.takeIf { it==channelId }?.let { CreatorFollowTarget(nativeId=it) }
            }
            return MobsterExternalSubscriptions.key(platform,channelId,channelUrl)?.let { CreatorFollowTarget(externalKey=it) }
        }
    }
}

@Composable
internal fun MobsterCreatorFollowAction(platform:String,channelId:String,channelUrl:String,
                                       name:String,allowNative:Boolean=false,
                                       tint: Color = MaterialTheme.colorScheme.primary) {
    val target=CreatorFollowTarget.resolve(platform,channelId,channelUrl,allowNative) ?: return
    val owner by MobsterSession.accountId.collectAsState()
    if(target.nativeId!=null && target.nativeId==owner) return
    val context=LocalContext.current
    val scope=rememberCoroutineScope()
    val external by MobsterExternalSubscriptions.state.collectAsState()
    val realtime by MobsterRealtime.view.collectAsState()
    val generation by MobsterSession.sessionGeneration.collectAsState()
    var busy by remember(owner,target,generation) { mutableStateOf(false) }
    var nativeRelationship by remember(owner,target,generation) { mutableStateOf<String?>(null) }
    // A local mutation also re-reads the authoritative state; remote changes
    // are delivered by the existing relationship invalidation stream.
    var revision by remember(owner,target,generation) { mutableIntStateOf(0) }
    val refreshTick=MobsterVisibleSocialRefresh(owner,target.nativeId!=null,busy)
    LaunchedEffect(owner,target,generation,revision,realtime.owner,realtime.revisions["relationships"],refreshTick) {
        val account=owner ?: return@LaunchedEffect
        val id=target.nativeId ?: return@LaunchedEffect
        if(busy) return@LaunchedEffect
        val observed=revision
        val stamp=generation
        try {
            val result=MobsterSession.authenticated("GET","/community/profiles/"+id,expectedId=account)
            if(MobsterSession.accountId.value==account && MobsterSession.sessionGeneration.value==stamp && observed==revision)
                nativeRelationship=if(result.optString("relationshipState")=="requested") "requested" else if(result.getBoolean("following")) "following" else "none"
        } catch(cancelled:CancellationException) { throw cancelled }
        catch(_:Exception) { /* Never invent a following state. */ }
    }
    LaunchedEffect(owner,target,generation) {
        MobsterSocialOutbox.acknowledgements.collect { ack ->
            if(ack.owner==owner && ack.generation==MobsterSession.sessionGeneration.value &&
                ack.route=="/me/follow" && ack.target==target.nativeId)
                revision++
        }
    }
    val requested=target.nativeId!=null && nativeRelationship=="requested"
    val following=if(target.nativeId!=null) nativeRelationship=="following" else
        external.owner==owner && external.entries.any { it.key==target.externalKey }
    val ready=owner==null || (if(target.nativeId!=null) nativeRelationship!=null else external.owner==owner)
    val subscribe=platform.contains("youtube",true)
    TextButton(enabled=ready && !busy, colors=ButtonDefaults.textButtonColors(contentColor=tint),onClick={
        val account=owner
        if(account==null) {
            Toast.makeText(context,"Sign in to Mobster to follow creators.",Toast.LENGTH_SHORT).show()
        } else {
            val next=!following && !requested
            val stamp=generation
            busy=true
            scope.launch {
                try {
                    if(target.nativeId!=null) {
                        val result=MobsterSocialOutbox.submit(account,"/me/follow",
                            JSONObject().put("targetId",target.nativeId).put("following",next))
                        if(MobsterSession.accountId.value==account && MobsterSession.sessionGeneration.value==stamp) when(result) {
                            is MobsterSocialOutbox.Submission.Committed -> nativeRelationship=if(result.response.optString("relationshipState")=="requested") "requested" else if(result.response.getBoolean("following")) "following" else "none"
                            MobsterSocialOutbox.Submission.Queued -> Toast.makeText(context,"Follow change queued.",Toast.LENGTH_SHORT).show()
                        }
                    } else {
                        MobsterExternalSubscriptions.change(account,requireNotNull(target.externalKey),name,next)
                    }
                } catch(cancelled:CancellationException) { throw cancelled }
                catch(_:Exception) {
                    if(MobsterSession.accountId.value==account)
                        Toast.makeText(context,"Could not update subscription.",Toast.LENGTH_SHORT).show()
                } finally {
                    busy=false
                    revision++
                }
            }
        }
    }) {
        Text(when {
            busy -> "…"
            requested -> "Requested"
            following && subscribe -> "Subscribed"
            following -> "Following"
            subscribe -> "Subscribe"
            else -> "Follow"
        },maxLines=1)
    }
}
