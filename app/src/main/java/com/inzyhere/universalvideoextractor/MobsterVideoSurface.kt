package com.inzyhere.universalvideoextractor

import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.PlayerView
import java.lang.ref.WeakReference
import java.util.WeakHashMap

/** Main-thread only. UI surfaces borrow the service player; none owns its lifecycle. */
@androidx.annotation.OptIn(UnstableApi::class)
internal object MobsterVideoSurface {
    enum class Role { MINI, INLINE, WATCH, RESTRICTED }
    private data class Owner(val view: WeakReference<PlayerView>, val role: Role)
    private val owners = WeakHashMap<Player, Owner>()

    fun attach(view: PlayerView, player: Player?, role: Role) {
        if (player == null) {
            detach(view)
            return
        }
        if (view.player != null && view.player !== player) detach(view)
        val owner = owners[player]
        val previous = owner?.view?.get()?.takeIf { it.player === player }
        if (previous === view) {
            owners[player] = Owner(WeakReference(view), role)
            return
        }
        if (previous != null && owner != null && owner.role.ordinal > role.ordinal) return
        // Media3 attaches the new target before clearing the old surface.
        PlayerView.switchTargetView(player, previous, view)
        owners[player] = Owner(WeakReference(view), role)
    }

    fun detach(view: PlayerView) {
        val player = view.player ?: return
        if (owners[player]?.view?.get() === view) owners.remove(player)
        // A stale view has already been cleared by switchTargetView.
        view.player = null
    }
}
