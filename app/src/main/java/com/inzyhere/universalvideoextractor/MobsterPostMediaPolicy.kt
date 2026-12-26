package com.inzyhere.universalvideoextractor

/** Catalogue/post API contract; do not submit mixed media or duplicate IDs. */
internal object MobsterPostMediaPolicy {
    fun permits(kinds: List<String>): Boolean =
        kinds.size <= 10 && kinds.all { it in setOf("image", "audio", "video") } &&
            (kinds.size <= 1 || kinds.all { it == "image" })

    fun validateSubmission(body: String, kinds: List<String>, ids: List<String>) {
        require(body.length <= 10000 && (body.isNotBlank() || kinds.isNotEmpty()))
        require(permits(kinds) && ids.size == kinds.size && ids.distinct().size == ids.size)
    }
}
