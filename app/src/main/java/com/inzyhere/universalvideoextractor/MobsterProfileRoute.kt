package com.inzyhere.universalvideoextractor

import java.util.UUID
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

internal const val MOBSTER_PROFILE_STACK_LIMIT = 12

internal fun mobsterProfileId(value: String?): String? =
    value?.takeIf { it.length == 36 }?.let { runCatching { UUID.fromString(it).toString() }.getOrNull() }

/** Pure route policy: the same identity is never stacked twice; Back is bounded. */
internal fun mobsterProfilePush(previous: List<String>, target: String): List<String> {
    val id = mobsterProfileId(target) ?: return previous
    if (previous.lastOrNull() == id) return previous
    return (previous.filterNot { it == id } + id).takeLast(MOBSTER_PROFILE_STACK_LIMIT)
}


/** In-app identity navigation, not an exported intent privilege. */
internal fun mobsterIsOwnProfile(owner: String?, target: String?): Boolean =
    mobsterProfileId(owner)?.let { it == mobsterProfileId(target) } ?: false

internal object MobsterOwnProfileNavigation {
    data class Request(val owner: String, val generation: Long, val id: String = UUID.randomUUID().toString())
    private val pending = MutableStateFlow<Request?>(null)
    val requests = pending.asStateFlow()
    fun request(owner: String, generation: Long) { pending.value = Request(owner, generation) }
    fun consume(request: Request, owner: String, generation: Long): Boolean =
        request.owner == owner && request.generation == generation && pending.compareAndSet(request, null)
}
