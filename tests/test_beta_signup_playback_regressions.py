"""Source wiring checks complement the executable Kotlin behavior tests."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1] / "app/src/main/java/com/inzyhere/universalvideoextractor"


class BetaSignupPlaybackRegressions(unittest.TestCase):
    def source(self, name):
        return (ROOT / name).read_text()

    def test_signup_preserves_one_shot_request_and_scoped_timeout(self):
        session = self.source("MobsterSession.kt")
        self.assertIn("SignupEmailDelivery.usesColdStartBudget(method, path) -> signupClient", session)
        self.assertIn("readTimeout(SignupEmailDelivery.READ_TIMEOUT_SECONDS", session)
        self.assertIn("callTimeout(SignupEmailDelivery.CALL_TIMEOUT_SECONDS", session)
        self.assertIn("retryOnConnectionFailure(false)", session)
        self.assertIn("override fun isOneShot(): Boolean = true", session)
        wizard = self.source("MobsterSignupWizard.kt")
        self.assertIn("delivery = delivery.attempt(candidate)", wizard)
        self.assertIn("verifySignupEmailCode(delivery.requestId, code)", wizard)
        self.assertIn("if (error.status == 429) cooldown", wizard)
        self.assertIn("val sent = delivery.hasChallenge", wizard)
        client = self.source("MobsterAccountClient.kt")
        self.assertIn('response.optBoolean("accepted")', client)

    def test_signup_photo_is_opt_in_and_never_retries_account_creation(self):
        wizard = self.source("MobsterSignupWizard.kt")
        self.assertIn("avatar == null || avatarAttested", wizard)
        self.assertIn("avatar?.takeIf { avatarAttested }", wizard)
        self.assertLess(wizard.index("retainSignupPhoto(context, id, it)"), wizard.index("onCreated(session)"))
        self.assertLess(wizard.index("onCreated(session)"), wizard.index("MobsterAvatarPublication.publish(context"))
        self.assertIn("MobsterSession.sessionGeneration.value == generation", wizard)
        self.assertNotIn('"/me/avatar/draft"', wizard)

    def test_search_blocks_known_unavailable_before_start_and_download(self):
        src = self.source("DiscoverySearchActivity.kt")
        start = src.index("fun openMedia(")
        self.assertLess(src.index("NativePlaybackAccess.playbackUnavailable(item.url)", start),
                        src.index('FeedEngagement.record(context, "watch_start"', start))
        download = src.split("fun downloadMedia(", 1)[1].split("fun returnResultsToHome", 1)[0]
        self.assertLess(download.index("NativePlaybackAccess.requiresAuthorizedStream"), download.index("downloadTarget = item"))
        self.assertIn("NativePlaybackAccess.discoveryLabel(item.url)", src)
        self.assertIn("if (unavailable != null) Text(unavailable", src)
        self.assertIn("if (onDownload != null && !NativePlaybackAccess.requiresAuthorizedStream(item.url))", src)

    def test_home_checks_before_handoff_and_no_misleading_download(self):
        src = self.source("VideoDiscoverySection.kt")
        click = src.split("onPlay = play@{", 1)[1]
        self.assertLess(click.index("NativePlaybackAccess.playbackUnavailable(video.url)"),
                        click.index("suppressedAutoPlayUrl ="))
        self.assertIn("unavailable != null -> unavailable", src)
        self.assertIn("if (!video.isLive && !NativePlaybackAccess.requiresAuthorizedStream(video.url)) DropdownMenuItem", src)

    def test_expanded_watch_uses_new_viewport_without_stretching(self):
        motion = self.source("MobsterPlayerMotion.kt")
        self.assertIn("val expanded = mobsterExpandedWatchHeight(w, h, ratio, header)", motion)
        watch = self.source("NativeWatchScreen.kt")
        self.assertIn("val expandedVideoHeight = if (fullscreen) maxHeight else if (youtubeId != null)", watch)
        self.assertIn("resizeMode = androidx.media3.ui.AspectRatioFrameLayout.RESIZE_MODE_FIT", watch)

    def test_up_next_and_shorts_do_not_schedule_known_unavailable(self):
        watch = self.source("NativeWatchScreen.kt")
        self.assertIn("isValidPlayerUrl(it.url) && !NativePlaybackAccess.playbackUnavailable(it.url)", watch)
        self.assertIn("if (nextNavigationStarted || NativePlaybackAccess.playbackUnavailable(item.url)) return", watch)
        shorts = self.source("ShortsFeedScreen.kt")
        self.assertIn("shouldPrepare = shouldPrepare && !NativePlaybackAccess.requiresAuthorizedStream(video.url)", shorts)

if __name__ == "__main__":
    unittest.main()
