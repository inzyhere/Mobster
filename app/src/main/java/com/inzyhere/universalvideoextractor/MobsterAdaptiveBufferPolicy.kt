package com.inzyhere.universalvideoextractor

/** The active controller is the sole writer after player construction. */
internal data class MobsterAdaptiveBufferPolicy(
    val minMs: Int,
    val maxMs: Int,
    val startupMs: Int,
    val rebufferMs: Int,
    val targetBytes: Int,
    val prioritizeTimeOverSize: Boolean
) {
    companion object {
        fun select(
            live: Boolean,
            highMemoryPressure: Boolean,
            mediumMemoryPressure: Boolean,
            unstableDelivery: Boolean,
            fastStableDelivery: Boolean
        ): MobsterAdaptiveBufferPolicy {
            val minimum = when {
                live && highMemoryPressure -> 1_000
                live && unstableDelivery -> 2_500
                live && fastStableDelivery -> 1_000
                live -> 1_800
                highMemoryPressure -> 2_000
                unstableDelivery -> 6_000
                fastStableDelivery -> 2_500
                else -> 3_500
            }
            val maximum = when {
                live && highMemoryPressure -> 4_000
                live && unstableDelivery -> 8_000
                live && fastStableDelivery -> 6_000
                live -> 6_500
                highMemoryPressure -> 9_000
                unstableDelivery -> 24_000
                fastStableDelivery -> 16_000
                else -> 20_000
            }
            val startup = when {
                live && fastStableDelivery -> 250
                live -> 350
                fastStableDelivery -> 350
                else -> 500
            }
            val recovery = when {
                live && unstableDelivery -> 1_200
                live -> 700
                unstableDelivery -> 1_500
                else -> 1_000
            }
            val bytes = when {
                highMemoryPressure -> 4
                mediumMemoryPressure -> 7
                else -> 12
            } * 1024 * 1024
            return MobsterAdaptiveBufferPolicy(minimum, maximum, startup, recovery,
                bytes, !highMemoryPressure)
        }
    }
}
