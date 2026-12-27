from pathlib import Path
import unittest
ROOT = Path(__file__).resolve().parents[1]
ANDROID=ROOT/'app/src/main/java/com/inzyhere/universalvideoextractor'

class NativeOsPushCoverage(unittest.TestCase):
    def source(self, file): return (ANDROID/(file+'.kt')).read_text()

    def test_opaque_push_resolves_real_activity_and_os_actions(self):
        native=self.source('MobsterNativePush')
        self.assertIn('if(foreground) MobsterRealtime.pushHint(owner)',native)
        self.assertNotIn('MobsterRealtime.pushHint(owner)\n            return',native)
        for value in ('notice.name,notice.handle','notice.contextLine','setLargeIcon(avatar)',
                      'setVisibility(NotificationCompat.VISIBILITY_PRIVATE)',
                      'addAction(0,notice.openLabel,pending)','"Mark read"','"Dismiss"'):
            self.assertIn(value,native)
        receiver=self.source('MobsterNoticeActionReceiver')
        self.assertIn('PendingIntent.FLAG_IMMUTABLE',receiver)
        self.assertIn('MobsterNativePush.actionOwner(envelope)==owner',receiver)
        self.assertIn('MobsterActivityNotice.get(owner, envelope.notificationId)',receiver)
        self.assertIn('android:name=".MobsterNoticeActionReceiver" android:exported="false"',
                      (ROOT/'app/src/main/AndroidManifest.xml').read_text())

    def test_tap_routes_external_discussion_and_native_post(self):
        notice=self.source('MobsterActivityNotice')
        self.assertIn('onExternalDiscussion(postId, commentId)',notice)
        self.assertIn('SharedPostActivity::class.java',notice)
        screen=self.source('MobsterNativeNotificationScreen')
        self.assertIn('MobsterNativeCommentScreen(owner, post, focusCommentId = comment)',screen)
        self.assertIn('fresh.open(context,owner, onExternalDiscussion',screen)
        self.assertIn('MobsterActivityNotice.get(owner,launchId)',screen)

    def test_registration_confirmation_is_account_scoped_and_permission_respecting(self):
        screen=self.source('MobsterNativeNotificationScreen')
        self.assertIn('"/me/notifications/devices",expectedId=owner',screen)
        self.assertIn('pushStatus?.optBoolean("registered") == true',screen)
        self.assertIn('MobsterNativePush.binding(owner) != null',screen)
        self.assertIn('notificationRequiresRuntimePrompt(context)',screen)
        self.assertIn('notificationSettings(context)',screen)
        self.assertIn('MobsterNativePush.schedule()',self.source('MainActivity'))

    def test_confirmed_in_app_shares_are_available_from_native_players(self):
        share=self.source('MobsterNativeShareSheet')
        self.assertIn('"/community/shares"',share)
        self.assertIn('check(result.optBoolean("accepted"))',share)
        self.assertIn('Share outside Mobster',share)
        for route in ('MobsterHomeAsset','NativeWatchScreen','ShortsFeedScreen','MobsterAudioPlayerActivity'):
            self.assertIn('MobsterNativeShareSheet(',self.source(route))

if __name__=='__main__': unittest.main()
