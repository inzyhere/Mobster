"""Architecture guardrails only; Android runtime behavior needs device tests."""
import unittest
from pathlib import Path
import re
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
KOTLIN = ROOT / "app/src/main/java/com/inzyhere/universalvideoextractor"
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"


class ActivityReuseContract(unittest.TestCase):
    def text(self, filename):
        return (KOTLIN / filename).read_text()

    def test_one_nonexported_reusable_visitor_activity(self):
        manifest = ET.parse(ROOT / "app/src/main/AndroidManifest.xml")
        profiles = [item for item in manifest.findall("./application/activity")
                    if "ProfileActivity" in item.get(ANDROID_NS + "name", "")]
        self.assertEqual(len(profiles), 1)
        self.assertEqual(profiles[0].get(ANDROID_NS + "exported"), "false")
        self.assertEqual(profiles[0].get(ANDROID_NS + "launchMode"), "singleTop")
        host = self.text("MobsterPublicProfileActivity.kt")
        self.assertIn("override fun onNewIntent", host)
        self.assertIn("activeOwner == owner", host)
        self.assertIn("mobsterProfilePush(targets, target)", host)

    def test_profiles_share_identity_grid(self):
        owner = self.text("MobsterNativeMeScreen.kt")
        visitor = self.text("MobsterNativeRelationshipsScreen.kt")
        for s in [owner, visitor]:
            self.assertIn("MobsterProfileIdentity(", s)
            self.assertIn("MobsterProfileMediaGrid(", s)
        self.assertIn('Text("Edit profile")', owner)
        self.assertNotIn('Text("Edit profile")', visitor)
        self.assertNotIn('Text("Upload video")', visitor)

    def test_own_profile_keeps_projection_and_paging_before_child_returns(self):
        owner = self.text("MobsterNativeMeScreen.kt")
        child = owner.index("    collection?.let { kind ->")
        detail = owner.index("    selectedPost?.let { post ->")
        editor = owner.index("    if (editing) {")
        root = owner.index("    if (profileMode) {")
        for marker in ("val profileRepository = remember(profileStamp)",
                       "LaunchedEffect(profileStamp, revision, remoteRevision)",
                       "val posts = postFlow.collectAsLazyPagingItems()",
                       "var appliedContent by remember(profileRepository)",
                       "LaunchedEffect(profileRepository,contentRevision,publicationRevision,revision)"):
            self.assertLess(owner.index(marker), min(child, detail, editor, root), marker)
        self.assertEqual(owner.count("postFlow.collectAsLazyPagingItems()"), 1)
        self.assertIn("if (currentProfileScope() && (appliedContent != contentRevision", owner)
        self.assertIn("posts.refresh()", owner)

    def test_visitor_profile_keeps_acknowledgement_collector_before_child_returns(self):
        visitor = self.text("MobsterNativeRelationshipsScreen.kt")
        collection = visitor.index("MobsterSocialOutbox.acknowledgements.collect")
        self.assertLess(collection, visitor.index("    openPost?.let { post ->"))
        self.assertLess(collection, visitor.index("    list?.let { kind ->"))
        self.assertIn("LaunchedEffect(owner,target,generation)", visitor[:collection])

    def test_all_profile_entry_points_share_route(self):
        for name in ["MobsterNativeMeScreen.kt", "MobsterNativeAccountSearch.kt",
                     "MobsterNativeCommunityScreen.kt", "MobsterHomeAsset.kt",
                     "MobsterNativeRelationshipsScreen.kt"]:
            self.assertIn("openMobsterPublicProfile(", self.text(name), name)
        visitor_calls = []
        for path in KOTLIN.glob("*.kt"):
            if re.search(r"(?<!fun )MobsterNativePublicProfile\(", path.read_text()):
                visitor_calls.append(path.name)
        self.assertEqual(visitor_calls, ["MobsterPublicProfileActivity.kt"])

    def test_global_search_intent_factory_and_account_scoped_tab_state(self):
        raw = [f.name for f in KOTLIN.glob("*.kt")
               if "DiscoverySearchActivity::class.java" in f.read_text()]
        self.assertEqual(raw, ["DiscoverySearchActivity.kt"])
        main = self.text("MainActivity.kt")
        self.assertIn("key(nativeFeedOwner, legacyFeedOwner) { rememberSaveableStateHolder() }", main)
        self.assertIn("destinationState.SaveableStateProvider(stateKey)", main)
        self.assertIn("var activeTab by rememberSaveable", main)


if __name__ == "__main__":
    unittest.main()
