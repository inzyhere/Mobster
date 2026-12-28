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
        self.assertIn('post.kind == "video" && !post.carousel && post.row.optBoolean("isShort")', card)
        self.assertIn('launchSingleShort(context, post.reference', card)
