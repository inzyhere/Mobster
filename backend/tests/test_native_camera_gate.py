import unittest
from backend.tests.live_env import isolated_live_environment
from unittest.mock import patch
from backend.mobster.native_live_grants import LiveGrantService
from backend.mobster.native_live_control import LiveNotFound

OWNER="11111111-1111-4111-8111-111111111111"
ROOM="22222222-2222-4222-8222-222222222222"
@isolated_live_environment
class NativeCameraGateTests(unittest.TestCase):
    def test_disabled_and_wrong_room_denied_before_db(self):
        with patch.dict("os.environ",{"MOBSTER_NATIVE_CAMERA_PUBLISHER_ENABLED":"false"}):
            with self.assertRaises(LiveNotFound):
                LiveGrantService(None).issue(OWNER,ROOM,"publish",native_camera=True)
        with patch.dict("os.environ",{"MOBSTER_NATIVE_CAMERA_PUBLISHER_ENABLED":"true",
             "MOBSTER_NATIVE_CAMERA_ROOM_ID":OWNER}):
            with self.assertRaises(LiveNotFound):
                LiveGrantService(None).issue(OWNER,ROOM,"publish",native_camera=True)
    def test_view_cannot_request_native_camera(self):
        with patch.dict("os.environ",{"MOBSTER_NATIVE_CAMERA_PUBLISHER_ENABLED":"true",
             "MOBSTER_NATIVE_CAMERA_ROOM_ID":ROOM}):
            with self.assertRaises(LiveNotFound):
                LiveGrantService(None).issue(OWNER,ROOM,"view",native_camera=True)
