package com.inzyhere.universalvideoextractor

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import kotlinx.coroutines.CancellationException
import java.util.UUID

@OptIn(ExperimentalMaterial3Api::class)
class SharedPostActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val uri = intent.data
        val id = runCatching { UUID.fromString(uri?.lastPathSegment).toString() }.getOrNull()
        if (uri?.scheme != "mobster" || uri.host != "post" || id == null) {
            finish()
            return
        }
        setContent {
            MobsterAppTheme {
                val owner by MobsterSession.accountId.collectAsState()
                val user = owner
                val noticeOwner = intent.getStringExtra("notice_owner")
                var comments by androidx.compose.runtime.saveable.rememberSaveable { mutableStateOf(intent.getBooleanExtra("notice_comments",false)) }
                if (noticeOwner != null && user != noticeOwner) {
                    LaunchedEffect(user) { finish() }
                    return@MobsterAppTheme
                }
                var item by remember(user) { mutableStateOf<NativePost?>(null) }
                var failed by remember(user) { mutableStateOf(false) }
                var discussionOnly by remember(user) { mutableStateOf(false) }
                var revision by remember { mutableIntStateOf(0) }
                LaunchedEffect(user, revision) {
                    failed = false
                    discussionOnly=false
                    if (user != null) try {
                        item = NativePost(MobsterSession.authenticated("GET", "/community/posts/$id", expectedId = user))
                    } catch (e: CancellationException) { throw e }
                    catch (_: Exception) {
                        if (comments && noticeOwner==user) try {
                            MobsterSession.authenticated("GET","/community/comments?postId=$id&limit=1",expectedId=user)
                            discussionOnly=true
                        } catch(e:CancellationException){throw e}
                          catch(_:Exception){failed=true}
                        else failed=true
                    }
                }
                if (comments && user != null && item != null && !failed && !discussionOnly) {
                    ModalBottomSheet(onDismissRequest = { comments=false },
                        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded=true)) {
                        MobsterNativeCommentScreen(user,id,focusCommentId=mobsterProfileId(intent.getStringExtra("notice_comment_id"))) { comments=false }
                    }
                }
                if(discussionOnly && user!=null) {
                    Surface(Modifier.fillMaxSize().systemBarsPadding()) {
                        MobsterNativeCommentScreen(user,id,focusCommentId=mobsterProfileId(intent.getStringExtra("notice_comment_id"))) { finish() }
                    }
                    return@MobsterAppTheme
                }
                Surface(Modifier.fillMaxSize()) {
                    Column(Modifier.systemBarsPadding().verticalScroll(rememberScrollState())) {
                        MobsterV3SocialHeader("", onBack = { finish() }, close = true)
                        when {
                            user == null -> TextButton(onClick = {
                                startActivity(android.content.Intent(this@SharedPostActivity, MobsterAuthenticationActivity::class.java))
                            }) { Text("Sign in to view post") }
                            failed -> TextButton(onClick = { revision++ }) { Text("Post unavailable · Retry") }
                            item != null -> NativePostCard(user, item!!, socialLayout = true) { finish() }
                            else -> LinearProgressIndicator(Modifier.fillMaxWidth())
                        }
                    }
                }
            }
        }
    }
}
