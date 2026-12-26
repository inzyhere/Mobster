package com.inzyhere.universalvideoextractor

import java.util.UUID

internal const val MOBSTER_PROFILE_STACK_LIMIT = 12

internal fun mobsterProfileId(value: String?): String? =
    value?.takeIf { it.length == 36 }?.let { runCatching { UUID.fromString(it).toString() }.getOrNull() }

/** Pure route policy: the same identity is never stacked twice; Back is bounded. */
internal fun mobsterProfilePush(previous: List<String>, target: String): List<String> {
    val id = mobsterProfileId(target) ?: return previous
    if (previous.lastOrNull() == id) return previous
    return (previous.filterNot { it == id } + id).takeLast(MOBSTER_PROFILE_STACK_LIMIT)
}
