package com.inzyhere.universalvideoextractor

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.ImageDecoder
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream
import java.io.File
import android.util.Base64
import org.json.JSONObject
import java.util.UUID

@Composable
internal fun MobsterSignupPhotoPicker(photo: Bitmap?, onPhoto: (Bitmap?) -> Unit, busy: Boolean,
                                     pickLabel: String? = null, showPreviewAndRemove: Boolean = true) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var source by remember { mutableStateOf<Bitmap?>(null) }
    var zoom by remember { mutableFloatStateOf(1f) }
    var x by remember { mutableFloatStateOf(.5f) }
    var y by remember { mutableFloatStateOf(.5f) }
    var error by remember { mutableStateOf("") }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) scope.launch {
            try {
                source = withContext(Dispatchers.IO) {
                    ImageDecoder.decodeBitmap(ImageDecoder.createSource(context.contentResolver, uri)) { decoder, info, _ ->
                        val factor = minOf(1f, 1024f / maxOf(info.size.width, info.size.height))
                        decoder.setTargetSize(maxOf(1, (info.size.width * factor).toInt()), maxOf(1, (info.size.height * factor).toInt()))
                        decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
                    }
                }
                zoom = 1f; x = .5f; y = .5f; error = ""
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { error = "Could not open this image." }
        }
    }
    if (showPreviewAndRemove) photo?.let { Image(it.asImageBitmap(), "Profile photo preview", Modifier.size(96.dp).clip(CircleShape)) }
    TextButton(enabled = !busy, onClick = { picker.launch("image/*") }) {
        Text(pickLabel ?: if (photo == null) "Add profile photo" else "Choose another photo")
    }
    if (showPreviewAndRemove && photo != null) TextButton(enabled = !busy, onClick = { onPhoto(null) }) { Text("Remove photo") }
    if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
    source?.let { image ->
        val preview = remember(image, zoom, x, y) { cropSignupPhoto(image, zoom, x, y) }
        AlertDialog(onDismissRequest = { source = null }, title = { Text("Crop profile photo") }, text = {
            Column {
                Image(preview.asImageBitmap(), "Cropped preview", Modifier.size(128.dp).clip(CircleShape))
                Text("Zoom"); Slider(zoom, { zoom = it }, valueRange = 1f..3f)
                Text("Horizontal position"); Slider(x, { x = it })
                Text("Vertical position"); Slider(y, { y = it })
            }
        }, confirmButton = { TextButton(onClick = { onPhoto(preview); source = null }) { Text("Use photo") } },
            dismissButton = { TextButton(onClick = { source = null }) { Text("Cancel") } })
    }
}

internal fun cropSignupPhoto(source: Bitmap, zoom: Float, x: Float, y: Float): Bitmap {
    val edge = (minOf(source.width, source.height) / zoom.coerceIn(1f, 3f)).toInt().coerceAtLeast(1)
    val left = ((source.width - edge) * x.coerceIn(0f, 1f)).toInt()
    val top = ((source.height - edge) * y.coerceIn(0f, 1f)).toInt()
    return Bitmap.createScaledBitmap(Bitmap.createBitmap(source, left, top, edge, edge), 256, 256, true)
}

private fun signupPhotoFile(context: Context, accountId: String): File {
    val id = UUID.fromString(accountId).toString()
    return File(File(context.noBackupFilesDir, "signup-photo"), "$id.jpg")
}

/** Locally retained draft only. Bitmap encoding discards source EXIF/GPS metadata. */
internal suspend fun retainSignupPhoto(context: Context, accountId: String, photo: Bitmap): Boolean =
    withContext(Dispatchers.IO) {
        runCatching {
            val file = signupPhotoFile(context, accountId)
            file.parentFile?.mkdirs()
            file.outputStream().use { photo.compress(Bitmap.CompressFormat.JPEG, 85, it) }
            true
        }.getOrDefault(false)
    }

internal suspend fun readSignupPhoto(context: Context, accountId: String): Bitmap? =
    withContext(Dispatchers.IO) { runCatching { BitmapFactory.decodeFile(signupPhotoFile(context, accountId).path) }.getOrNull() }

internal suspend fun discardSignupPhoto(context: Context, accountId: String) =
    withContext(Dispatchers.IO) { runCatching { signupPhotoFile(context, accountId).delete() }.getOrDefault(false) }


internal suspend fun signupPhotoPayload(photo: Bitmap): JSONObject = withContext(Dispatchers.Default) {
    for (quality in listOf(85, 75, 65, 50, 35)) {
        val bytes = ByteArrayOutputStream().apply { photo.compress(Bitmap.CompressFormat.JPEG, quality, this) }.toByteArray()
        if (bytes.size <= 45 * 1024) return@withContext JSONObject()
            .put("action", "upload").put("jpeg", Base64.encodeToString(bytes, Base64.NO_WRAP))
    }
    throw IllegalArgumentException("Profile photo too large")
}

internal fun decodeProfilePhotoDraft(value: JSONObject): Bitmap? = runCatching {
    if (value.optString("status") != "private_draft") return null
    val data = Base64.decode(value.getString("jpeg"), Base64.NO_WRAP)
    if (data.size > 32 * 1024) return null
    BitmapFactory.decodeByteArray(data, 0, data.size)
}.getOrNull()
