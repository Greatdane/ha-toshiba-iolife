"""Constants for the Toshiba IoLIFE integration."""

from datetime import timedelta

from .decoders import TYPES

DOMAIN = "toshiba_iolife"
MANUFACTURER = "Toshiba Lifestyle"

SCAN_INTERVAL = timedelta(seconds=60)
# Consecutive failed polls (per appliance) before its entities go unavailable.
MAX_FAILURES = 5

# Cloud type string -> device type byte. Only 0xDB is tested; the rest are experimental.
SUPPORTED_TYPES = {key: t.device_type for key, t in TYPES.items()}

CAPTURE_FILE = "toshiba_iolife_capture.csv"
CAPTURE_MAX_BYTES = 2_000_000

# Login failures in a row (during polling) before Home Assistant asks for the password again.
AUTH_FAILURES_BEFORE_REAUTH = 3
# If the session is invalidated this soon after logging in, another login is using the account.
SESSION_STOLEN_WINDOW = timedelta(minutes=10)
SESSION_BACKOFF = (timedelta(minutes=5), timedelta(minutes=15), timedelta(minutes=60))

CONF_CAPTURE = "capture"

# Control (opt-in). A missing option means read-only, so existing installs stay read-only.
# Entries saved by 0.4.x may also hold an "allow_heating" option; it is ignored.
CONF_CONTROL_MODE = "control_mode"
MODE_READ_ONLY = "read_only"
MODE_ALLOW_CONTROL = "allow_control"
CONTROL_MODES = [MODE_READ_ONLY, MODE_ALLOW_CONTROL]


def control_allowed(options) -> bool:
    return options.get(CONF_CONTROL_MODE, MODE_READ_ONLY) == MODE_ALLOW_CONTROL
