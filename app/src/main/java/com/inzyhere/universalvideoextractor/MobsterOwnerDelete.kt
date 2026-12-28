package com.inzyhere.universalvideoextractor

import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.UUID

internal data class MobsterOwnerDeleteTarget(val id: String, val asset: Boolean) {
    val key get() = if (asset) "assetId" else "postId"
    companion object {
        fun fromReference(owner: String?, creator: String?, reference: String): MobsterOwnerDeleteTarget? {
            if (owner.isNullOrBlank() || owner != creator || !MobsterCommunityMedia.isReference(reference)) return null
            val id = runCatching { UUID.fromString(reference.substringAfterLast('/')).toString() }.getOrNull()
                ?: return null
            return MobsterOwnerDeleteTarget(id, reference == MobsterCommunityMedia.reference(id, true))
        }
    }
}

internal suspend fun deleteMobsterOwnerContent(owner: String, target: MobsterOwnerDeleteTarget) {
    val generation = MobsterSession.sessionGeneration.value
    check(MobsterSession.accountId.value == owner)
    val result = MobsterSession.authenticated("POST","/me/content/delete",
        JSONObject().put(target.key,target.id),expectedId=owner,
        requestGuard = { MobsterSession.sessionGeneration.value == generation })
    check(MobsterSession.accountId.value == owner && MobsterSession.sessionGeneration.value == generation &&
        result.optBoolean("deleted") && result.optString(target.key) == target.id)
}

/** All native owner-delete entry points share confirmation/error/session handling. */
@Composable
internal fun MobsterOwnerDeleteDialog(owner: String, target: MobsterOwnerDeleteTarget,
                                     onDismiss: () -> Unit, onDeleted: () -> Unit) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val navigationCache = LocalMobsterFeedNavigation.current
    var busy by remember(owner,target) { mutableStateOf(false) }
    var error by remember(owner,target) { mutableStateOf("") }
    AlertDialog(onDismissRequest = { if (!busy) onDismiss() },
        title = { Text(if (target.asset) "Delete media?" else "Delete post?") },
        text = { Text(error.ifBlank {
            if (target.asset) "This removes your media from Mobster and any posts that require it. Stored files are retained for storage cleanup."
            else "This removes your post and its attached media from Mobster. Independently published uploads remain."
        }) },
        confirmButton = { TextButton(enabled = !busy, onClick = {
            busy = true
            error = ""
            scope.launch {
                try {
                    val generation=MobsterSession.sessionGeneration.value
                    deleteMobsterOwnerContent(owner,target)
                    // Remove persisted native copies before refreshing the existing surfaces.
                    // A cache failure after server commit must not look like a failed deletion.
                    listOf("native-home","shorts","shorts-native-lanes","music").forEach {
                        runCatching { navigationCache?.clear(it) }
                    }
                    for (surface in listOf("home","shorts","shorts-images")) {
                        try { MobsterNativeFeedRepository(context,owner,generation,surface).clear() }
                        catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { }
                    }
                    check(MobsterSession.accountId.value == owner && MobsterSession.sessionGeneration.value == generation)
                    MobsterHomePublication.published()
                    onDeleted()
                    onDismiss()
                } catch (cancelled: CancellationException) { throw cancelled }
                catch (failure: Exception) { error = failure.localizedMessage ?: "Could not confirm deletion. Try again." }
                finally { busy = false }
            }
        }) { Text(if (busy) "Deleting…" else "Delete", color = MaterialTheme.colorScheme.error) } },
        dismissButton = { TextButton(enabled = !busy,onClick = onDismiss) { Text("Cancel") } })
}
