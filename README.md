# Toshiba IoLIFE for Home Assistant (read-only)

Unofficial custom integration that reads Toshiba Lifestyle **IoLIFE** appliances (Japan)
through the IoLIFE cloud. Use it when the built-in Midea / Toshiba Lifestyle integration fails
with *"Could not get a valid token and key from the cloud"*
([midea-local#1145](https://github.com/midea-lan/midea-local/issues/1145)).

Not affiliated with Toshiba Lifestyle or Midea. Protocol notes:
[toshiba-iolife-protocol](https://github.com/Greatdane/toshiba-iolife-protocol).

**Read-only:** it only sends status queries (message type 0x0003). It cannot start, stop or
change any appliance.

## Tested vs experimental

**Only the 0xDB drum washer-dryer (TW-127XP4L) has been tested, because it is the only
appliance we have.** Every other type below is **experimental and untested**: its decoder is
written from the field tables in the IoLIFE app's decoders, not from a real appliance, so values
may be wrong or missing. Experimental appliances log a warning once at startup, and their main
entity has an `experimental: true` attribute and the raw status bytes (`raw`).

If you own one of them, please open an issue saying what looks right or wrong, and attach the
capture file (see below). That is how these decoders become tested.

| type | appliance | status |
|---|---|---|
| 0xDB | drum washer-dryer | tested (one machine) |
| 0xDA | top-load washer | experimental |
| 0xAC | air conditioner | experimental (base layout matches another project's hardware-tested table) |
| 0xCA | refrigerator | experimental |
| 0xBF | microwave / steam oven range | experimental |
| 0xEA | rice cooker | experimental |
| 0x51 | battery sensor with camera trigger (product unknown) | experimental |

## Entities

Each appliance is polled once a minute. Entity names below are the English names; entity IDs
follow the appliance name, for example `sensor.washer_status`.

### Drum washer-dryer (0xDB, tested) and top-load washer (0xDA, experimental)

| entity | |
|---|---|
| Status | off, before start, washing, rinsing, spinning, drying, soft keep, finished, standby, paused, … |
| Current stage | wash, rinse, spin, dry, soft keep, none |
| Time remaining | minutes |
| Finish time | timestamp while running |
| Course, Mode | for example standard / dry |
| Running, Door | binary sensors |
| Recalculating time remaining, Drain filter, Dryer filter, Error code | diagnostic |

When the washer switches itself off, Status shows **off** and the other entities become
unavailable. The top-load washer uses the same layout; its longer course list means some
courses show as *unknown* (the raw `course_code` attribute on Status has the number).

### Air conditioner (0xAC, experimental)

| entity | |
|---|---|
| Mode | off, auto, cool, dry, heat, fan only, smart dry |
| Target temperature, Indoor temperature, Outdoor temperature | °C |
| Indoor humidity | % (models with a humidity sensor) |
| Fan speed | auto, high, medium, low, quiet |
| Power | binary sensor |
| Filter needs cleaning, Error code | diagnostic |

### Refrigerator (0xCA, experimental)

| entity | |
|---|---|
| Cooling mode | normal, quick freezing, vegetables, chilled, thawing, hot food cooling, … |
| Room temperature | °C (the sensor outside the fridge) |
| Ice maker | running, water shortage, ice full, stopped |
| Fridge door, Freezer door, Ice compartment door, Vegetable drawer | binary sensors |
| Error code | diagnostic |

The fridge and freezer settings are raw numbers (`fridge_setting`, `freezer_setting`
attributes on Cooling mode); the app's tables do not say what they map to.

### Microwave / steam oven range (0xBF, experimental)

| entity | |
|---|---|
| Status | off, idle, cooking, paused, step finished, finished, error |
| Time remaining | the unit is not stated in the app's tables; shown as seconds (unconfirmed) |
| Running, Door, Water tank needs refilling | binary sensors |
| Error code | diagnostic |

### Rice cooker (0xEA, experimental)

| entity | |
|---|---|
| Status | off, stopped, soaking, cooking rice, steaming, keeping warm, timer set, … |
| Time remaining | minutes |
| Finish time | timestamp while cooking or when a timer is set |
| Running | binary sensor |
| Kept warm too long, Error code | diagnostic |

### Type 0x51 sensor (experimental)

| entity | |
|---|---|
| Battery | normal, low, replace, … |
| Temperature (raw), Light (raw) | diagnostic; the scale is unknown |

For the oven, rice cooker and washers, Status shows **off** when the cloud reports the
appliance as off. For the others, entities become unavailable instead. A reply that cannot be
decoded never stops the integration: that appliance's entities stay unavailable and the reason
is logged at debug level.

## Setup

1. Copy `custom_components/toshiba_iolife` into your Home Assistant `config/custom_components/`.
2. Restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration → Toshiba IoLIFE**, then sign in with
   an IoLIFE account that has your appliances.

**IoLIFE allows one session per account.** The integration and the phone app log each other
out. Create a separate IoLIFE account just for Home Assistant, share your appliances with it from
the IoLIFE app, and use that account here. If the session keeps being taken by another login,
the integration pauses (5, then 15, then 60 minutes) instead of fighting over it, and logs a
warning.

Like other Home Assistant integrations, the password is stored in Home Assistant's config
storage (`.storage/core.config_entries`). Diagnostics downloads leave out the email, password
and all appliance, home and user IDs.

## Capture file

Each time an appliance's status changes, the integration appends the raw status to
`config/toshiba_iolife_capture.csv` (about 2 MB maximum, then rotated), with the appliance
type and model. It contains only status bytes and times, no account details, and helps confirm
states that have not been observed yet. Please share it if a state looks wrong, and especially
if you own one of the experimental types. It is included in Home Assistant backups; turn it off
under **Settings → Devices & services → Toshiba IoLIFE → Configure**.

## Development

Tests run against a fake cloud: the washer tests use real captured replies, the experimental
types use synthetic replies built from the field tables. Decoders live in
`custom_components/toshiba_iolife/decoders/` (one module per type, no Home Assistant imports).
Run them with `pip install -r requirements_test.txt && pytest`.
