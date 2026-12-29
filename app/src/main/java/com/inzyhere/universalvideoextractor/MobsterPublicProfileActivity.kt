package com.inzyhere.universalvideoextractor

import android.app.Activity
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

internal fun openMobsterPublicProfile(context: Context, owner: String, target: String) {
    if (MobsterSession.accountId.value != owner) return
    val id = mobsterProfileId(target) ?: return
    if (mobsterIsOwnProfile(owner, id)) {
        // Return to the canonical Me destination, never stack a read-only self profile.
        MobsterOwnProfileNavigation.request(owner, MobsterSession.sessionGeneration.value)
        context.startActivity(Intent(context, MainActivity::class.java)
            .putExtra(MainActivity.EXTRA_OPEN_TAB, 5)
            .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP or
                (if (context is Activity) 0 else Intent.FLAG_ACTIVITY_NEW_TASK)))
        return
    }
    context.startActivity(Intent(context, MobsterPublicProfileActivity::class.java)
        .putExtra(MobsterPublicProfileActivity.EXTRA_OWNER, owner)
        .putExtra(MobsterPublicProfileActivity.EXTRA_TARGET, id)
        .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or (if (context is Activity) 0 else Intent.FLAG_ACTIVITY_NEW_TASK)))
}

/** One non-exported visitor route. Opening another profile from this route
 * reuses the host, keeps a bounded Back stack and restores per-profile scroll state.
 * No profile mutation endpoint or private screen is reachable here. */
internal class MobsterPublicProfileActivity : ComponentActivity() {
    private var viewer by mutableStateOf<String?>(null)
    private var targets by mutableStateOf<List<String>>(emptyList())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        viewer = intent.getStringExtra(EXTRA_OWNER)
        val target = mobsterProfileId(intent.getStringExtra(EXTRA_TARGET))
        if (viewer == null || target == null || MobsterSession.accountId.value != viewer) {
            finish()
            return
        }
        if (mobsterIsOwnProfile(viewer, target)) {
            openMobsterPublicProfile(this, requireNotNull(viewer), target)
            finish()
            return
        }
        targets = savedInstanceState?.takeIf { it.getString(STATE_VIEWER) == viewer }
            ?.getStringArrayList(STATE_TARGETS)?.mapNotNull(::mobsterProfileId)?.filterNot { mobsterIsOwnProfile(viewer, it) }?.distinct()?.takeLast(MOBSTER_PROFILE_STACK_LIMIT)?.takeIf { it.isNotEmpty() }
            ?: listOf(target)
        setContent {
            MobsterAppTheme {
                val activeOwner by MobsterSession.accountId.collectAsState()
                val owner = viewer
                val selected = targets.lastOrNull()
                LaunchedEffect(activeOwner, owner) {
                    if (activeOwner != owner) finish()
                }
                if (owner != null && activeOwner == owner && selected != null) {
                    val states = key(owner) { rememberSaveableStateHolder() }
                    var lastTargets by remember(owner) { mutableStateOf(targets) }
                    LaunchedEffect(targets) {
                        (lastTargets - targets.toSet()).forEach(states::removeState)
                        lastTargets = targets
                    }
                    val back: () -> Unit = {
                        if (targets.size > 1) {
                            states.removeState(selected)
                            targets = targets.dropLast(1)
                        } else finish()
                    }
                    BackHandler(onBack = back)
                    states.SaveableStateProvider(selected) {
                        Box(Modifier.fillMaxSize().systemBarsPadding()) {
                            MobsterNativePublicProfile(owner, selected, onBack = back)
                            MobsterSocialHost(owner)
                        }
                    }
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        val target = mobsterProfileId(intent.getStringExtra(EXTRA_TARGET)) ?: return
        if (intent.getStringExtra(EXTRA_OWNER) != viewer || MobsterSession.accountId.value != viewer) {
            finish()
            return
        }
        if (mobsterIsOwnProfile(viewer, target)) {
            openMobsterPublicProfile(this, requireNotNull(viewer), target)
            finish()
            return
        }
        if (target != targets.lastOrNull()) {
            targets = mobsterProfilePush(targets, target)
        }
        setIntent(intent)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        outState.putString(STATE_VIEWER, viewer)
        outState.putStringArrayList(STATE_TARGETS, ArrayList(targets))
        super.onSaveInstanceState(outState)
    }

    companion object {
        const val EXTRA_OWNER = "mobster.profile.viewer"
        const val EXTRA_TARGET = "mobster.profile.target"
        private const val STATE_TARGETS = "mobster.profile.backstack"
        private const val STATE_VIEWER = "mobster.profile.saved.viewer"
    }
}
