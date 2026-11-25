package com.inzyhere.universalvideoextractor

import android.graphics.BitmapFactory
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.google.firebase.auth.FirebaseAuth
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.launch

@Composable
fun MobsterOwnProfileScreen(
    onBack: () -> Unit,
    onEditProfile: () -> Unit,
    onChangeAvatar: () -> Unit,
    avatarBitmap: androidx.compose.ui.graphics.ImageBitmap?
) {
    val context = LocalContext.current
    val uid = FirebaseAuth.getInstance().currentUser?.uid
    var profile by remember(uid) { mutableStateOf<org.json.JSONObject?>(null) }
    var posts by remember(uid) { mutableStateOf<List<MobsterPost>>(emptyList()) }
    var postCount by remember(uid) { mutableStateOf(0L) }
    var followerCount by remember(uid) { mutableStateOf(0L) }
    var followingCount by remember(uid) { mutableStateOf(0L) }
    var nextCursor by remember(uid) { mutableStateOf<String?>(null) }
    var loadingMore by remember(uid) { mutableStateOf(false) }
    var loadMoreFailure by remember(uid) { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    var avatar by remember(uid) { mutableStateOf<androidx.compose.ui.graphics.ImageBitmap?>(null) }
    var loading by remember(uid) { mutableStateOf(true) }
    var failure by remember(uid) { mutableStateOf<String?>(null) }

    BackHandler(onBack = onBack)

    LaunchedEffect(uid) {
        profile = null
        posts = emptyList()
        postCount = 0L
        followerCount = 0L
        followingCount = 0L
        nextCursor = null
        loadingMore = false
        loadMoreFailure = null
        avatar = null
        if (uid == null) {
            loading = false
            failure = "Sign in to view your profile."
            return@LaunchedEffect
        }
        loading = true
        failure = null
        try {
            val loadedProfile = MobsterApi.myProfile(expectedUid = uid)
            if (FirebaseAuth.getInstance().currentUser?.uid != uid) return@LaunchedEffect
            profile = loadedProfile
            val username = loadedProfile.optString("username")
            if (username.isNotBlank()) {
                val postPage = MobsterApi.posts(username, limit = 30, expectedUid = uid)
                posts = postPage.posts
                postCount = postPage.postCount
                followerCount = postPage.followerCount
                followingCount = postPage.followingCount
                nextCursor = postPage.nextCursor
            }
            val photoPath = loadedProfile.optString("photoPath")
            if (photoPath.isNotBlank()) {
                val bytes = withContext(Dispatchers.IO) { MobsterProfilePictureStorage.loadBytes(photoPath) }
                if (FirebaseAuth.getInstance().currentUser?.uid == uid) {
                    val bitmap = withContext(Dispatchers.Default) {
                        BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                    }
                    avatar = bitmap?.asImageBitmap()
                }
            }
        } catch (error: Exception) {
            if (FirebaseAuth.getInstance().currentUser?.uid == uid) {
                failure = error.localizedMessage ?: "Could not load your profile."
            }
        } finally {
            if (FirebaseAuth.getInstance().currentUser?.uid == uid) loading = false
        }
    }

    Column(Modifier.fillMaxSize()) {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.sm, vertical = MobsterSpacing.xs),
            verticalAlignment = Alignment.CenterVertically
        ) {
            IconButton(onClick = onBack) { Icon(Icons.Outlined.ArrowBack, contentDescription = "Back") }
            Text("Profile", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
        }
        if (loading) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
        } else if (failure != null) {
            Box(Modifier.fillMaxSize().padding(24.dp), contentAlignment = Alignment.Center) {
                Text(failure!!, color = MaterialTheme.colorScheme.error)
            }
        } else {
            val data = profile
            Column(Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.sm)) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    Surface(
                        modifier = Modifier.size(88.dp),
                        shape = CircleShape,
                        color = MaterialTheme.colorScheme.surfaceVariant,
                        onClick = onChangeAvatar
                    ) {
                        if (avatarBitmap != null || avatar != null) {
                            Image(avatarBitmap ?: avatar!!, "Profile picture", Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                        } else {
                            Box(contentAlignment = Alignment.Center) {
                                Icon(Icons.Outlined.Person, null, modifier = Modifier.size(40.dp))
                            }
                        }
                    }
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Text(data?.optString("displayName").orEmpty().ifBlank { "Mobster user" },
                            style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                        Text("@"+data?.optString("username").orEmpty(),
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
                Row(
                    Modifier.fillMaxWidth().padding(top = MobsterSpacing.md, bottom = MobsterSpacing.xs),
                    horizontalArrangement = Arrangement.SpaceEvenly
                ) {
                    listOf(
                        postCount to "Posts",
                        followerCount to "Followers",
                        followingCount to "Following"
                    ).forEach { (count, label) ->
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Text(count.toString(), style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.Bold)
                            Text(label, style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
                if (!data?.optString("bio").isNullOrBlank()) {
                    Text(data?.optString("bio").orEmpty(),
                        Modifier.fillMaxWidth().padding(top = MobsterSpacing.sm),
                        style = MaterialTheme.typography.bodyMedium)
                }
                TextButton(onClick = onEditProfile, modifier = Modifier.fillMaxWidth()) {
                    Icon(Icons.Outlined.Edit, contentDescription = null)
                    Text("  Edit profile")
                }
                Text("Posts · $postCount", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.padding(top = MobsterSpacing.sm, bottom = MobsterSpacing.xs))
            }
            if (posts.isEmpty()) {
                Box(Modifier.fillMaxSize().padding(24.dp), contentAlignment = Alignment.Center) {
                    Text("No posts yet. Your posts will appear here.",
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            } else {
                Column(Modifier.fillMaxSize()) {
                    LazyVerticalGrid(
                        columns = GridCells.Fixed(2),
                        modifier = Modifier.weight(1f),
                        contentPadding = PaddingValues(MobsterSpacing.xs),
                        horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xs),
                        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)
                    ) {
                        items(posts, key = { it.postId }) { post ->
                            Surface(
                                modifier = Modifier.fillMaxWidth().aspectRatio(1f),
                                shape = RoundedCornerShape(MobsterCorners.card),
                                color = MaterialTheme.colorScheme.surfaceVariant
                            ) {
                                Column(Modifier.fillMaxSize().padding(MobsterSpacing.sm),
                                    verticalArrangement = Arrangement.SpaceBetween) {
                                    Text(post.text.ifBlank {
                                        when (post.type) {
                                            "voice" -> "Voice post"
                                            "audio" -> "Audio post"
                                            else -> "Mobster post"
                                        }
                                    }, maxLines = 5, overflow = TextOverflow.Ellipsis,
                                        style = MaterialTheme.typography.bodyMedium)
                                    if (post.mediaPath != null) {
                                        MobsterPostAudioPlayer(post.postId, uid)
                                    }
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Icon(Icons.Outlined.PlayArrow, null, modifier = Modifier.size(16.dp))
                                        Text("${post.likeCount} likes · ${post.commentCount} comments",
                                            style = MaterialTheme.typography.labelSmall,
                                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    }
                                }
                            }
                        }
                    }
                    loadMoreFailure?.let {
                        Text(it, Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md),
                            color = MaterialTheme.colorScheme.error,
                            style = MaterialTheme.typography.bodySmall)
                    }
                    if (nextCursor != null) {
                        Button(
                            onClick = {
                                val expectedUid = uid ?: return@Button
                                val cursor = nextCursor ?: return@Button
                                if (loadingMore) return@Button
                                scope.launch {
                                    loadingMore = true
                                    loadMoreFailure = null
                                    try {
                                        val page = MobsterApi.posts(
                                            profile?.optString("username").orEmpty(),
                                            cursor = cursor,
                                            limit = 30,
                                            expectedUid = expectedUid
                                        )
                                        if (FirebaseAuth.getInstance().currentUser?.uid == expectedUid) {
                                            posts = (posts + page.posts).distinctBy { it.postId }
                                            nextCursor = page.nextCursor
                                        }
                                    } catch (error: Exception) {
                                        if (FirebaseAuth.getInstance().currentUser?.uid == expectedUid) {
                                            loadMoreFailure = error.localizedMessage ?: "Could not load more posts."
                                        }
                                    } finally {
                                        if (FirebaseAuth.getInstance().currentUser?.uid == expectedUid) loadingMore = false
                                    }
                                }
                            },
                            enabled = !loadingMore,
                            modifier = Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.sm)
                        ) {
                            if (loadingMore) CircularProgressIndicator()
                            else Text("Load more posts")
                        }
                    }
                }
            }
        }
    }
}
