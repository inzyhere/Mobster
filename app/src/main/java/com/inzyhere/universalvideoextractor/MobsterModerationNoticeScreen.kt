package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private fun noticeDate(raw: String):String = runCatching {
    OffsetDateTime.parse(raw).atZoneSameInstant(ZoneId.systemDefault())
        .format(DateTimeFormatter.ofPattern("d MMM yyyy, HH:mm"))
}.getOrElse { runCatching { Instant.parse(raw).atZone(ZoneId.systemDefault()).format(
    DateTimeFormatter.ofPattern("d MMM yyyy, HH:mm")) }.getOrDefault("Date unavailable") }

private fun noticePolicy(code:String) = when(code) {
    "spam" -> "Spam"
    "harassment" -> "Harassment"
    "sexual_content" -> "Sexual content"
    "violence" -> "Violence"
    "rights" -> "Rights and copyright"
    else -> "Other policy"
}
private fun noticeEffect(code:String?) = when(code) {
    "held" -> "Content temporarily held"
    "restored" -> "Content restored"
    "released_not_restored" -> "Hold lifted; content not restored"
    "subject_unavailable" -> "Content unavailable"
    "hold_unchanged" -> "Existing hold remains"
    "already_released" -> "Hold was already released"
    "dismissed" -> "No hold applied"
    else -> "See current account status"
}
private fun appealState(code:String) = when(code) {
    "submitted" -> "Submitted"
    "under_review" -> "Under review"
    "upheld" -> "Original decision upheld"
    "overturned" -> "Appeal accepted"
    "withdrawn" -> "Withdrawn"
    else -> "Status unavailable"
}
private fun resolutionReason(code:String?)=when(code) {
    "policy_upheld" -> "Policy decision upheld"
    "evidence_upheld" -> "Evidence supports the decision"
    "rights_not_confirmed" -> "Rights were not confirmed"
    "mistake_confirmed" -> "Mistake confirmed"
    "insufficient_evidence" -> "Insufficient evidence"
    "rights_confirmed" -> "Rights confirmed"
    "scope_unavailable" -> "Content no longer available for review"
    else -> null
}

@Composable
internal fun MobsterModerationNoticeScreen(owner:String,onBack:()->Unit) {
    val scope=rememberCoroutineScope()
    val generation by MobsterSession.sessionGeneration.collectAsState()
    val signedIn by MobsterSession.accountId.collectAsState()
    fun current() = MobsterSession.accountId.value==owner && MobsterSession.sessionGeneration.value==generation
    var items by remember(owner,generation) { mutableStateOf(emptyList<ModerationNotice>()) }
    var cursor by remember(owner,generation) { mutableStateOf<String?>(null) }
    var busy by remember(owner,generation) { mutableStateOf(true) }
    var loaded by remember(owner,generation) { mutableStateOf(false) }
    var error by remember(owner,generation) { mutableStateOf<String?>(null) }
    var appealFor by remember(owner,generation) { mutableStateOf<ModerationNotice?>(null) }
    var withdrawFor by remember(owner,generation) { mutableStateOf<ModerationNotice?>(null) }

    suspend fun load(next:String?=null) {
        val requestedGeneration=generation
        val guard={ MobsterSession.accountId.value==owner && MobsterSession.sessionGeneration.value==requestedGeneration }
        if (!guard()) return
        val result=MobsterSession.authenticated("GET","/me/moderation/notices?limit=25"+
            (next?.let { "&cursor="+android.net.Uri.encode(it) } ?: ""),expectedId=owner,requestGuard=guard)
        val page=ModerationNotices.page(result)
        if (!guard()) return
        items=if(next==null) page.items else (items+page.items).distinctBy { it.id }
        cursor=page.cursor?.takeUnless { it==next }
        loaded=true
    }
    fun failure(ex:Exception, afterMutation:Boolean=false) {
        if (!current()) return
        if(ex is AccountError && ex.status in setOf(401,403,404)) {
            items=emptyList();cursor=null;loaded=false
            appealFor=null;withdrawFor=null
        }
        error=when {
            afterMutation -> "Update status could not be refreshed. Refresh before taking another action."
            ex is AccountError && ex.status==404 -> "Account status is not available, or this action has changed. Refresh to check."
            ex is AccountError && ex.status in setOf(401,403) -> "Sign in again to view your account status."
            ex is AccountError && ex.status==429 -> "Too many requests. Please try again later."
            else -> "Could not load account status. Refresh and try again."
        }
    }
    fun run(operation:suspend ()->Unit) {
        if(busy || !current()) return
        busy=true;error=null
        scope.launch {
            try { operation() }
            catch(e:CancellationException){ throw e }
            catch(e:Exception){failure(e)}
            finally {busy=false}
        }
    }
    fun mutate(notice:ModerationNotice,action:String,body:JSONObject) = run {
        val expectedGeneration=generation
        val guard={MobsterSession.accountId.value==owner && MobsterSession.sessionGeneration.value==expectedGeneration}
        // Mutation result is authoritative; don't auto-replay on a lost response.
        appealFor=null;withdrawFor=null
        try {
            MobsterSession.authenticated("POST",ModerationNotices.path(notice.id,action),body,
                expectedId=owner,requestGuard=guard)
            if (guard()) load()
        } catch (e:CancellationException) {throw e}
        catch (e:Exception) {
            if(guard()) {
                // A response error can occur after server commit. Hide stale actions
                // until a fresh list establishes the current revision.
                items=emptyList();cursor=null;loaded=false
                failure(e,afterMutation=true)
            }
        }
    }
    LaunchedEffect(owner,generation) {
        try { busy=true;load() }
        catch(e:CancellationException){throw e}
        catch(e:Exception){failure(e)}
        finally {busy=false}
    }

    Column(Modifier.fillMaxSize().imePadding().padding(horizontal=MobsterSpacing.md)) {
        MobsterV3SocialHeader("Account status",onBack, trailing={
            TextButton(enabled=!busy && signedIn==owner,onClick={run { load() }}) {Text("Refresh")}
        })
        if(signedIn!=owner) {
            Text("Sign in to view your account status.",Modifier.padding(16.dp))
            return@Column
        }
        Text("Your notices are private to your account. Authorized reviewers may review an appeal.",style=MaterialTheme.typography.bodySmall,
            color=MaterialTheme.colorScheme.onSurfaceVariant,modifier=Modifier.padding(vertical=8.dp))
        if(busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        error?.let { Text(it,color=MaterialTheme.colorScheme.error,modifier=Modifier.padding(vertical=8.dp)) }
        if(loaded && items.isEmpty() && error==null) Text("No moderation notices.",Modifier.padding(16.dp))
        LazyColumn(Modifier.weight(1f),verticalArrangement=Arrangement.spacedBy(12.dp)) {
            items(items,key={it.id}) { notice ->
                Column(Modifier.fillMaxWidth().padding(vertical=10.dp),verticalArrangement=Arrangement.spacedBy(5.dp)) {
                    Text(noticeEffect(notice.effect),style=MaterialTheme.typography.titleMedium)
                    Text("${if(notice.subjectKind=="comment") "Comment" else "Content"} · ${noticePolicy(notice.policy)}",
                        style=MaterialTheme.typography.bodyMedium)
                    Text("Reference: "+notice.subjectId.take(8),style=MaterialTheme.typography.bodySmall)
                    Text(noticeDate(notice.createdAt)+(if(notice.read) "" else " · Unread"),
                        color=MaterialTheme.colorScheme.onSurfaceVariant,style=MaterialTheme.typography.bodySmall)
                    notice.appeal?.let { a ->
                        Text("Appeal: ${appealState(a.state)}",style=MaterialTheme.typography.bodyMedium)
                        resolutionReason(a.resolutionReason)?.let { Text(it,style=MaterialTheme.typography.bodySmall) }
                        if(a.resolutionAction!=null) Text(noticeEffect(a.resolutionEffect),style=MaterialTheme.typography.bodySmall)
                    }
                    Row(horizontalArrangement=Arrangement.spacedBy(8.dp)) {
                        if(!notice.read) TextButton(enabled=!busy,onClick={mutate(notice,"read",JSONObject())}){ Text("Mark read") }
                        if(notice.canAppeal) Button(enabled=!busy,onClick={appealFor=notice}) {Text("Appeal")}
                        if(notice.appeal?.canWithdraw==true) OutlinedButton(enabled=!busy,onClick={withdrawFor=notice}){Text("Withdraw appeal")}
                    }
                    HorizontalDivider()
                }
            }
            if(cursor!=null) item {
                TextButton(enabled=!busy,onClick={val next=cursor;run { if(next!=null) load(next) }}){Text("Load earlier notices")}
            }
        }
        if(signedIn==owner) {
            appealFor?.let { notice ->
                key(notice.id) {
                    AppealNoticeDialog(onDismiss={appealFor=null},onSubmit={reason,statement ->
                        mutate(notice,"appeal",ModerationNotices.appealBody(reason,statement))
                    })
                }
            }
            withdrawFor?.let { notice ->
                AlertDialog(onDismissRequest={withdrawFor=null},
                    title={Text("Withdraw this appeal?")},
                    text={Text("Your appeal will close. Withdrawal does not lift the current hold.")},
                    dismissButton={TextButton(onClick={withdrawFor=null}){Text("Cancel")}},
                    confirmButton={TextButton(enabled=!busy,onClick={
                        notice.appeal?.let { mutate(notice,"withdraw",ModerationNotices.withdrawBody(it.revision)) }
                    }){Text("Withdraw")}})
            }
        }
    }
}

@Composable
private fun AppealNoticeDialog(onDismiss:()->Unit,onSubmit:(String,String)->Unit) {
    var reason by remember {mutableStateOf("mistake")}
    var statement by remember {mutableStateOf("")}
    val reasons=listOf("mistake" to "Mistake", "context" to "Missing context", "rights" to "Rights or permission", "other" to "Other")
    AlertDialog(onDismissRequest=onDismiss,title={Text("Submit appeal")},
        text={
            Column(Modifier.verticalScroll(rememberScrollState()),verticalArrangement=Arrangement.spacedBy(4.dp)) {
                Text("Explain why this decision should be reviewed. Do not share passwords, contact details or other sensitive information.")
                reasons.forEach { (key,label) ->
                    Row(verticalAlignment=androidx.compose.ui.Alignment.CenterVertically) {
                        RadioButton(selected=reason==key,onClick={reason=key});Text(label)
                    }
                }
                OutlinedTextField(value=statement,onValueChange={statement=it.take(1000)},
                    label={Text("Your explanation")}, supportingText={Text("${statement.length}/1000")},
                    minLines=2,maxLines=4,modifier=Modifier.fillMaxWidth())
            }
        },dismissButton={TextButton(onClick=onDismiss){Text("Cancel")}},
        confirmButton={TextButton(enabled=statement.isNotBlank(),onClick={onSubmit(reason,statement)}){Text("Submit")}})
}
