@file:androidx.annotation.OptIn(markerClass = [androidx.media3.common.util.UnstableApi::class])
package com.inzyhere.universalvideoextractor

import android.graphics.BitmapFactory
import android.net.Uri
import android.os.SystemClock
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.*
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.*
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import androidx.media3.common.*
import androidx.media3.datasource.okhttp.OkHttpDataSource
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import androidx.media3.ui.PlayerView
import com.inzyhere.universalvideoextractor.data.local.*
import kotlinx.coroutines.*
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.util.UUID
import kotlin.math.abs

internal fun JSONArray.objects()=List(length()) { getJSONObject(it) }

internal object MobsterSocial {
    var owner by mutableStateOf<String?>(null)
    var generation by mutableLongStateOf(-1L)
    var stories by mutableStateOf(false)
    var upload by mutableStateOf(false)
    var privateAccounts by mutableStateOf(false)
    var messages by mutableStateOf(false)
    var viewer by mutableStateOf<String?>(null)
    var editor by mutableStateOf(false)
    var inbox by mutableStateOf(false)
    var peer by mutableStateOf<String?>(null)
    var reference by mutableStateOf<String?>(null)
    var mention by mutableStateOf(false)
    var mentionSegment by mutableStateOf<String?>(null)
    var viewerSegment by mutableStateOf<String?>(null)
    var creators by mutableStateOf(emptyList<String>())
    var revision by mutableLongStateOf(0L)
    fun chat(account:String?=null,story:String?=null,asMention:Boolean=false) {
        peer=account
        reference=story
        mention=asMention && story!=null
        mentionSegment=null
        inbox=true
    }
    fun openStory(creator:String,segment:String) {
        viewer=creator
        viewerSegment=segment
        inbox=false
        peer=null
        reference=null
        mention=false
    }
    fun reset(account:String?,session:Long) {
        owner=account
        generation=session
        stories=false
        upload=false
        messages=false
        privateAccounts=false
        viewer=null
        viewerSegment=null
        mentionSegment=null
        mention=false
        editor=false
        inbox=false
        creators=emptyList()
        peer=null
        reference=null
    }
}

@Composable
internal fun MobsterSocialHost(owner:String?) {
    val generation by MobsterSession.sessionGeneration.collectAsState()
    val context=LocalContext.current
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    LaunchedEffect(owner,generation) {
        if(MobsterSocial.owner!=owner || MobsterSocial.generation!=generation) MobsterSocial.reset(owner,generation)
        try {
            val store=MobsterMetadataDatabase.get(context).stories()
            if(owner==null) store.clear() else store.prune(owner,System.currentTimeMillis()-30_000)
        } catch(e:CancellationException) { throw e } catch(_:Exception) { /* derived cache only */ }
    }
    LaunchedEffect(owner,generation,lifecycle) {
        if(owner==null || !lifecycle.isAtLeast(Lifecycle.State.RESUMED)) return@LaunchedEffect
        while(isActive) {
            try {
                val result=MobsterSession.authenticated("GET","/me/social-capabilities",expectedId=owner)
                ensureActive()
                if(MobsterSocial.owner!=owner || MobsterSession.sessionGeneration.value!=generation) return@LaunchedEffect
                MobsterSocial.stories=result.optBoolean("stories")
                MobsterSocial.upload=result.optBoolean("storyUpload")
                MobsterSocial.privateAccounts=result.optBoolean("privateAccounts")
                MobsterSocial.messages=result.optBoolean("messages")
                if(!MobsterSocial.stories) MobsterSocial.viewer=null
                if(!MobsterSocial.upload) MobsterSocial.editor=false
                if(!MobsterSocial.messages) { MobsterSocial.inbox=false; MobsterSocial.mentionSegment=null }
            } catch(e:CancellationException) { throw e } catch(_:Exception) { /* transient errors do not destroy drafts */ }
            delay(60_000)
        }
    }
    if(owner==null || owner!=MobsterSocial.owner || !lifecycle.isAtLeast(Lifecycle.State.RESUMED)) return
    key(owner,generation) {
        if(MobsterSocial.editor || MobsterSocial.viewer!=null || MobsterSocial.inbox || MobsterSocial.mentionSegment!=null) {
            val close:()->Unit={
                when {
                    MobsterSocial.inbox -> { MobsterSocial.inbox=false; MobsterSocial.peer=null; MobsterSocial.reference=null; MobsterSocial.mention=false }
                    MobsterSocial.mentionSegment!=null -> MobsterSocial.mentionSegment=null
                    MobsterSocial.editor -> MobsterSocial.editor=false
                    else -> { MobsterSocial.viewer=null; MobsterSocial.viewerSegment=null; MobsterSocial.revision++ }
                }
            }
            Dialog(onDismissRequest=close,properties=DialogProperties(usePlatformDefaultWidth=false,
                securePolicy=androidx.compose.ui.window.SecureFlagPolicy.SecureOn)) {
                Surface(Modifier.fillMaxSize()) {
                    Box(Modifier.fillMaxSize().safeDrawingPadding()) {
                        when {
                            MobsterSocial.inbox -> MobsterMessageInbox(owner,close)
                            MobsterSocial.mentionSegment!=null -> MobsterNativeAccountSearch(owner,close,onSelectAccount={ target ->
                                MobsterSocial.mentionSegment?.let { MobsterSocial.chat(target,it,asMention=true) }
                            })
                            MobsterSocial.editor -> MobsterStoryEditor(owner,close)
                            else -> MobsterSocial.viewer?.let { creator ->
                                key(creator) { StoryViewer(owner,creator,close) }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
internal fun StoryTray(owner:String) {
    val context=LocalContext.current
    val publication by MobsterHomePublication.revision.collectAsState()
    val revision=MobsterRealtimeRevision(owner,"content","relationships","profile")
    val state by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    var rows by remember(owner){ mutableStateOf(emptyList<JSONObject>()) }
    var failed by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(true) }
    val jobs by MobsterBackgroundUploads.revision.collectAsState()
    val pending=remember(owner,jobs){ MobsterBackgroundUploads.items(context,owner)
        .firstOrNull{ it.item.kind=="story" && it.state !in setOf("cancelled","published") } }
    LaunchedEffect(owner,state,publication,revision,MobsterSocial.revision) {
        if(!state.isAtLeast(Lifecycle.State.RESUMED)) return@LaunchedEffect
        val dao=MobsterMetadataDatabase.get(context).stories()
        try {
            dao.prune(owner,System.currentTimeMillis()-30_000)
            if(rows.isEmpty()) dao.read(owner)?.let {
                rows=JSONArray(it.entries).objects().filter { entry -> Instant.parse(entry.getString("expiresAt"))>Instant.now() }
            }
        } catch(e:CancellationException) { throw e } catch(_:Exception) { /* stale metadata is never required */ }
        while(isActive) {
            try {
                val result=MobsterSession.authenticated("GET","/stories/tray?limit=50",expectedId=owner)
                val data=result.getJSONArray("items")
                rows=data.objects()
                MobsterSocial.creators=rows.map { it.getString("creatorId") }
                try { dao.save(StoryTraySnapshot(owner,data.toString(),System.currentTimeMillis())) }
                catch(e:CancellationException) { throw e } catch(_:Exception) { /* successful network results remain visible */ }
                failed=false
            } catch(e:CancellationException){ throw e }
            catch(_:Exception) { failed=true; rows=emptyList() }
            busy=false
            val expiry=rows.minOfOrNull { Instant.parse(it.getString("expiresAt")).toEpochMilli() }?:Long.MAX_VALUE
            delay((expiry-System.currentTimeMillis()).coerceIn(1000,60000))
        }
    }
    LazyRow(Modifier.fillMaxWidth(),contentPadding=PaddingValues(horizontal=16.dp),
        horizontalArrangement=Arrangement.spacedBy(12.dp),verticalAlignment=Alignment.CenterVertically) {
        val mine=rows.firstOrNull { it.getString("creatorId")==owner }
        val ordered=listOfNotNull(mine?:if(MobsterSocial.upload) JSONObject().put("creatorId",owner) else null)+
            rows.filter { it.getString("creatorId")!=owner }
        items(ordered,key={it.getString("creatorId")}) { row ->
            val creator=row.getString("creatorId")
            val self=owner==creator
            val name=if(self) "Your Story" else row.optString("username")
            val unread=row.optBoolean("unread")
            Column(Modifier.width(76.dp).clickable {
                if(self && mine==null) MobsterSocial.editor=true else { MobsterSocial.viewerSegment=null; MobsterSocial.viewer=creator }
            }.semantics(mergeDescendants=true){ stateDescription=if(unread) "Unseen Story" else if(row.has("count")) "Seen" else "Add Story" },
                horizontalAlignment=Alignment.CenterHorizontally) {
                Box(Modifier.size(70.dp).border(2.dp,if(unread) Color(0xFFE5092A)
                    else MaterialTheme.colorScheme.outlineVariant,CircleShape),contentAlignment=Alignment.Center) {
                    MobsterProfileAvatar(owner,row.optString("avatarAssetId").takeUnless { it.isBlank() || it=="null" },60.dp)
                    if(self && pending!=null) CircularProgressIndicator(progress={pending.percent/100f},Modifier.fillMaxSize())
                    if(self && mine==null) Icon(Icons.Outlined.Add,"Add Story",Modifier.align(Alignment.BottomEnd)
                        .background(MaterialTheme.colorScheme.surface,CircleShape))
                }
                Text(if(self && pending?.state=="failed") "Upload failed" else name,
                    style=MaterialTheme.typography.bodySmall,maxLines=1)
            }
        }
        if(failed) item { TextButton(onClick={MobsterSocial.revision++}){Text("Retry Stories")} }
        else if(busy) item { CircularProgressIndicator(Modifier.size(24.dp)) }
    }
}

@Composable
internal fun MobsterStoryEditor(owner:String,close:()->Unit) {
    val context=LocalContext.current
    val scope=rememberCoroutineScope()
    var encoded by rememberSaveable(owner){mutableStateOf("[]")}
    var edits by rememberSaveable(owner){mutableStateOf("{}")}
    var page by rememberSaveable(owner){mutableIntStateOf(0)}
    val attachments=remember(encoded){JSONArray(encoded).objects().map(PostAttachment::decode)}
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var followers by rememberSaveable(owner) { mutableStateOf(false) }
    var locked by remember { mutableStateOf(false) }
    var ready by remember { mutableStateOf(!MobsterSocial.privateAccounts) }
    val operation=rememberSaveable(owner){UUID.randomUUID().toString()}
    LaunchedEffect(owner) {
        if(MobsterSocial.privateAccounts) try {
            locked=MobsterSession.authenticated("GET","/me/privacy",expectedId=owner).getString("accountMode")=="private"
            if(locked) followers=true
            ready=true
        } catch(e:CancellationException){throw e} catch(_:Exception){error="Unable to verify audience. Reopen Story."}
    }
    fun change(list:List<PostAttachment>) { encoded=JSONArray(list.map{it.encode()}).toString() }
    val picker=rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(10)) { uris ->
        if(uris.isNotEmpty()) scope.launch {
            busy=true
            try {
                val all=attachments.toMutableList()
                for(uri in uris.distinct()) {
                    if(all.any { it.file?.uri==uri }) continue
                    require(all.size<10)
                    val file=MobsterNativeUpload.inspect(context,uri,1_073_741_824L)
                    require(file.mime.startsWith("image/") || file.mime.startsWith("video/"))
                    all+=PostAttachment.local(file)
                }
                change(all)
                error=""
            } catch(e:CancellationException){throw e} catch(_:Exception){error="Choose up to 10 supported photos or videos."}
            finally {busy=false}
        }
    }
    fun choose()=picker.launch(PickVisualMediaRequest.Builder().setOrderedSelection(true).build())
    Column(Modifier.fillMaxSize().imePadding()) {
        CreationHeader("Your Story",close,close=true,enabled=!busy)
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal=16.dp),
            verticalArrangement=Arrangement.spacedBy(8.dp)) {
            if(attachments.isNotEmpty()) {
                PostSelectionPreview(owner,attachments,true,!busy,{},::change,onPage={page=it})
                val selected=attachments[page.coerceIn(attachments.indices)]
                val edit=JSONObject(edits).optJSONObject(selected.key)?:JSONObject()
                fun update(k:String,v:Any) { edits=JSONObject(edits).put(selected.key,edit.put(k,v)).toString() }
                MobsterEntityOutlinedField(edit.optString("caption"),{ update("caption",it) },owner=owner,maxLength=500,
                    label={Text("Caption")},modifier=Modifier.fillMaxWidth())
                OutlinedTextField(edit.optString("altText"),{ if(it.length<=500) update("altText",it) },
                    label={Text("Description for screen readers")},modifier=Modifier.fillMaxWidth())
                Row(verticalAlignment=Alignment.CenterVertically) {
                    Checkbox(edit.optBoolean("portrait"),{update("portrait",it)})
                    Text("Center crop to 9:16")
                }
                if(selected.kind=="video") {
                    Row(horizontalArrangement=Arrangement.spacedBy(8.dp)) {
                        listOf("from" to "Start (sec)","seconds" to "Length (1–60 sec)").forEach { (field,label) ->
                            OutlinedTextField(edit.optString(field),{if(it.isEmpty() || it.toIntOrNull() in
                                (if(field=="from") 0..3600 else 1..60)) update(field,it)},
                                label={Text(label)},singleLine=true,modifier=Modifier.weight(1f))
                        }
                    }
                }
            }
            if(attachments.size<10) OutlinedButton(onClick=::choose,enabled=!busy) {Text("Choose photos and videos")}
            Row(verticalAlignment=Alignment.CenterVertically) {
                Checkbox(followers,{followers=it},enabled=ready && !locked && !busy)
                Text(if(followers) "Followers only" else "All signed-in users")
            }
            Text("Disappears after 24 hours. Videos are trimmed to 60 seconds.",style=MaterialTheme.typography.bodySmall)
            if(error.isNotBlank()) Text(error,color=MaterialTheme.colorScheme.error)
        }
        Button(modifier=Modifier.padding(16.dp).fillMaxWidth(),enabled=ready && attachments.isNotEmpty() && !busy,
            onClick={scope.launch {
                busy=true
                try {
                    val payload=MobsterBackgroundPost.payload("",attachments,true)
                        .put("audience",if(followers)"followers" else "signed_in").put("edits",JSONObject(edits))
                    MobsterBackgroundUploads.enqueue(context,owner,listOf(MobsterBackgroundUploads.Item(owner,operation,
                        "Your Story","story",payload)))
                    close()
                } catch(e:CancellationException){throw e} catch(_:Exception){error="Could not queue Story. Reselect your files."}
                finally{busy=false}
            }}) {Text(if(busy)"Preparing…" else "Publish Story")}
    }
}

private val storyHttp=OkHttpClient.Builder().followRedirects(false).followSslRedirects(false).cache(null).build()

@Composable
private fun StoryViewer(owner:String,creator:String,close:()->Unit) {
    var sequence by remember {mutableStateOf(emptyList<JSONObject>())}
    var retry by remember {mutableIntStateOf(0)}
    var position by rememberSaveable {mutableIntStateOf(-1)}
    var error by remember {mutableStateOf(false)}
    var muted by rememberSaveable {mutableStateOf(true)}
    val revision=MobsterRealtimeRevision(owner,"content","relationships","profile")
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val visible=lifecycle.isAtLeast(Lifecycle.State.RESUMED)
    LaunchedEffect(visible,retry,revision) {
        if(!visible) return@LaunchedEffect
        error=false
        try {
            val page=MobsterSession.authenticated("GET","/stories/creators/$creator",expectedId=owner)
            val rows=page.getJSONArray("items").objects()
            if(rows.isEmpty()) {close();return@LaunchedEffect}
            val requested=MobsterSocial.viewerSegment
            val current=requested ?: sequence.getOrNull(position)?.optString("segmentId")
            MobsterSocial.viewerSegment=null
            val found=rows.indexOfFirst { it.getString("segmentId")==current }
            if(requested!=null && found<0) { close();return@LaunchedEffect }
            position=if(found>=0) found else if(position<0) rows.indexOfFirst{!it.optBoolean("seen")}.coerceAtLeast(0)
                else position.coerceIn(rows.indices)
            sequence=rows
        } catch(e:CancellationException){throw e} catch(_:Exception){error=true}
    }
    fun nextCreator(by:Int) {
        val entries=MobsterSocial.creators
        val i=entries.indexOf(creator)
        if(i<0 || i+by !in entries.indices) close() else { MobsterSocial.viewerSegment=null; MobsterSocial.viewer=entries[i+by] }
    }
    fun advance(by:Int) {
        if(position+by in sequence.indices) position+=by else nextCreator(by)
    }
    val row=sequence.getOrNull(position)
    if(row==null || error || !visible) {
        Box(Modifier.fillMaxSize(),contentAlignment=Alignment.Center) {
            if(error) TextButton(onClick={retry++}){Text("Story unavailable · Retry")} else CircularProgressIndicator()
            IconButton(onClick=close,modifier=Modifier.align(Alignment.TopEnd)){Icon(Icons.Outlined.Close,"Close")}
        }
        return
    }
    val id=UUID.fromString(row.getString("segmentId")).toString()
    key(id,retry) {
        val context=LocalContext.current
        val talkBack=remember { (context.getSystemService(android.content.Context.ACCESSIBILITY_SERVICE)
            as android.view.accessibility.AccessibilityManager).isTouchExplorationEnabled }
        val scope=rememberCoroutineScope()
        var hold by remember {mutableStateOf(false)}
        var paused by remember {mutableStateOf(talkBack)}
        var progress by remember {mutableFloatStateOf(0f)}
        var ready by remember {mutableStateOf(false)}
        var panel by remember {mutableStateOf<String?>(null)}
        var owners by remember {mutableStateOf(emptyList<JSONObject>())}
        val playing=!paused && !hold && panel==null
        val video=row.getString("mimeType")=="video/mp4"
        val path="/stories/segments/$id"
        val url=BuildConfig.MOBSTER_ACCOUNT_API_URL.trimEnd('/')+"/v1$path/media"
        var token by remember {mutableStateOf<String?>(null)}
        val currentGeneration by MobsterSession.sessionGeneration.collectAsState()
        val accountGeneration=remember(owner,id) { currentGeneration }
        LaunchedEffect(currentGeneration) { if(currentGeneration!=accountGeneration) close() }
        var image by remember {mutableStateOf<android.graphics.Bitmap?>(null)}
        LaunchedEffect(id) {
            try {
                val access=MobsterSession.realtimeToken(owner)
                token=access
                if(!video) {
                    image=withContext(Dispatchers.IO) {
                        val request=Request.Builder().url(url).header("Authorization","Bearer $access").build()
                        storyHttp.newCall(request).execute().use { response ->
                            check(response.isSuccessful && response.body?.contentLength() in 1L..10_485_760L)
                            requireNotNull(BitmapFactory.decodeStream(response.body!!.byteStream()))
                        }
                    }
                    ready=true
                }
            } catch(e:CancellationException){throw e} catch(_:Exception){error=true}
        }
        LaunchedEffect(id,ready) {
            if(!ready) return@LaunchedEffect
            delay(1000)
            try {
                MobsterSession.authenticated("POST","$path/view",JSONObject(),owner)
                while(isActive) {
                    val left=Instant.parse(row.getString("expiresAt")).toEpochMilli()-System.currentTimeMillis()
                    if(left<=0) {close();break}
                    delay(minOf(left,15000L))
                    MobsterSession.authenticated("GET",path,expectedId=owner)
                }
            } catch(e:CancellationException){throw e} catch(_:Exception){close()}
        }
        LaunchedEffect(ready,playing) {
            if(ready && playing && !video) {
                val start=SystemClock.elapsedRealtime()-progress*5000L
                while(progress<1f) {
                    delay(40)
                    progress=((SystemClock.elapsedRealtime()-start)/5000f).coerceIn(0f,1f)
                }
                advance(1)
            }
        }
        Box(Modifier.fillMaxSize().background(Color.Black),contentAlignment=Alignment.Center) {
            image?.let { Image(it.asImageBitmap(),row.optString("altText"),Modifier.fillMaxSize()) }
            val access=token
            if(video && access!=null) ForegroundMedia("story:$owner:$id",onLost=close) { player ->
                DisposableEffect(player) {
                    val client=storyHttp.newBuilder().addInterceptor { chain ->
                        if(chain.request().url.toString()!=url || MobsterSession.accountId.value!=owner ||
                            MobsterSession.sessionGeneration.value!=accountGeneration)
                            throw java.io.IOException("Story access ended")
                        // Preserve playback across an ordinary refresh, not across logout/account changes.
                        val current=try { runBlocking { MobsterSession.realtimeToken(owner) } }
                        catch(e:Exception) { throw java.io.IOException("Story authentication unavailable",e) }
                        if(MobsterSession.sessionGeneration.value!=accountGeneration)
                            throw java.io.IOException("Story session changed")
                        val first=chain.proceed(chain.request().newBuilder().header("Authorization","Bearer $current").build())
                        if(first.code!=401) first else {
                            first.close()
                            val renewed=try { runBlocking { MobsterSession.realtimeToken(owner,current) } }
                            catch(e:Exception) { throw java.io.IOException("Story authentication unavailable",e) }
                            if(MobsterSession.sessionGeneration.value!=accountGeneration)
                                throw java.io.IOException("Story session changed")
                            chain.proceed(chain.request().newBuilder().header("Authorization","Bearer $renewed").build())
                        }
                    }.build()
                    val listener=object:Player.Listener {
                        override fun onPlayerError(errorEvent:PlaybackException){error=true}
                        override fun onPlaybackStateChanged(state:Int) {
                            ready=state==Player.STATE_READY
                            if(state==Player.STATE_ENDED) advance(1)
                        }
                    }
                    player.addListener(listener)
                    player.volume=if(muted)0f else 1f
                    player.setMediaSource(ProgressiveMediaSource.Factory(OkHttpDataSource.Factory(client))
                        .createMediaSource(MediaItem.fromUri(url)))
                    player.prepare()
                    onDispose { player.removeListener(listener) }
                }
                LaunchedEffect(playing,muted,player) {
                    player.volume=if(muted)0f else 1f
                    player.playWhenReady=playing
                    while(isActive) {progress=(player.currentPosition.toFloat()/row.getLong("durationMs")).coerceIn(0f,1f);delay(80)}
                }
                AndroidView(factory={PlayerView(it).apply{ useController=false }},update={it.player=player},
                    onRelease={it.player=null},modifier=Modifier.fillMaxSize())
            }
            if(!ready) CircularProgressIndicator()
            Box(Modifier.fillMaxSize().semantics {
                contentDescription="Story ${position+1} of ${sequence.size}"
                customActions=listOf(CustomAccessibilityAction("Previous"){advance(-1);true},
                    CustomAccessibilityAction("Next"){advance(1);true})
            }.pointerInput(id) {
                detectTapGestures(onPress={ hold=true;try{tryAwaitRelease()}finally{hold=false} },
                    onTap={advance(if(it.x<size.width*.35f)-1 else 1)})
            }.pointerInput(id){
                var dx=0f
                var dy=0f
                detectDragGestures(onDragStart={dx=0f;dy=0f;hold=true},
                    onDragCancel={hold=false},onDragEnd={
                        hold=false
                        when {
                            dy>size.height*.14f && dy>abs(dx) -> close()
                            abs(dx)>size.width*.2f -> nextCreator(if(dx<0)1 else -1)
                        }
                    }) { change,offset->change.consume();dx+=offset.x;dy+=offset.y }
            })
            Column(Modifier.align(Alignment.TopCenter).background(Color.Black.copy(.55f)).padding(8.dp)) {
                Row(horizontalArrangement=Arrangement.spacedBy(3.dp)) {
                    repeat(sequence.size) { i ->
                        LinearProgressIndicator(progress={if(i<position)1f else if(i==position)progress else 0f},
                            modifier=Modifier.weight(1f).height(3.dp),color=Color.White,trackColor=Color.Gray)
                    }
                }
                Row(verticalAlignment=Alignment.CenterVertically) {
                    Text(row.getString("username"),Modifier.weight(1f),color=Color.White,style=MaterialTheme.typography.titleMedium)
                    IconButton(onClick={paused=!paused}){Icon(if(paused) Icons.Outlined.PlayArrow else Icons.Outlined.Pause,
                        if(paused)"Resume" else "Pause",tint=Color.White)}
                    if(video) IconButton(onClick={muted=!muted}){Icon(if(muted)Icons.Outlined.VolumeOff else Icons.Outlined.VolumeUp,
                        if(muted)"Unmute" else "Mute",tint=Color.White)}
                    IconButton(onClick=close){Icon(Icons.Outlined.Close,"Close Story",tint=Color.White)}
                }
            }
            Column(Modifier.align(Alignment.BottomCenter).background(Color.Black.copy(.62f)).padding(12.dp)) {
                if(row.optString("caption").isNotBlank()) MobsterEntityText(row.getString("caption"),owner=owner,color=Color.White)
                Row(Modifier.fillMaxWidth(),verticalAlignment=Alignment.CenterVertically) {
                    if(owner==creator) {
                        TextButton(onClick={panel="views";scope.launch {
                            try { owners=MobsterSession.authenticated("GET","$path/views",expectedId=owner)
                                .getJSONArray("items").objects() } catch(e:CancellationException){throw e}
                            catch(_:Exception){panel="failed"}
                        }}) {Text("Views",color=Color.White)}
                        if(MobsterSocial.upload) TextButton(onClick={MobsterSocial.editor=true}){Text("Add",color=Color.White)}
                        if(MobsterSocial.messages) TextButton(onClick={MobsterSocial.mentionSegment=id}){Text("Mention",color=Color.White)}
                        TextButton(onClick={panel="delete"}){Text("Delete",color=Color.White)}
                    } else {
                        if(MobsterSocial.messages) TextButton(onClick={MobsterSocial.chat(creator,id)}){Text("Reply privately",color=Color.White)}
                        TextButton(onClick={panel="report"}){Text("Report",color=Color.White)}
                    }
                }
            }
        }
        panel?.let { action ->
            AlertDialog(onDismissRequest={panel=null},title={Text(when(action) {
                "delete"->"Delete this Story?"
                "report"->"Report this Story?"
                "views"->"Views · ${owners.firstOrNull()?.optInt("total")?:0}"
                else->"Could not complete this action"
            })},text={if(action=="views") Column(Modifier.verticalScroll(rememberScrollState())) {
                owners.forEach { Text(it.optString("username"),Modifier.padding(8.dp)) }
            }},confirmButton={TextButton(onClick={
                if(action=="views" || action=="failed") panel=null else scope.launch {
                    try {
                        if(action=="delete") MobsterSession.authenticated("DELETE",path,expectedId=owner)
                        else MobsterSession.authenticated("POST","$path/report",JSONObject().put("reason","other"),owner)
                        close()
                    } catch(e:CancellationException){throw e} catch(_:Exception){panel="failed"}
                }
            }){Text(when(action){"delete"->"Delete";"report"->"Report";else->"Done"})}})
        }
    }
}
