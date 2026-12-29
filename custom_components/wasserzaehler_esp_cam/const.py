"""Konstanten."""

DOMAIN = "wasserzaehler_esp_cam"

CONF_CAMERA = "camera"
CONF_READING = "reading"
CONF_ALIGNMENT = "alignment"
CONF_INTERVAL = "interval"
CONF_MAX_FLOW = "max_flow"
CONF_CONFIRM_LITERS = "confirm_liters"
CONF_MIN_CONFIDENCE = "min_confidence"
CONF_WARN_AFTER = "warn_after"
CONF_FLOW_WINDOW = "flow_window"

DEFAULTS = {
    CONF_INTERVAL: 15,  # Sekunden
    CONF_MAX_FLOW: 40,  # Liter pro Minute
    CONF_CONFIRM_LITERS: 5,  # ab diesem Sprung zweites Bild noetig
    CONF_MIN_CONFIDENCE: 30,  # Prozent
    CONF_WARN_AFTER: 20,  # Bilder in Folge
    CONF_FLOW_WINDOW: 60,  # Sekunden
}

OK = "ok"
WAITING = "warte_auf_bestaetigung"
UNSURE = "unsicher"
BACKWARDS = "rueckwaerts"
TOO_FAST = "zu_schnell"
CAMERA_ERROR = "kamera_fehler"
IMAGE_ERROR = "bild_fehler"
STARTING = "startet"
STATUSES = [OK, WAITING, UNSURE, BACKWARDS, TOO_FAST, CAMERA_ERROR, IMAGE_ERROR, STARTING]
