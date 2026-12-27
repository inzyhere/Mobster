"""Menu wiring regression: unique actions remain exactly where actionable."""
from pathlib import Path
import unittest

ROOT = Path("app/src/main/java/com/inzyhere/universalvideoextractor")

def read(name):
    return (ROOT / (name + ".kt")).read_text()

class PlayerMenuCleanup(unittest.TestCase):
    def test_home_save_and_share_remain_only_on_action_row(self):
        file = read("VideoDiscoverySection")
        menu = file.split("private fun FeedVideoOverflowMenu(", 1)[1].split("private fun homeFeedCategories", 1)[0]
        self.assertNotIn('Text("Share")', menu)
        self.assertNotIn('else "Save"', menu)
        self.assertNotIn('Text("Video details")', menu)
        self.assertIn('MobsterFeedAction(Icons.Outlined.Share, "Share"', file)
        self.assertIn('if (saved) "Remove from saved" else "Save", ::toggleSaved', file)
        self.assertIn('Text("Source & license")', menu)
        self.assertIn('if (!MobsterCommunityMedia.isReference(video.url)) DropdownMenuItem', menu)
        self.assertIn('if (!video.isLive && !NativePlaybackAccess.requiresAuthorizedStream(video.url))', menu)

    def test_shorts_has_one_subtitle_entry_with_off_and_track_selector(self):
        file = read("ShortsFeedScreen")
        self.assertNotIn('Turn subtitles on', file)
        self.assertNotIn('Choose subtitle language', file)
        self.assertNotIn('Feedback saved', file)
        self.assertNotIn('Open full player', file)
        self.assertEqual(file.count('text = { Text("Subtitles") }'), 1)
        self.assertIn('if (!nativeUnavailable && hasSubtitleTracks)', file)
        self.assertIn('.setShowDisableOption(true).build()', file)
        self.assertIn('playbackCoordinator.ownsEpoch(epoch) && ownsShort(player)', file)
        for action in ['Clear screen', 'Mute', 'Video quality', 'Dislike', 'Save', 'Not interested', 'Download']:
            self.assertIn(f'"{action}"', file)

    def test_watch_keeps_only_available_track_controls_and_fullscreen_actions(self):
        file = read("NativeWatchScreen")
        self.assertIn('showCaptions = ownsCurrentMedia && isWatchSurface && supportedSubtitleTracks > 0', file)
        self.assertIn('if (supportedSubtitleTracks > (if (isWatchSurface) 1 else 0))', file)
        self.assertIn('if (isValidPlayerUrl(pageUrl) || supportedVideoTracks > 1)', file)
        self.assertIn('Text("Off"', file)
        self.assertIn('Text("Playback speed")', file)
        self.assertIn('if (isFullscreen && !isLiveStream', file)
        self.assertIn('Text("Download")', file)

    def test_music_removes_duplicate_creator_and_queue_move(self):
        file = read("MusicNowPlayingScreen")
        self.assertNotIn('Text("Creator")', file)
        self.assertNotIn('Text("Downloads")', file)
        self.assertNotIn('onOpenDownloads', read("MobsterAudioPlayerActivity"))
        self.assertIn('Text("Track details")', file)
        self.assertIn('creatorAction?.invoke()', file)
        self.assertIn('Text("Download audio")', file)
        self.assertIn('if (index > 1) DropdownMenuItem(text = { Text("Move up") }', file)
        self.assertIn('Text("Play next")', file)
        self.assertIn('Text("Move down")', file)
        self.assertIn('Text("Remove")', file)

if __name__ == "__main__":
    unittest.main()
