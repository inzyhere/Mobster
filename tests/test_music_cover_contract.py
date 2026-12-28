"""Source regressions for the actual native artwork presentation entry points."""
from pathlib import Path
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'app/src/main/java/com/inzyhere/universalvideoextractor'

class MusicCoverContractTest(unittest.TestCase):
    def test_selected_native_asset_uses_cover_on_full_and_mini(self):
        full = (SOURCE / 'MobsterAudioPlayerActivity.kt').read_text()
        mini = (SOURCE / 'MobsterPlaybackMiniPlayer.kt').read_text()
        self.assertIn('musicArtworkModel(track.url, track.thumbnail)', full)
        self.assertIn('localArtwork = (coverModel as? android.graphics.Bitmap)', full)
        self.assertIn('musicArtworkModel(session.track.url, session.track.thumbnail)', mini)
        self.assertIn('session.feedOwner == coverOwner', mini)

    def test_all_existing_music_lists_use_same_model(self):
        for name in ('MobsterMusicLibrary.kt', 'MobsterSavedMusic.kt', 'MusicNowPlayingScreen.kt', 'DiscoverySearchActivity.kt'):
            text = (SOURCE / name).read_text()
            self.assertIn('musicArtworkModel(', text, name)
        history = (SOURCE / 'MobsterVideoPoster.kt').read_text()
        self.assertIn('nativeMusicCoverReference(sourceUrl', history)
        self.assertIn('nativePoster(nativeReference', history)

    def test_grant_is_image_only_for_audio_and_scoped_to_account(self):
        poster = (SOURCE / 'NativePoster.kt').read_text()
        body = poster[poster.index('internal fun nativePoster('):]
        self.assertIn('includeThumbnail = true', body)
        self.assertIn('key(owner, generation, reference, audioOnly, position, expectedAttachment)', body)
        self.assertIn('position = position', body)
        self.assertIn('expectedAttachment != null && attachment != expectedAttachment', body)
        self.assertIn('MobsterSession.sessionGeneration.value == accountGeneration', body)
        self.assertLess(body.index('if (!nativePosterCanReadMedia(kind, audioOnly)) return@run null'), body.index('PosterSource(URL(grant.getString("url")))'))
        self.assertIn('if (kind == "audio" && grant.optString("thumbnailUrl")', body)
        self.assertNotIn('SharedPreferences', body)

if __name__ == '__main__': unittest.main()
