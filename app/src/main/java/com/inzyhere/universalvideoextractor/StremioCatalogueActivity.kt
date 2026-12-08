package com.inzyhere.universalvideoextractor

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent

/** Full-screen Movies & Series destination opened from the global Search categories. */
class StremioCatalogueActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MobsterAppTheme {
                StremioCatalogueScreen(
                    onBack = { finish() },
                    initialType = intent.getStringExtra(EXTRA_CONTENT_TYPE).orEmpty(),
                    initialQuery = intent.getStringExtra(EXTRA_QUERY).orEmpty()
                )
            }
        }
    }

    companion object {
        const val EXTRA_CONTENT_TYPE = "com.inzyhere.mobster.CATALOGUE_CONTENT_TYPE"
        const val EXTRA_QUERY = "com.inzyhere.mobster.CATALOGUE_QUERY"

        fun createIntent(context: android.content.Context, type: String, query: String): Intent =
            Intent(context, StremioCatalogueActivity::class.java).apply {
                putExtra(EXTRA_CONTENT_TYPE, type)
                putExtra(EXTRA_QUERY, query)
            }
    }
}
