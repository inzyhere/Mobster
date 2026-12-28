"""The creator-profile response must preserve the classifier through the native route."""
from pathlib import Path
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "app/src/main/java/com/inzyhere/universalvideoextractor"


class NativeProfileShortRouting(unittest.TestCase):
    def test_profile_cache_and_card_use_authoritative_short_flag(self):
        profile = (SOURCE/"MobsterPublicProfilePaging.kt").read_text()
        feed = (SOURCE/"MobsterNativeFeedDiskCache.kt").read_text()
        own = (SOURCE/"MobsterOwnProfilePaging.kt").read_text()
        card = (SOURCE/"MobsterHomeAsset.kt").read_text()
        self.assertIn('MobsterNativeFeedDiskCache.project(post,"home")', profile)
        self.assertIn('"isShort","hasThumbnail"', feed)
        self.assertIn('"durationMs"', feed)
        self.assertIn('"isShort","following"', own)
        self.assertIn('val isKnownShort: Boolean get() = kind == "video" && !carousel', card)
        self.assertIn('if (post.isKnownShort)', card)
        policy = (SOURCE/"MobsterMediaSurfacePolicy.kt").read_text()
        if "MobsterMediaSurfacePolicy.nativeShort(" in card:
            self.assertIn('row.opt("isShort") as? Boolean, row.optLong("durationMs")', card)
            self.assertIn('durationMs <= 180_000L && (measured ?: (knownShort == true))', policy)
        else:
            self.assertIn('row.opt("isShort") == true && row.optLong("durationMs") <= 180_000L', card)
        grid = (SOURCE/"MobsterProfileLayout.kt").read_text()
        self.assertIn('post.public && post.isKnownShort && MobsterSession.accountId.value == viewer', grid)
        if 'launchNativeProfileShorts' in grid:
            self.assertIn('launchNativeProfileShorts(context, currentPosts, post)', grid)
        else:
            self.assertIn('launchSingleShort(context, post.reference', grid)
        self.assertGreaterEqual(grid.count('clickable { open(post) }'), 2)
        self.assertIn('launchSingleShort(context, post.reference', card)
