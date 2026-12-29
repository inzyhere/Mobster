"""Keep legacy/pilot Live tests independent of the deployment environment."""
import os
from functools import wraps
from unittest.mock import patch

_PREFIXES = (
    "MOBSTER_NATIVE_LIVE_", "MOBSTER_NATIVE_EPHEMERAL_",
    "MOBSTER_NATIVE_CAMERA_", "MOBSTER_LIVE_",
)


def isolated_live_environment(cls):
    """Clear only Live deployment settings before each test's own setup."""
    original_setup = cls.setUp

    @wraps(original_setup)
    def setup(self):
        clean = {key: value for key, value in os.environ.items()
                 if not key.startswith(_PREFIXES)}
        isolation = patch.dict(os.environ, clean, clear=True)
        isolation.start()
        self.addCleanup(isolation.stop)
        # These classes use cursor fakes, not production authentication.
        # Activation itself is exercised separately with the real restricted DB.
        activation=patch("backend.mobster.live_rotation.admissions",return_value=True)
        activation.start()
        self.addCleanup(activation.stop)
        original_setup(self)

    cls.setUp = setup
    return cls
