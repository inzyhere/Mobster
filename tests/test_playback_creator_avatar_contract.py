from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'app/src/main/java/com/inzyhere/universalvideoextractor'

class PlaybackCreatorAvatarContract(unittest.TestCase):
    def read(self, name):
        return (ROOT / (name + '.kt')).read_text()

    def test_watch_renders_shared_actual_creator_avatar(self):
        watch = self.read('NativeWatchScreen')
        self.assertIn('MobsterPlaybackCreatorAvatar(url, channelId, creatorAvatar, 40.dp, active = expansion >= .99f)', watch)
        self.assertNotIn('uploader.firstOrNull()?.uppercase() ?: "C"', watch)
        for route in ['DiscoverySearchActivity', 'VideoDiscoverySection', 'MobsterShortsNavigation', 'MobsterPlaybackMiniPlayer']:
            self.assertIn('EXTRA_PLAYER_CREATOR_AVATAR', self.read(route))
        self.assertIn('creatorAvatar = item.optString("creator_avatar")', self.read('ShortsSearchPlayerActivity'))
        self.assertIn('MobsterPlaybackCreatorAvatar(video.url, video.channelId, video.creatorAvatar', self.read('ShortsFeedScreen'))
        self.assertIn('.put("creatorAvatar", validatedPlaybackAvatar(item.creatorAvatar))', watch)
        self.assertIn('creatorAvatar = validatedPlaybackAvatar(item.optString("creatorAvatar"))', watch)

    def test_native_avatar_is_resolved_from_actual_visible_media(self):
        avatar = self.read('MobsterPlaybackCreatorAvatar')
        self.assertIn('"/community/posts/$mediaId"', avatar)
        self.assertIn('profile.optString("contentId") == mediaId', avatar)
        self.assertIn('MobsterSession.accountId.value == current', avatar)
        self.assertIn('MobsterProfileAvatar(current, asset, size)', avatar)

    def test_external_photo_does_not_use_video_thumbnail(self):
        avatar = self.read('MobsterPlaybackCreatorAvatar')
        client = self.read('YouTubeAccountClient')
        self.assertIn('validatedPlaybackAvatar(metadataAvatar)', avatar)
        self.assertIn('loadCreatorAvatar(current, channelId, mediaUrl)', avatar)
        self.assertIn('request("GET", "channels", mapOf("part" to "snippet"', client)
        self.assertIn('?.takeIf { it.optString("id") == id }', client)
        self.assertIn('Icons.Outlined.Person', avatar)

if __name__ == '__main__':
    unittest.main()
