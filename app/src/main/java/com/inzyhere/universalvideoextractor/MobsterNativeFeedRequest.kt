package com.inzyhere.universalvideoextractor

/** Only native Home/Shorts cards resolve media grants at display/play time. */
internal fun nativeMetadataFeedRequest(method: String, path: String): Boolean {
    if (method != "GET" || path.substringBefore('?') != "/feed") return false
    val surface = path.substringAfter('?', "").split('&')
        .filter { it.substringBefore('=') == "surface" }.singleOrNull()
        ?.substringAfter('=', "")
    return surface == "home" || surface == "shorts"
}

/** Provider continuation is a bounded in-memory navigation hint, not a disk record. */
internal object MobsterWarmFeedContinuation {
    fun bounded(raw:String):String =
        if(raw.length<=65536 && runCatching { org.json.JSONObject(raw) }.isSuccess) raw else "{}"
}
