"""Constants for the Vprobe integration."""

DOMAIN = "vprobe"
SUBENTRY_PROBE = "probe"
CONF_POLL_INTERVAL = "poll_interval"
CONF_SERIAL_NUMBER = "serial_number"
DEFAULT_POLL_INTERVAL = 30
MIN_POLL_INTERVAL = 1
MAX_POLL_INTERVAL = 1440

LIVE_DATA_URL = (
    "https://nix2n3nq4jwhs6txesrbn4ih5a0tvacw.lambda-url.eu-west-1.on.aws"
    "/api-v1/get-live-data"
)
