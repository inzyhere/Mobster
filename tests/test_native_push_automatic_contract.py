"""Regression checks for silent automatic notification device registration."""
from pathlib import Path
import unittest

P = Path(__file__).resolve().parents[1] / 'app/src/main/java/com/inzyhere/universalvideoextractor'

class NativePushAutomaticContractTest(unittest.TestCase):
    def test_no_device_confirmation_or_registration_status_in_inbox(self):
        s=(P/'MobsterNativeNotificationScreen.kt').read_text()
        for text in ('This device is not confirmed for push','Checking system notifications','pushReady','/me/notifications/devices'):
            self.assertNotIn(text,s)
    def test_registered_when_session_accepted_or_foregrounded(self):
        s=(P/'MainActivity.kt').read_text()
        self.assertIn('repeatOnLifecycle(Lifecycle.State.RESUMED)',s)
        self.assertIn('MobsterSession.accountId.collect { owner ->',s)
        self.assertIn('shouldPromptForNativePush(',s)
        self.assertIn('notificationPermission.launch(android.Manifest.permission.POST_NOTIFICATIONS)',s)
        self.assertIn('MobsterNativePush.schedule()',s)
        self.assertIn('MobsterNativePush.schedule(followUp = true)',(P/'MobsterSession.kt').read_text())
        self.assertIn('MobsterNativePush.schedule(followUp = true)',(P/'MobsterMessagingService.kt').read_text())
    def test_periodic_reconciliation_serializes_existing_worker_and_obeys_permission(self):
        s=(P/'MobsterNativePush.kt').read_text()
        self.assertIn('enqueueUniquePeriodicWork(RECONCILE, ExistingPeriodicWorkPolicy.KEEP',s)
        self.assertIn('MobsterNativePush.reconcile()',s)
        worker=s[s.index('class MobsterNativePushWorker'):]
        self.assertLess(worker.index('!MobsterNativePush.permitted(applicationContext)'),worker.index('messaging.token.await()'))
        self.assertIn('requestGuard=guard',worker)
        self.assertIn('nativePushRetryable(failure.status, failure.code)',worker)
        self.assertIn('withTimeoutOrNull(30_000L)',worker)

if __name__ == '__main__': unittest.main()
