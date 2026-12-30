package com.inzyhere.universalvideoextractor

import java.util.UUID

internal data class NativePushEnvelope(val notificationId:String,val bindingId:String,val schema:String=SCHEMA) {
    val moderation get()=schema==MODERATION_SCHEMA
    val statusUpdate get()=schema==STATUS_SCHEMA
    val seenKey get()=when{moderation->"moderation:"+notificationId;statusUpdate->"status:"+notificationId;else->notificationId}
    companion object {
        const val SCHEMA="mobster.native.activity.v1"
        const val MODERATION_SCHEMA="mobster.native.moderation.v1"
        const val STATUS_SCHEMA="mobster.native.status.v1"
        const val ACTION=BuildConfig.APPLICATION_ID + ".NATIVE_NOTIFICATION"
        private fun valid(value:String?):String? {
            if(value==null || value.length!=36) return null
            return runCatching { UUID.fromString(value).toString() }.getOrNull()?.takeIf { it==value }
        }
        fun parse(data:Map<String,String>):NativePushEnvelope? {
            if(data.keys!=setOf("schema","notificationId","bindingId")) return null
            val schema=data["schema"]?.takeIf{it in setOf(SCHEMA,MODERATION_SCHEMA,STATUS_SCHEMA)}?:return null
            return NativePushEnvelope(valid(data["notificationId"]) ?: return null,
                valid(data["bindingId"]) ?: return null,schema)
        }
    }
}
