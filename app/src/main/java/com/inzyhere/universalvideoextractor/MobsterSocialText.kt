package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.net.URI
import java.text.Normalizer
import java.util.Locale

internal enum class SocialTextKind { HASHTAG, MENTION, URL }
internal data class SocialTextEntity(val kind: SocialTextKind, val start: Int, val end: Int, val target: String)
internal data class SocialTextDraft(val kind: SocialTextKind, val start: Int, val end: Int, val prefix: String)

/** Plain text only. URL ranges win over hashtags/handles, including invalid URLs.
 * Android String offsets are UTF-16, the same as Compose AnnotatedString/selection. */
internal object MobsterSocialText {
    private val urlCandidate = Regex("""(?i)(?:[a-z][a-z0-9+.-]*://|www\.)[^\s<>"\p{Cc}\p{Cf}]+""")
    private val entities = Regex("""(?<![\p{L}\p{N}\p{M}_#@.])[#＃]([\p{L}\p{N}\p{M}_]{1,64})(?![\p{L}\p{N}\p{M}_])|(?<![\p{L}\p{N}\p{M}_@.])@([A-Za-z0-9_]{3,32})(?![\p{L}\p{N}\p{M}_]|\.[\p{L}\p{N}])""")
    private val partial = Regex("""(?<![\p{L}\p{N}\p{M}_#@.])([#＃@])([\p{L}\p{N}\p{M}_]*)$""")
    private val domain = Regex("""(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?""")
    private val hashtag = Regex("""[\p{L}\p{N}\p{M}_]+""")
    private val username = Regex("[a-z0-9_]{3,32}")
    fun tag(raw: String): String? {
        if (raw.length > 256) return null
        val value = Normalizer.normalize(raw,Normalizer.Form.NFKC).removePrefix("#").lowercase(Locale.ROOT)
        return value.takeIf { it.codePointCount(0,it.length) in 1..64 && hashtag.matches(it) &&
            it.codePoints().anyMatch { point -> Character.isLetterOrDigit(point) } }
    }
    fun handle(raw: String): String? = raw.removePrefix("@").lowercase(Locale.ROOT)
        .takeIf { username.matches(it) && !it.startsWith("m_") }

    /** Reject credentials, private/local hosts, unsupported schemes and hidden controls.
     * No network or DNS resolution; external navigation is always user-confirmed. */
    fun publicUrl(raw: String): String? {
        if (raw.length !in 1..2048 || raw.any { it.isWhitespace() || it == '\\' ||
              Character.isISOControl(it) || Character.getType(it)==Character.FORMAT.toInt() }) return null
        val candidate = if(raw.startsWith("www.",true)) "https://$raw" else raw
        val uri = runCatching { URI(candidate) }.getOrNull() ?: return null
        val host = uri.host?.lowercase(Locale.ROOT) ?: return null
        if (uri.scheme?.lowercase(Locale.ROOT) !in setOf("http","https") ||
            uri.rawUserInfo!=null || !domain.matches(host) ||
            host.substringAfterLast('.') in setOf("local","localhost","internal","test","invalid") ||
            uri.port !in -1..65535 || uri.port==0) return null
        return uri.toASCIIString()
    }
    private fun trimUrl(value:String):String {
        var end=value.length
        while(end>0) {
            val last=value[end-1]
            val body=value.substring(0,end)
            val trim=last in ".,!?;:'" || (last==')' && body.count{it==')'}>body.count{it=='('}) ||
                (last==']' && body.count{it==']'}>body.count{it=='['}) ||
                (last=='}' && body.count{it=='}'}>body.count{it=='{'})
            if(!trim)break
            end--
        }
        return value.substring(0,end)
    }
    fun parse(text:String):List<SocialTextEntity> {
        val urls=urlCandidate.findAll(text).toList()
        val result=mutableListOf<SocialTextEntity>()
        for(match in urls) {
            val visible=trimUrl(match.value)
            publicUrl(visible)?.let { result+=SocialTextEntity(SocialTextKind.URL,match.range.first,match.range.first+visible.length,it) }
        }
        for(match in entities.findAll(text)) {
            if(urls.any { match.range.first<=it.range.last && match.range.last>=it.range.first }) continue
            val token=match.value
            val kind=if(token.startsWith("#") || token.startsWith("＃")) SocialTextKind.HASHTAG else SocialTextKind.MENTION
            val normalized=if(kind==SocialTextKind.HASHTAG) tag(token) else handle(token)
            normalized?.let { result+=SocialTextEntity(kind,match.range.first,match.range.last+1,it) }
        }
        return result.sortedBy { it.start }.take(100)
    }
    fun activeDraft(text:String,cursor:Int):SocialTextDraft? {
        if(cursor !in 0..text.length) return null
        val match=partial.find(text.substring(0,cursor)) ?: return null
        if(match.range.last+1!=cursor)return null
        val start=match.range.first
        if(urlCandidate.findAll(text).any { start in it.range || cursor in it.range }) return null
        val kind=if(match.groupValues[1]!="@")SocialTextKind.HASHTAG else SocialTextKind.MENTION
        val prefix=match.groupValues[2]
        if(kind==SocialTextKind.MENTION && (prefix.length>32 || !prefix.matches(Regex("[A-Za-z0-9_]*")) || prefix.startsWith("m_",true)))return null
        if(kind==SocialTextKind.HASHTAG && prefix.codePointCount(0,prefix.length)>64)return null
        var end=cursor
        while(end<text.length) {
            val cp=text.codePointAt(end)
            if(!(cp==95 || Character.isLetterOrDigit(cp) || Character.getType(cp) in
                    setOf(Character.NON_SPACING_MARK.toInt(), Character.COMBINING_SPACING_MARK.toInt(), Character.ENCLOSING_MARK.toInt())))break
            end+=Character.charCount(cp)
        }
        return SocialTextDraft(kind,start,end,prefix)
    }
    fun replace(value:TextFieldValue, draft:SocialTextDraft, target:String, maxLength:Int):TextFieldValue {
        val normalized=if(draft.kind==SocialTextKind.MENTION) handle(target) else tag(target)
        if(normalized==null || draft.start !in 0..draft.end || draft.end>value.text.length)return value
        val token=(if(draft.kind==SocialTextKind.MENTION)"@" else "#")+normalized
        val suffix=value.text.substring(draft.end)
        val separator=if(suffix.firstOrNull()?.isWhitespace()==true)"" else " "
        val output=value.text.substring(0,draft.start)+token+separator+suffix
        if(output.length>maxLength)return value
        return TextFieldValue(output,TextRange(draft.start+token.length+separator.length))
    }
}

private fun openSignIn(context:Context) {
    context.startActivity(Intent(context,MobsterAuthenticationActivity::class.java))
}

internal suspend fun resolveMobsterMention(owner:String,handle:String):String? {
    val exact=MobsterSocialText.handle(handle) ?: return null
    val result=MobsterSession.authenticated("POST","/community/accounts/search",
        JSONObject().put("query",exact),expectedId=owner).optJSONArray("items") ?: return null
    for (i in 0 until result.length()) {
        val row=result.getJSONObject(i)
        if(row.optString("username")==exact) return mobsterProfileId(row.optString("accountId"))
    }
    return null
}

private fun internalPostLink(raw:String):String? {
    val uri=runCatching{URI(raw)}.getOrNull() ?: return null
    val apiHost=runCatching{URI(BuildConfig.MOBSTER_ACCOUNT_API_URL).host}.getOrNull()
    if(uri.scheme!="https" || uri.host !in setOf("mobster.online","www.mobster.online",apiHost)
       || uri.port !in setOf(-1,443) || uri.rawQuery!=null || uri.rawFragment!=null) return null
    return Regex("^/post/([0-9a-fA-F-]{36})$").matchEntire(uri.path ?: "")?.groupValues?.get(1)?.let(::mobsterProfileId)
}

/** One render path for all native social text; never a WebView or extra player. */
@Composable
internal fun MobsterEntityText(text:String, modifier:Modifier=Modifier,
    owner:String?=null, color:Color=Color.Unspecified,
    style:TextStyle=LocalTextStyle.current, fontWeight:FontWeight?=null,
    maxLines:Int=Int.MAX_VALUE, overflow:TextOverflow=TextOverflow.Clip,
    allowMentions:Boolean=true, allowUrls:Boolean=true) {
    val context=LocalContext.current
    val signedIn by MobsterSession.accountId.collectAsState()
    val viewer=owner ?: signedIn
    val scope=rememberCoroutineScope()
    var external by remember(text,viewer) { mutableStateOf<String?>(null) }
    var resolving by remember(text,viewer) { mutableStateOf(false) }
    val parts=remember(text){MobsterSocialText.parse(text)}
    val accent=if(color==Color.White)Color(0xffb4dbff) else MaterialTheme.colorScheme.primary
    val annotated=buildAnnotatedString {
        append(text)
        parts.filter{ (it.kind!=SocialTextKind.MENTION || allowMentions) && (it.kind!=SocialTextKind.URL || allowUrls) }.forEach { entity ->
            addLink(LinkAnnotation.Clickable(tag=entity.kind.name+":"+entity.start,
                styles=TextLinkStyles(style=SpanStyle(color=accent,textDecoration=TextDecoration.Underline)),
                linkInteractionListener=LinkInteractionListener {
                    when(entity.kind) {
                        SocialTextKind.URL -> {
                            val native=internalPostLink(entity.target)
                            if(native!=null) {
                                if(viewer==null)openSignIn(context)
                                else if(MobsterSession.accountId.value==viewer) context.startActivity(
                                    Intent(context,SharedPostActivity::class.java)
                                    .setData(Uri.parse("mobster://post/$native")).putExtra("notice_owner",viewer))
                            } else external=entity.target
                        }
                        SocialTextKind.HASHTAG -> {
                            if(viewer==null)openSignIn(context) else openMobsterHashtag(context,viewer,entity.target)
                        }
                        SocialTextKind.MENTION -> {
                            if(viewer==null)openSignIn(context)
                            else if(!resolving && MobsterSession.accountId.value==viewer) {
                                resolving=true
                                scope.launch {
                                    try {
                                        val exact=resolveMobsterMention(viewer,entity.target)
                                        if(MobsterSession.accountId.value==viewer) {
                                            if(exact!=null)openMobsterPublicProfile(context,viewer,exact)
                                            else Toast.makeText(context,"Account unavailable",Toast.LENGTH_SHORT).show()
                                        }
                                    } catch(e:CancellationException){throw e}
                                      catch(_:Exception){Toast.makeText(context,"Could not open account",Toast.LENGTH_SHORT).show()}
                                    finally {resolving=false}
                                }
                            }
                        }
                    }
                }),entity.start,entity.end)
        }
    }
    Text(annotated,modifier=modifier,color=color,style=style,fontWeight=fontWeight,maxLines=maxLines,overflow=overflow)
    external?.let { url ->
        val host=runCatching{URI(url).host}.getOrNull().orEmpty()
        AlertDialog(onDismissRequest={external=null},title={Text("Open external link?")},
            text={Text(host+"\n"+url)},
            dismissButton={Row {
                TextButton(onClick={external=null}){Text("Cancel")}
                TextButton(onClick={
                    context.getSystemService(android.content.ClipboardManager::class.java)
                        ?.setPrimaryClip(android.content.ClipData.newPlainText("Link",url))
                    external=null
                }){Text("Copy")}
            }},
            confirmButton={TextButton(onClick={
                external=null
                MobsterSocialText.publicUrl(url)?.let { validated ->
                    runCatching { context.startActivity(Intent.createChooser(
                        Intent(Intent.ACTION_VIEW,Uri.parse(validated)).addCategory(Intent.CATEGORY_BROWSABLE),"Open link")) }
                       .onFailure {Toast.makeText(context,"No browser available",Toast.LENGTH_SHORT).show()}
                }
            }){Text("Open link")}})
    }
}

@Composable
private fun EntitySuggestions(owner:String?,value:TextFieldValue,enabled:Boolean,onChoose:(SocialTextDraft,String)->Unit) {
    val signedIn by MobsterSession.accountId.collectAsState()
    val viewer=owner ?: signedIn
    val active=remember(value){if(value.selection.collapsed)MobsterSocialText.activeDraft(value.text,value.selection.end) else null}
    var rows by remember(viewer,active) { mutableStateOf<List<Pair<String,String>>>(emptyList()) }
    LaunchedEffect(viewer,active,enabled) {
        val request=active ?: return@LaunchedEffect
        if(!enabled || viewer==null || MobsterSession.accountId.value!=viewer) return@LaunchedEffect
        val prefix=request.prefix
        if(prefix.length < (if(request.kind==SocialTextKind.MENTION) 3 else 2)) return@LaunchedEffect
        delay(350)
        try {
            val result=if(request.kind==SocialTextKind.MENTION)
                MobsterSession.authenticated("POST","/community/accounts/search",JSONObject().put("query",prefix),expectedId=viewer)
                else MobsterSession.authenticated("GET","/community/posts?tagPrefix="+Uri.encode(prefix),expectedId=viewer)
            if(MobsterSession.accountId.value!=viewer)return@LaunchedEffect
            val items=result.optJSONArray("items") ?: return@LaunchedEffect
            rows=List(items.length().coerceAtMost(5)){i ->
                val item=items.getJSONObject(i)
                if(request.kind==SocialTextKind.MENTION)
                    item.optString("username") to item.optString("displayName")
                else item.optString("tag") to ""
            }.filter { (id,_) -> id.isNotBlank() }
        } catch(e:CancellationException){throw e} catch(_:Exception){rows=emptyList()}
    }
    val request=active ?: return
    if(!enabled || viewer==null)return
    val options=if(request.kind==SocialTextKind.HASHTAG)
        (listOfNotNull(MobsterSocialText.tag(request.prefix)?.let {it to ""})+rows).distinctBy{it.first}.take(5)
        else rows
    if(options.isNotEmpty()) Column(Modifier.fillMaxWidth()) {
        options.forEach { (target,label) ->
            TextButton(onClick={onChoose(request,target)},modifier=Modifier.fillMaxWidth()) {
                Text((if(request.kind==SocialTextKind.MENTION)"@" else "#")+target+
                    if(label.isBlank()||label==target)"" else " · "+label,maxLines=1,overflow=TextOverflow.Ellipsis)
            }
        }
    }
}

@Composable
internal fun MobsterEntityBasicField(value:String,onValueChange:(String)->Unit,
    owner:String?=null,modifier:Modifier=Modifier,enabled:Boolean=true,minLines:Int=1,maxLines:Int=Int.MAX_VALUE,
    maxLength:Int=10000,textStyle:TextStyle=LocalTextStyle.current,
    cursorBrush:Brush=SolidColor(MaterialTheme.colorScheme.primary),
    keyboardOptions:KeyboardOptions=KeyboardOptions.Default,keyboardActions:KeyboardActions=KeyboardActions.Default,
    decorationBox:@Composable (@Composable ()->Unit)->Unit={it()}) {
    var editing by remember { mutableStateOf(TextFieldValue(value,TextRange(value.length))) }
    val shown=if(editing.text==value) editing else TextFieldValue(value,TextRange(value.length))
    fun change(next:TextFieldValue) { if(next.text.length<=maxLength){editing=next;onValueChange(next.text)} }
    Column(modifier) {
        BasicTextField(shown,::change,modifier=Modifier.fillMaxWidth(),enabled=enabled,
            minLines=minLines,maxLines=maxLines,textStyle=textStyle,cursorBrush=cursorBrush,
            keyboardOptions=keyboardOptions,keyboardActions=keyboardActions,decorationBox=decorationBox)
        EntitySuggestions(owner,shown,enabled){draft,target->change(MobsterSocialText.replace(shown,draft,target,maxLength))}
    }
}

@Composable
internal fun MobsterEntityOutlinedField(value:String,onValueChange:(String)->Unit,owner:String?=null,
    modifier:Modifier=Modifier,enabled:Boolean=true,maxLength:Int=10000,maxLines:Int=6,singleLine:Boolean=false,
    isError:Boolean=false,label:(@Composable ()->Unit)?=null,placeholder:(@Composable ()->Unit)?=null,
    shape:androidx.compose.ui.graphics.Shape=OutlinedTextFieldDefaults.shape) {
    var editing by remember {mutableStateOf(TextFieldValue(value,TextRange(value.length)))}
    val shown=if(editing.text==value)editing else TextFieldValue(value,TextRange(value.length))
    fun change(next:TextFieldValue){if(next.text.length<=maxLength){editing=next;onValueChange(next.text)}}
    Column(modifier) {
        OutlinedTextField(shown,::change,modifier=Modifier.fillMaxWidth(),enabled=enabled,
            maxLines=maxLines,singleLine=singleLine,isError=isError,label=label,placeholder=placeholder,shape=shape)
        EntitySuggestions(owner,shown,enabled){draft,target->change(MobsterSocialText.replace(shown,draft,target,maxLength))}
    }
}

@Composable
internal fun MobsterMentionPreferences(owner:String) {
    val scope=rememberCoroutineScope()
    var policy by remember(owner){mutableStateOf<String?>(null)}
    var busy by remember(owner){mutableStateOf(false)}
    var error by remember(owner){mutableStateOf(false)}
    var retry by remember(owner){mutableIntStateOf(0)}
    LaunchedEffect(owner,retry){
        try{policy=MobsterSession.authenticated("GET","/me/mention-policy",expectedId=owner).getString("policy");error=false}
        catch(e:CancellationException){throw e}catch(_:Exception){error=true}
    }
    Text("Who can mention you",style=MaterialTheme.typography.titleMedium,modifier=Modifier.padding(16.dp))
    if(error)TextButton(onClick={retry++}){Text("Couldn't load · Retry")}
    policy?.let { selected ->
        listOf("everyone" to "Everyone","following" to "People you follow","none" to "No one").forEach { (key,label) ->
            ListItem(headlineContent={Text(label)},trailingContent={
                RadioButton(selected==key,onClick={
                    if(!busy && selected!=key) {
                        busy=true
                        scope.launch {
                            try {policy=MobsterSession.authenticated("POST","/me/mention-policy",
                                JSONObject().put("policy",key),expectedId=owner).getString("policy");error=false}
                            catch(e:CancellationException){throw e}catch(_:Exception){error=true}
                            finally{busy=false}
                        }
                    }
                },enabled=!busy)
            })
        }
    }
}


@Composable
internal fun MobsterEntityFilledField(value:String,onValueChange:(String)->Unit,owner:String?=null,
    modifier:Modifier=Modifier,enabled:Boolean=true,maxLength:Int=500,minLines:Int=1,maxLines:Int=5,
    colors:TextFieldColors=TextFieldDefaults.colors(),label:@Composable ()->Unit) {
    var editing by remember {mutableStateOf(TextFieldValue(value,TextRange(value.length)))}
    val shown=if(editing.text==value)editing else TextFieldValue(value,TextRange(value.length))
    fun change(next:TextFieldValue){if(next.text.length<=maxLength){editing=next;onValueChange(next.text)}}
    Column(modifier) {
        TextField(shown,::change,modifier=Modifier.fillMaxWidth(),enabled=enabled,minLines=minLines,maxLines=maxLines,
            colors=colors,label=label)
        EntitySuggestions(owner,shown,enabled){draft,target->change(MobsterSocialText.replace(shown,draft,target,maxLength))}
    }
}
