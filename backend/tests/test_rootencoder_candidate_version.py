import unittest

from tools.prepare_rootencoder_candidate import harden_demo_version


class RootEncoderCandidateVersionTests(unittest.TestCase):
    def test_demo_app_version_code_ignores_private_maven_suffix(self):
        source = '    versionCode = project.version.toString().replace(".", "").toInt()\n'
        self.assertEqual(harden_demo_version(source),
            '    versionCode = project.version.toString().substringBefore("-").replace(".", "").toInt()\n')
        self.assertEqual(int("2.8.2-mobster-1".split("-")[0].replace(".", "")), 282)

    def test_changed_upstream_expression_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "upstream source differs"):
            harden_demo_version('    versionCode = 282\n')
