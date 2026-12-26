"""Source integration guards; runtime semantics are covered separately on Android."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1] / "app/src/main/java/com/inzyhere/universalvideoextractor"

class PersistentPlaybackContract(unittest.TestCase):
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

    def test_shorts_resume_uses_stable_identity_not_stream_url(self):
        source = (ROOT / "ShortsPlaybackCoordinator.kt").read_text()
        self.assertIn("owner.matchesCurrent()", source)
        self.assertIn("resumeGeneration != MobsterSession.sessionGeneration.value", source)
        self.assertIn("MobsterFeedRestore.publicPage(mediaId)", source)
        self.assertIn("LocalPlaybackProgressStore.key", source)
        self.assertIn("player.isCurrentMediaItemLive", source)
        self.assertIn("!player.isCurrentMediaItemSeekable", source)

if __name__ == "__main__":
    unittest.main()
