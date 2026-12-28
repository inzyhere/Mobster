"""Source integration guards; runtime semantics are covered separately on Android."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1] / "app/src/main/java/com/inzyhere/universalvideoextractor"

class PersistentPlaybackContract(unittest.TestCase):
    def test_only_official_youtube_embeds_in_watch_and_shorts(self):
        watch = (ROOT / "NativeWatchScreen.kt").read_text()
        shorts = (ROOT / "ShortsFeedScreen.kt").read_text()
        for source in (watch, shorts):
            self.assertIn("MobsterOfficialYouTubePlayer", source)
            self.assertIn("officialYouTubeId(", source)
            self.assertNotIn("SocialEmbedAction", source)
            self.assertIn("NativePlaybackUnavailable(", source)
        embed = (ROOT / "MobsterYouTubeEmbedContract.kt").read_text()
        self.assertIn("controls=1", embed)
        self.assertIn("rel=0", embed)
        self.assertIn("getVideoUrl", embed)
        self.assertNotIn("controls=0", embed)
        self.assertNotIn("modestbranding", embed)
        self.assertNotIn("showinfo", embed)
        self.assertNotIn("WebView(", (ROOT / "SocialPlayback.kt").read_text())
        self.assertIn("ResolvedMediaPlayer(", watch)
        self.assertIn("ShortInlinePlayer(", shorts)

    def test_visible_provider_watch_keeps_one_slot_in_compact_and_expanded_modes(self):
        watch = (ROOT / "NativeWatchScreen.kt").read_text()
        player = (ROOT / "MobsterOfficialYouTubePlayer.kt").read_text()
        contract = (ROOT / "MobsterYouTubeEmbedContract.kt").read_text()
        self.assertIn("MobsterYouTubeEmbedContract.compactViewport(", watch)
        self.assertIn("MobsterWatchProviderSlot(videoId = youtubeId, mount = mountOfficialEmbed", watch)
        self.assertIn("expansion, compactEmbed != null, watchCommentsOpen", watch)
        self.assertIn("compactEmbed == null && !fullscreen && expansion < .05f", watch)
        self.assertIn("onFullscreenStarting = { motion.snapExpanded() }", watch)
        self.assertIn("beforeRotation()\n        window.update(true)", player)
        self.assertIn("!commentsOpen && (compactFits || expansion >= .99f)", contract)
        self.assertIn("availableHeight - COMPACT_HEADER_HEIGHT", contract)
        self.assertIn("if (!canMount(availableWidth, videoHeight)) return null", contract)
        self.assertIn("!active || !resumed || !MobsterYouTubeEmbedContract.canMount", player)
        self.assertIn("web.stopLoading(); web.onPause()", player)
        self.assertNotIn("if (expansion >= .99f && !motion.dragging && !watchCommentsOpen)", watch)

    def test_provider_denial_precedes_remote_resolution_and_music_reports_same_reason(self):
        resolver = (ROOT / "PlaybackStreamResolver.kt").read_text()
        start = resolver.index("if (NativePlaybackAccess.requiresAuthorizedStream(pageUrl))")
        self.assertLess(start, resolver.index("MobsterCommunityMedia.resolvePlayback", start))
        self.assertLess(start, resolver.index("val key = keyFor(", start))
        self.assertIn('put("retryable", false)', resolver[start:start+500])
        music = (ROOT / "MobsterAudioStream.kt").read_text()
        self.assertIn("NativePlaybackAccess.ERROR_CODE -> NativePlaybackAccess.MESSAGE", music)
        self.assertIn("NativePlaybackAccess.requiresAuthorizedStream(next.url)", (ROOT / "MobsterPlaybackService.kt").read_text())
        self.assertIn("onRetry = if (error == NativePlaybackAccess.MESSAGE) null", (ROOT / "MobsterAudioPlayerActivity.kt").read_text())
        self.assertIn("session.error != NativePlaybackAccess.MESSAGE", (ROOT / "MobsterPlaybackMiniPlayer.kt").read_text())

    def test_exact_public_domain_mirror_is_a_publisher_page_not_youtube_transport(self):
        router = (ROOT / "MobsterPlaybackRouter.kt").read_text()
        engine = (ROOT / "MobsterExtractionEngine.kt").read_text()
        mirror = (ROOT / "MobsterPublicDomainMirror.kt").read_text()
        presentation = (ROOT / "VideoPresentation.kt").read_text()
        self.assertIn('if (isCommonsFilePage(uri)) return Route.ResolveProvider("wikimedia-commons")', router)
        self.assertIn('!MobsterPlaybackRouter.isCommonsFilePage(uri)', engine)
        self.assertIn('host.isBlank() || MobsterPlaybackRouter.isCommonsFilePage(uri)', engine)
        self.assertIn('!MobsterPlaybackRouter.isCommonsFilePage(uri) || it is YtDlpFallbackAdapter', engine)
        self.assertIn('resolve_youtube_public_domain_mirror', mirror)
        self.assertIn('commons_verified_youtube_mirror', mirror)
        self.assertIn('uri.query == null && uri.fragment == null && MobsterPlaybackRouter.isCommonsFilePage(uri)', mirror)
        self.assertIn('removeExtra(VideoRequest.EXTRA_PLAYER_HEADERS)', mirror)
        self.assertIn('withTimeoutOrNull(2_500L)', mirror)
        self.assertIn('ticket != requestEpoch || !owner.matchesCurrent()', presentation)
        self.assertIn('MobsterPublicDomainMirror.rewrite(captured, page)', presentation)

    def test_carousel_uses_common_controls_and_only_service_lease(self):
        carousel = (ROOT / "MobsterPostMedia.kt").read_text()
        controls = (ROOT / "MobsterPlayerControls.kt").read_text()
        self.assertIn('ForegroundMedia(key, onLost = { playing = false })', carousel)
        self.assertNotIn('ExoPlayer.Builder(', carousel)
        self.assertNotIn('useController = true', carousel)
        self.assertIn('useController = false', carousel)
        self.assertIn('MobsterInlinePlayerControls(mediaKey = key', carousel)
        self.assertIn('position = if (parent == null) 0 else index', carousel)
        self.assertIn('grant.getString("attachmentContentId") == item.key', carousel)
        inline = controls.split('internal fun MobsterInlinePlayerControls(', 1)[1].split('internal fun MobsterPlayerCenterButton', 1)[0]
        self.assertIn('rememberMobsterPlayerControlsVisibility', inline)
        self.assertIn('MobsterPlayerChrome(', inline)
        self.assertIn('mobsterSeekTarget(', inline)
        self.assertIn('showFullscreenButton = false', inline)

    def test_profile_audio_borrows_restricted_lease(self):
        body = (ROOT / "MeScreen.kt").read_text().split("fun MobsterPostAudioPlayer(", 1)[1]
        self.assertIn('ForegroundMedia("legacy-post-audio:', body)
        self.assertNotIn("ExoPlayer.Builder(", body)
        self.assertIn("FirebaseAuth.getInstance().currentUser?.uid != viewerUid", body)

    def test_shorts_explicit_play_preserves_managed_music_queue(self):
        screen = (ROOT / "ShortsFeedScreen.kt").read_text()
        service = (ROOT / "MobsterPlaybackService.kt").read_text()
        self.assertIn("MobsterPlaybackService.yieldMusicToShorts()", screen)
        self.assertIn("musicActive && !musicYielded", screen)
        method = service.split("internal fun yieldMusicToShorts()", 1)[1].split("/** Called only", 1)[0]
        self.assertIn("service.localBinder.pauseAudio()", method)
        self.assertIn("service.persistPlaybackPosition()", method)
        self.assertNotIn("cancelAudioQueue()", method)
        resume = service.split("internal fun resumeAudio()", 1)[1].split("internal fun toggleAudioPlayback()", 1)[0]
        self.assertIn("musicYieldedToShorts.value = false", resume)

    def test_long_video_domain_transition_retains_only_stable_queue_metadata(self):
        handoff = (ROOT / "MobsterVideoHandoff.kt").read_text()
        service = (ROOT / "MobsterPlaybackService.kt").read_text()
        presentation = (ROOT / "VideoPresentation.kt").read_text()
        self.assertIn("retainNativeForDomainSwitch()", handoff)
        self.assertIn("current.sessionGeneration != MobsterSession.sessionGeneration.value", handoff)
        self.assertIn("queue = current.queue.mapNotNull(::safeItem)", handoff)
        self.assertIn("preserveVideoHandoff = true", service)
        self.assertIn("!request.hasExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON)", presentation)
        self.assertIn("VideoHandoffRetentionPolicy.sameOccurrence", presentation)

    def test_video_handoff_suspends_managed_music_checkpoint(self):
        service = (ROOT / "MobsterPlaybackService.kt").read_text()
        suspension = service.split("private fun suspendMusicQueueForVideo()", 1)[1].split("private suspend fun resolveRecoveredNative", 1)[0]
        self.assertIn("sessionGeneration == MobsterSession.sessionGeneration.value", suspension)
        self.assertIn("persistMusicQueue(saved, suspended = true)", suspension)
        self.assertIn("cancelAudioQueue(preserveCheckpoint = true)", suspension)
        self.assertIn("playRequested = false", suspension)
        video = (ROOT / "NativeWatchScreen.kt").read_text()
        self.assertIn("binder.stopPlayback(preserveMusic = true, restoreSuspendedMusic = true)", video)
        main = (ROOT / "MainActivity.kt").read_text()
        self.assertIn("activeTab == 12) MobsterPlaybackService.restoreSuspendedMusicIfIdle()", main)
        mini = (ROOT / "MobsterPlaybackMiniPlayer.kt").read_text()
        self.assertIn("if (!start.attach) VideoPresentation.close()", mini)
        audio = (ROOT / "MobsterAudioPlayerActivity.kt").read_text()
        self.assertIn("if (!attach) VideoPresentation.close()", audio)

    def test_shorts_uses_one_account_scoped_native_engine_with_route_epoch(self):
        host = (ROOT / "ShortsSharedPlayback.kt").read_text()
        screen = (ROOT / "ShortsFeedScreen.kt").read_text()
        pool = (ROOT / "SharedShortsLeasePool.kt").read_text()
        self.assertIn("create = { ShortsPlaybackEngine(app) }", host)
        self.assertIn("reset = { it.resetForRoute() }", host)
        self.assertIn("dispose = { it.release() }", host)
        self.assertIn("if (!ownsEpoch(epoch)) return false", host)
        self.assertIn("active === lease && engine === lease.engine", pool)
        self.assertIn("coordinator.ownsEpoch(routeEpoch)", screen)
        self.assertIn("MobsterVideoSurface.attach(view, activeNativePlayer.takeIf { owned }", screen)

    def test_native_short_metadata_is_cached_only_in_account_memory(self):
        screen = (ROOT / "ShortsFeedScreen.kt").read_text()
        main = (ROOT / "MainActivity.kt").read_text()
        self.assertIn("snapshotOwner.matchesCurrent()", screen)
        self.assertIn("clipSnapshot(MobsterFeedRestore.MAX_ROWS, includeNative = true)", screen)
        self.assertIn("clipSnapshot(navigationCache?.disk?.maxRows ?: MobsterFeedDiskStore.MAX_ROWS)", screen)
        cache = (ROOT / "MobsterFeedNavigationCache.kt").read_text()
        self.assertIn("remember(feedNavigationModel,nativeFeedOwner,legacyFeedOwner,feedSessionGeneration)", main)
        self.assertIn("feedNavigationModel.bind(MobsterFeedNavigationViewModel.Identity(native,legacy,generation))", main)
        self.assertIn("cache?.clearAllMemory()", cache)
        self.assertIn("if(!stillCurrent()) return", cache)

    def test_short_entrypoints_use_one_bounded_launch_and_owner_scope(self):
        routes = (ROOT / "ShortsSearchPlayerActivity.kt").read_text()
        home = (ROOT / "VideoDiscoverySection.kt").read_text()
        search = (ROOT / "DiscoverySearchActivity.kt").read_text()
        native = (ROOT / "MobsterHomeAsset.kt").read_text()
        history = (ROOT / "WatchHistoryScreen.kt").read_text()
        library = (ROOT / "MobsterNativeLibraryScreen.kt").read_text()
        self.assertIn("launchShortsSession(context, session, selected - windowStart)", home)
        self.assertIn("launchShortsSession(context, session, startIndex)", search)
        self.assertIn('row.opt("isShort") as? Boolean', native)
        self.assertIn("if (post.isKnownShort)", native)
        self.assertIn("launchHistoryShortIfKnown(context, entry)", history)
        self.assertIn("launchHistoryShortIfKnown(context, entry)", library)
        self.assertIn("EXTRA_EXPECTED_GENERATION", routes)
        self.assertIn("MobsterPlaybackService.yieldMusicToShorts()", routes)
        self.assertIn("FeedEngagement.lastObservedPlaybackWasShort(entry.url)", routes)

    def test_shorts_resume_uses_stable_identity_not_stream_url(self):
        source = (ROOT / "ShortsPlaybackCoordinator.kt").read_text()
        self.assertIn("owner.matchesCurrent()", source)
        self.assertIn("resumeGeneration != MobsterSession.sessionGeneration.value", source)
        self.assertIn("MobsterFeedRestore.publicPage(mediaId)", source)
        self.assertIn("LocalPlaybackProgressStore.key", source)
        self.assertIn("player.isCurrentMediaItemLive", source)
        self.assertIn("!player.isCurrentMediaItemSeekable", source)


class ShortRoutingRegression(unittest.TestCase):
    def test_profile_native_metadata_and_watch_gateway_use_same_short_route(self):
        profile = (ROOT / "MobsterProfileLayout.kt").read_text()
        gateway = (ROOT / "VideoPresentation.kt").read_text()
        native = (ROOT / "MobsterHomeAsset.kt").read_text()
        library = (ROOT / "MobsterNativeLibraryScreen.kt").read_text()
        detail = (ROOT / "SharedPostActivity.kt").read_text()
        shorts = (ROOT / "ShortsFeedScreen.kt").read_text()
        self.assertIn("post.public && post.isKnownShort", profile)
        self.assertIn("launchNativeProfileShorts(context, currentPosts, post)", profile)
        self.assertIn("pagedPosts?.itemSnapshotList?.items", profile)
        self.assertIn("?: listOf(post)", profile)
        self.assertIn("if (isShortPlaybackIntent(captured))", gateway)
        self.assertIn('"/community/posts/$nativeId"', gateway)
        self.assertNotIn('Could not verify this video', gateway)
        self.assertIn('nativePlaybackMetadata(account, url)', gateway)
        self.assertIn('openWatch(context, captured)', gateway)
        self.assertIn('nativePostVideoIntent(post)', profile)
        self.assertIn("if (post.isKnownShort)", native)
        self.assertIn('"play_short_if_known", true', library)
        self.assertIn("post.public && post.isKnownShort", detail)
        self.assertNotIn('Text("Open full player")', shorts)
        self.assertIn("DefaultMediaSourceFactory(context).createMediaSource(item)", shorts)
        self.assertIn("if(!shouldPlay || local) return@LaunchedEffect", shorts)

    def test_first_native_short_page_does_not_wait_for_external_discovery(self):
        shorts = (ROOT / "ShortsFeedScreen.kt").read_text()
        seed = shorts.index("nativeSeedJob = scope.launch")
        publish = shorts.index("videos = ready", seed)
        external = shorts.index("val raw = withContext(Dispatchers.IO)", seed)
        self.assertLess(publish, external)
        self.assertIn("currentRequest() && screenResumed && videos.isEmpty()", shorts)
        self.assertIn("if (append || nativeSeeded || eligible.isEmpty()) videos", shorts)
        self.assertIn("nativeSeedJob?.cancel()", shorts)

    def test_video_metadata_reused_without_slow_duplicate_probe(self):
        gateway = (ROOT / "VideoPresentation.kt").read_text()
        poster = (ROOT / "NativePoster.kt").read_text()
        navigation = (ROOT / "MobsterShortsNavigation.kt").read_text()
        self.assertLess(gateway.index("cachedNativePlaybackMetadata(account, url)"),
                        gateway.index('"/community/posts/$nativeId"'))
        self.assertIn("EXTRA_NATIVE_SINGLE_VIDEO", gateway)
        self.assertIn("withTimeoutOrNull(1_500L)", gateway)
        self.assertIn("withTimeoutOrNull(1_500L)", navigation)
        self.assertIn("budgetMs = 1_500L, maxRequests = 4", navigation)
        self.assertIn("cacheNativePlaybackMetadata(user, accountGeneration", poster)
        self.assertIn("MobsterSession.sessionGeneration.value == generation", poster)
        self.assertIn("!captured.getBooleanExtra(VideoRequest.EXTRA_ATTACH_ACTIVE_VIDEO", gateway)

    def test_short_download_uses_owner_grant_not_external_sheet(self):
        shorts = (ROOT / "ShortsFeedScreen.kt").read_text()
        self.assertIn("owner == video.channelId && MobsterSession.accountId.value == owner", shorts)
        self.assertIn("NativeMusicDownload.enqueueWithFeedback(context,", shorts)
        self.assertIn("officialYouTubeId(video.url) == null", shorts)
        self.assertIn("!NativePlaybackAccess.requiresAuthorizedStream(video.url)", shorts)
        self.assertIn("nativeLibraryOwner == video.channelId", shorts)

if __name__ == "__main__":
    unittest.main()
