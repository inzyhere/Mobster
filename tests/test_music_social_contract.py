from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'app/src/main/java/com/inzyhere/universalvideoextractor'

class MusicSocialContract(unittest.TestCase):
    def source(self, name): return (ROOT / (name + '.kt')).read_text()

    def test_full_player_reuses_shared_comments_and_gif(self):
        player = self.source('MobsterAudioPlayerActivity')
        self.assertIn('musicSocialReference(track.url, current.localUri != null', player)
        self.assertIn('MobsterDiscussionSheet(', player)
        self.assertIn('onComments = if (discussionUrl != null)', player)
        self.assertIn('MobsterNativeCommentScreen(account, id', self.source('MobsterDiscussionAction'))
        comments = self.source('MobsterNativeCommentScreen')
        self.assertIn('MobsterCommentGifPicker', comments)
        self.assertIn('replyToId', comments)
        self.assertIn('MusicSocialAction(Icons.Outlined.ChatBubbleOutline', self.source('MusicNowPlayingScreen'))
        self.assertNotIn('MusicSocialAction', self.source('MobsterPlaybackMiniPlayer'))

    def test_native_music_uses_existing_public_reaction_and_count(self):
        player = self.source('MobsterAudioPlayerActivity')
        self.assertIn('setMusicPostReaction(account, nativeMusicId', player)
        self.assertIn('MobsterRealtimeScope("reactions", it)', player)
        self.assertIn('"/community/posts/$nativeMusicId"', player)
        self.assertIn('likeCount = result.getLong("likeCount")', player)
        lib = self.source('MobsterNativeLibrary')
        self.assertIn('"/community/likes"', lib)
        self.assertIn('videoReactions.emit(owner to result)', lib)
        self.assertIn('setMusicPostReaction(account, id', self.source('MobsterMusicLibrary'))

    def test_external_reactions_use_confirmed_library_and_local_stays_private(self):
        player = self.source('MobsterAudioPlayerActivity')
        self.assertIn('if (reference == null) {\n            feedbackAction(action)', player)
        self.assertIn('MobsterNativeLibrary.reactionState(account, reference)', player)
        self.assertIn('MobsterNativeLibrary.change(account, if (action == "like")', player)
        self.assertIn('remember(owner, discussionUrl)', player)

if __name__ == '__main__': unittest.main()
