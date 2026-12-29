package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.ui.Modifier

internal fun openMobsterHashtag(context:Context,owner:String,tag:String) {
    if(MobsterSession.accountId.value!=owner)return
    val canonical=MobsterSocialText.tag(tag) ?: return
    context.startActivity(Intent(context,MobsterHashtagActivity::class.java)
        .putExtra("owner",owner).putExtra("tag",canonical).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP))
}

/** Reuse the native community content host, with a bounded topic Back stack. */
internal class MobsterHashtagActivity:ComponentActivity() {
    private var owner:String?=null
    private var tags by mutableStateOf<List<String>>(emptyList())
    override fun onCreate(savedInstanceState:Bundle?) {
        super.onCreate(savedInstanceState)
        owner=intent.getStringExtra("owner")
        val initial=MobsterSocialText.tag(intent.getStringExtra("tag").orEmpty())
        if(initial==null || owner==null || owner!=MobsterSession.accountId.value){finish();return}
        tags=savedInstanceState?.takeIf{it.getString("owner")==owner}?.getStringArrayList("tags")
            ?.mapNotNull(MobsterSocialText::tag)?.takeLast(10)?.takeIf{it.isNotEmpty()} ?: listOf(initial)
        setContent {
            MobsterAppTheme {
                val active by MobsterSession.accountId.collectAsState()
                val viewer=owner
                LaunchedEffect(active){if(active!=viewer)finish()}
                val tag=tags.lastOrNull()
                if(viewer!=null && active==viewer && tag!=null) {
                    val state=rememberSaveableStateHolder()
                    var previous by remember{mutableStateOf(tags)}
                    LaunchedEffect(tags){
                        (previous-tags.toSet()).forEach(state::removeState)
                        previous=tags
                    }
                    val back:()->Unit={if(tags.size>1)tags=tags.dropLast(1) else finish()}
                    BackHandler(onBack=back)
                    state.SaveableStateProvider(tag) {
                        Box(Modifier.fillMaxSize().systemBarsPadding()){
                            MobsterNativeCommunityScreen(viewer,back,hashtag=tag)
                        }
                    }
                }
            }
        }
    }
    override fun onNewIntent(intent:Intent){
        super.onNewIntent(intent)
        val next=MobsterSocialText.tag(intent.getStringExtra("tag").orEmpty()) ?: return
        if(intent.getStringExtra("owner")!=owner || MobsterSession.accountId.value!=owner){finish();return}
        tags=(tags.filterNot{it==next}+next).takeLast(10)
    }
    override fun onSaveInstanceState(outState:Bundle) {
        outState.putString("owner",owner);outState.putStringArrayList("tags",ArrayList(tags))
        super.onSaveInstanceState(outState)
    }
}
