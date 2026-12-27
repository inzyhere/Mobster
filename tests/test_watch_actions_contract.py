"""Cross-surface wiring regression; device/Compose rendering tested separately."""
from pathlib import Path
import unittest

ROOT=Path("app/src/main/java/com/inzyhere/universalvideoextractor")


class WatchActionsContract(unittest.TestCase):
    def test_watch_reporting_has_no_ranking_feedback(self):
        source=(ROOT/"WatchFeedback.kt").read_text()
        for label in ("Not interested","Don’t recommend this creator","Worth my time","Not worth my time","FeedEngagement"):
            self.assertNotIn(label,source)
        self.assertIn("MobsterReportDialog",source)
        feed=(ROOT/"MobsterHomeAsset.kt").read_text()
        self.assertIn("Not interested",feed)
        self.assertIn("Don’t recommend this creator",feed)

    def test_download_action_only_shown_for_available_download(self):
        source=(ROOT/"NativeWatchScreen.kt").read_text()
        self.assertIn('Icons.Outlined.Download, "Download"',source)
        self.assertIn('if (downloadUnavailableReason == null) MobsterWatchAction(Icons.Outlined.Download, "Download"',source)
        self.assertNotIn("enabled = downloadUnavailableReason == null",source)
        self.assertIn('youtubeId != null -> "Download unavailable for embedded YouTube video."',source)
        self.assertIn('if (youtubeId == null && liveStreamId.isNullOrBlank() && downloadUnavailableReason != null)',source)
        self.assertIn("Text(downloadUnavailableReason",source)
        self.assertIn("if (downloadUnavailableReason != null)",source)
        self.assertIn("NativeMusicDownload.enqueueWithFeedback",source)
        self.assertIn("DownloadOptionsSheet(",source)
        self.assertIn("!NativePlaybackAccess.requiresAuthorizedStream(pageUrl)",source)

    def test_active_engagement_reads_refresh_only_after_confirmed_public_reaction(self):
        source=(ROOT/"MobsterDiscussionAction.kt").read_text()
        self.assertIn("if (!enabled) return null",source)
        self.assertIn("MobsterNativeLibrary.reactionChanges",source)
        self.assertIn('"/community/discussions/count"',source)
        self.assertIn('result.has("likeCount")',source)
        client=(ROOT/"MobsterNativeLibrary.kt").read_text()
        self.assertIn('reaction.put("publicReaction", true)',client)
        self.assertIn('if (kind in setOf("liked", "disliked")) publicReactionRevision.value++',client)
        shorts=(ROOT/"ShortsFeedScreen.kt").read_text()
        self.assertIn("rememberVideoEngagementCounts(video.url, isActive",shorts)

    def test_owner_pending_is_separate_and_watch_actions_are_outline_only(self):
        source=(ROOT/"MobsterDiscussionAction.kt").read_text()
        self.assertIn('result.optLong("pendingCommentCount", -1)',source)
        self.assertIn('MobsterRealtimeScope("engagement", it)',source)
        self.assertIn('MobsterRealtimeScope("external_engagement", it)',source)
        watch=(ROOT/"NativeWatchScreen.kt").read_text()
        self.assertIn('onCount = { watchDiscussionCount = it }',watch)
        self.assertNotIn(' · $it Mobster',watch)
        design=(ROOT/"MobsterDesignSystem.kt").read_text().split("internal fun MobsterWatchAction(",1)[1].split("internal fun MobsterChoiceMark(",1)[0]
        self.assertNotIn(".background(",design)
        self.assertIn("minWidth = 48.dp, minHeight = 48.dp",design)
