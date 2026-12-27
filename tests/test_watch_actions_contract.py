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

    def test_download_action_uses_existing_queue_and_visible_unavailable_reason(self):
        source=(ROOT/"NativeWatchScreen.kt").read_text()
        self.assertIn('Icons.Outlined.Download, "Download"',source)
        self.assertIn("enabled = downloadUnavailableReason == null",source)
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
