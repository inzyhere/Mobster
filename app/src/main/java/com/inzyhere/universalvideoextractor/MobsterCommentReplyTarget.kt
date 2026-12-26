package com.inzyhere.universalvideoextractor

import java.util.UUID

/** Replies remain in a one-level thread. Targeting an existing reply keeps its
 * root parent, and persists a readable author mention in the submitted body. */
internal data class MobsterCommentReplyTarget private constructor(
    val commentId: String,
    val rootId: String,
    val authorLabel: String,
    val mention: String
) {
    val childId: String? get() = commentId.takeIf { it != rootId }

    fun body(draft: String): String {
        val text = draft.trim()
        if (childId == null || mention.isBlank()) return text
        if (text == mention || text.startsWith("$mention ", ignoreCase = true)) return text
        return if (text.isBlank()) mention else "$mention $text"
    }

    companion object {
        private fun id(raw: String?) = raw?.let {
            runCatching { UUID.fromString(it).toString().takeIf { canonical -> canonical == it } }.getOrNull()
        }

        fun select(commentId: String?, parentId: String?, state: String,
                   username: String?, authorName: String?, openRootId: String?): MobsterCommentReplyTarget? {
            if (state != "approved") return null
            val comment = id(commentId) ?: return null
            val root = if (parentId == null) comment else id(parentId) ?: return null
            if (parentId != null && (root == comment || id(openRootId) != root)) return null
            val handle = username?.takeIf { it.matches(Regex("[a-zA-Z0-9_]{3,32}")) }?.let { "@$it" }
            val label = handle ?: authorName.orEmpty().filterNot(Char::isISOControl).trim().take(100)
                .ifBlank { "Mobster member" }
            return MobsterCommentReplyTarget(comment, root, label, handle ?: "Reply to $label:")
        }
    }
}
