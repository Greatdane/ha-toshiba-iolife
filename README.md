# Toshiba IoLIFE for Home Assistant (read-only by default)

> [!WARNING]
> **This is the `experimental-control` branch.** It contains control commands for every
> appliance type, and **none of them has been tested on real hardware** apart from the air
> conditioner basics. They can change settings, start or stop cycles, and (with the separate
> heating option) start heating. Use the [main release](https://github.com/Greatdane/ha-toshiba-iolife)
> unless you want to help test.
>
> To test: download this branch as a ZIP (**Code → Download ZIP**), copy
> `custom_components/toshiba_iolife` into your Home Assistant `config/custom_components/`
> (replacing the release), restart, and turn on control in the options. Stay with the appliance,
> start with harmless settings, and report each result with the
> [control test result](https://github.com/Greatdane/ha-toshiba-iolife/issues/new?template=control-test.yml)
> form. Verified commands move to the main release. To go back, reinstall the main release.

Unofficial custom integration that reads Toshiba Lifestyle **IoLIFE** appliances (Japan)
through the IoLIFE cloud. Use it when the built-in Midea / Toshiba Lifestyle integration fails
with *"Could not get a valid token and key from the cloud"*
([midea-local#1145](https://github.com/midea-lan/midea-local/issues/1145)).

Not affiliated with Toshiba Lifestyle or Midea. Protocol notes:
[toshiba-iolife-protocol](https://github.com/Greatdane/toshiba-iolife-protocol).

**Read-only by default:** out of the box it only sends status queries (message type 0x0003) and
cannot start, stop or change any appliance. Control is an opt-in option, off unless you turn it
on and confirm it (see [Control](#control-opt-in-use-with-caution)). Upgrading from an older
version keeps the integration read-only.

## Tested vs experimental

**Only the 0xDB drum washer-dryer (TW-127XP4L) has been tested, because it is the only
appliance I have.** Tested here means reading its status; no control command has been tested.
Every other type below is **experimental and untested**: its decoder is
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

Every field of each appliance's status reply is exposed. To keep the device page usable, only
the main entities are **enabled by default** (marked **on** below). The rest are created
**disabled**: enable the ones you want under **Settings → Devices & services → Toshiba IoLIFE
→ (device) → Entities**. Values whose meaning or scale is not clear from the app's tables are
named *(raw)* and shown as plain numbers without a unit. Disabled and raw entities are mostly
in the *Diagnostic* section of the device page.

### Drum washer-dryer (0xDB, tested) and top-load washer (0xDA, experimental)

| entity | | default |
|---|---|---|
| Status | off, before start, washing, rinsing, spinning, drying, soft keep, finished, standby, paused, … | **on** |
| Current stage | wash, rinse, spin, dry, soft keep, none | **on** |
| Time remaining | minutes | **on** |
| Finish time | timestamp while running | **on** |
| Course, Mode | for example standard / dry | **on** |
| Running, Door | binary sensors | **on** |
| Recalculating time remaining, Drain filter needs cleaning, Dryer filter needs cleaning, Error code | diagnostic | **on** |
| Course code, Last command, Machine status, Appliance clock | the washer's own clock (HH:MM:SS) | off |
| Wash time setting (minutes), Wash and rinse steps, Default drying | settings of the current course | off |
| Rinse / Spin / Dry / Water temperature setting, Dry finish adjustment, Spin speed adjustment | raw | off |
| Wash course …, Wash and dry course …, Dry course drying | per-course defaults, raw | off |
| Detergent / Softener level, level note, type, amount | auto-dosing models, raw | off |
| Stages at start, Earliest / Latest timer end hour and minute (raw), Timer mode (raw), App course number | | off |
| Child lock, Buzzer, Auto tub clean, Rinse mode, Low noise, Energy saving, 15-minute hot water, Ultra-fine bubbles, Mould protection setting, Drain foam protection, Auto detergent / softener dosing | setting flags | off |
| Water in tub, Tub hot, Water hot, Over capacity, Drain filter care | status flags | off |
| Moisturised finish (0xDB only); Single rinse and Sub-model (raw) (0xDA only) | | off |

When the washer switches itself off, Status shows **off** and the other entities become
unavailable. The top-load washer uses the same layout with its own, longer course list. On the
drum washer, Course keeps the course list I have tested; *Course code* has the number for any
course shown as *other*.

### Air conditioner (0xAC, experimental)

| entity | | default |
|---|---|---|
| Mode | off, auto, cool, dry, heat, fan only, smart dry | **on** |
| Target temperature, Indoor temperature, Outdoor temperature | °C | **on** |
| Indoor humidity | % (models with a humidity sensor) | **on** |
| Fan speed | auto, high, medium, low, quiet | **on** |
| Power | binary sensor | **on** |
| Filter needs cleaning, Error code | diagnostic | **on** |
| Target humidity | % | off |
| Operating mode | the mode the unit is actually running | off |
| On timer, Off timer, On timer time, Off timer time | minutes | off |
| Fan speed, Vertical / Horizontal swing, Vertical / Horizontal louvre angle, Rate select, Dehumidify level, No wind sense, No wind sense 2, High temperature monitor status, Air monitor status, Area, Wind radar | raw | off |
| Eco, Purifier, Internal drying, Cool/heat sensing, Manual / Auto cleaning, AI learning, AI eco, High temperature monitor, Filter full, Circulation fan, Eco power saving, Energy save, Comfort airflow, Quick heating, Daily timer, Remote timer, Quick mode, Air monitor, Radar, Radar area A1–C3, Defrosting, Away mode, Air cleaning, Air cleaning running, UV-C, Gentle cooling, High temperature airflow, Manual defrost, Preheat setting, Preheating, Louvre removed | flags | off |

Flags from bytes 24–27 are only sent by newer units; on others they stay *unknown*.

### Refrigerator (0xCA, experimental)

| entity | | default |
|---|---|---|
| Cooling mode | normal, quick freezing, vegetables, chilled, thawing, hot food cooling, … | **on** |
| Room temperature | °C (the sensor outside the fridge) | **on** |
| Ice maker | running, water shortage, ice full, stopped | **on** |
| Fridge door, Freezer door, Ice compartment door, Vegetable drawer | binary sensors | **on** |
| Error code | diagnostic | **on** |
| Ice making mode | normal, quick, off | off |
| Fridge setting, Freezer setting, Power, Daily energy, Timer | raw | off |
| Eco, Power saving, Away power saving, Auto power saving, Auto power saving plus, Low temperature mode, Low power cooling, Vegetable sterilisation, UV blue LED, Control lock, Auto door opening, Demo mode, Forced defrost, Ice tray cleaning, Settings reset, Moisture mode, Pre-cooling, Defrosting | flags | off |

The app's tables do not give a scale for Power and Daily energy, or say what the fridge and
freezer settings map to.

### Microwave / steam oven range (0xBF, experimental)

| entity | | default |
|---|---|---|
| Status | off, idle, cooking, paused, step finished, finished, error | **on** |
| Time remaining | the unit is not stated in the app's tables; shown as seconds (unconfirmed) | **on** |
| Running, Door, Water tank needs refilling | binary sensors | **on** |
| Hot inside, Cooling down | binary sensors | **on** |
| Error code | diagnostic | **on** |
| Menu code, Recipe number, Step number | | off |
| Cooking time 1 / 2, Temperature or power 1 / 2 (manual menus), Cooking strength (other menus) | raw | off |
| Screen setting, Screen type, Screen level, Screen background, Display brightness, New menu announcement, Finish adjustment memory | raw | off |
| Paused, Display ready, Demo mode, Ready to receive recipe, High temperature setting / cooking, Ferment, thaw or bakery high temperature, Low-temperature steam high temperature, Remaining time shown, Finish / Remaining time / Temperature adjustable, Key / Completion / Alarm sound, Light when door opens / while preheating / while cooking | flags | off |

### Rice cooker (0xEA, experimental)

| entity | | default |
|---|---|---|
| Status | off, stopped, soaking, cooking rice, steaming, keeping warm, timer set, … | **on** |
| Time remaining | minutes | **on** |
| Finish time | timestamp while cooking or when a timer is set | **on** |
| Running | binary sensor | **on** |
| Kept warm too long, Error code | diagnostic | **on** |
| Course code, Recipe code, Rice variety | raw | off |
| Cooking time / temperature setting (some rice varieties), Cooking method, Rice hardness (the others) | raw | off |
| Water hardness input (level or value), Water hardness, Soak time, Pump / Process time correction 1–2, Additional correction 1–2 | raw | off |
| Accepts app commands | binary sensor | off |

### Type 0x51 sensor (experimental)

| entity | | default |
|---|---|---|
| Battery | normal, low, replace, … | **on** |
| Temperature (raw), Light (raw) | diagnostic; the scale is unknown | **on** |
| Device clock | the sensor's own clock | off |

For the oven, rice cooker and washers, Status shows **off** when the cloud reports the
appliance as off. For the others, entities become unavailable instead. A reply that cannot be
decoded never stops the integration: that appliance's entities stay unavailable and the reason
is logged at debug level.

Not exposed as sensors: fields that only appear in replies to control commands or in appliance-initiated
messages (for example the rice cooker's "set result"), and other status queries the app can
send (the fridge's custom-setting and weekly-reminder queries, the type 0x51 photo-mode query).
Polling sends only each type's base status query.

## Control (opt-in, use with caution)

**I have not tested any control command on real hardware.** The commands are written from the
IoLIFE app's own decoders. Only the air conditioner basics (power, mode, target temperature, fan,
swing, eco, purifier) were confirmed, by
[meitetu/Custom_Iolife_controller](https://github.com/meitetu/Custom_Iolife_controller) on one
RAS-G221E8P; this integration sends the same frames. Everything else may do nothing, do
something unexpected, or be refused by your model.

### How to turn it on

**Settings → Devices & services → Toshiba IoLIFE → Configure**:

1. **Control mode**: *Read-only (safe)* (the default) or *Allow control (use with caution)*.
   Choosing *Allow control* opens a confirmation step that explains the risks; you must tick
   *I understand*. If you do not, the integration stays read-only.
2. **Allow heating and cooking commands**: only shown once control is on, off by default, and
   behind its own confirmation step with a fire-risk warning. It covers sending a cooking
   program to the microwave / steam oven, setting the rice cooker's cooking end time, and
   starting or timing a washer cycle in any mode other than plain wash (wash and dry and dry
   do dry, and I treat the care modes as drying too, because some of their courses dry).

The integration reloads after each change. Going back to read-only removes the control
entities. Every command is logged as a warning (appliance name and command, no account details)
and is followed by a status refresh. A command is refused when the appliance did not answer
the last status query, because many commands repeat the current settings back to it. Control
entities have an `untested_control: true` attribute.

**Fire risk:** a heating appliance started remotely runs with nobody watching it. An empty or
wrongly loaded oven, something left inside, or lint in a dryer can start a fire. I found no
remote stop command for the oven or the rice cooker. Only allow heating if you will check the
appliance in person every time.

**Tip:** add `confirmation:` to dashboard buttons, so a stray tap does not send anything:

```yaml
type: button
entity: button.washer_pause_cycle
tap_action:
  action: perform-action
  perform_action: button.press
  target:
    entity_id: button.washer_pause_cycle
  confirmation:
    text: Pause the washer?
```

### Control entities

Settings that are rarely useful or raw are created **disabled**, like the sensors.

| appliance | entities | needs heating option |
|---|---|---|
| Washers (0xDB, 0xDA) | Buttons: Start cycle, Pause cycle, Cancel timer, Finish cycle. Time: Timer end time. Selects: Mode setting, Course setting, Default drying setting. Switches: Child lock, Buzzer, Auto tub clean, Rinse mode, Low noise, Energy saving, 15-minute hot water, Ultra-fine bubbles, Mould protection, Drain foam protection, Auto detergent / softener dosing, Moisturised finish (0xDB) or Single rinse (0xDA). Numbers: Dry finish / Spin speed adjustment (raw) | Start cycle and Timer end time, unless the selected mode is Wash |
| Air conditioner (0xAC) | Climate: power, HVAC mode (auto, cool, dry, heat, fan only), target temperature (16–30 °C in 0.5 °C steps), fan (auto, high, medium, low, quiet), swing (off, vertical, horizontal, both). Switches: Eco, Purifier, Internal drying, AI learning, Energy save, Comfort airflow, Away mode, Quick mode, Circulation fan, Eco power saving, Gentle cooling, High temperature airflow, Manual defrost, AI eco. Number: Target humidity setting. Button: Reset filter timer | no |
| Refrigerator (0xCA) | Selects: Cooling mode setting, Ice making mode setting. Switches: Eco, Power saving, Away power saving, Low temperature mode, Vegetable sterilisation, Auto power saving (plus), UV blue LED, Low power cooling, Control lock, Auto door opening, Demo mode, Forced defrost, Ice tray cleaning. Button: Reset settings | no |
| Microwave / steam oven (0xBF) | Numbers: Screen setting, New menu announcement, Finish adjustment memory (raw) | |
| | Numbers (local, send nothing): Cooking program menu code, recipe number, cooking time, temperature or power, strength. Button: Send cooking program (heating) | **yes** |
| Rice cooker (0xEA) | Number: Water hardness level setting (raw) | |
| | Time: Cooking end time (heating) | **yes** |
| Type 0x51 sensor | Buttons: Set clock to Home Assistant time, Take photo | no |

Not offered: the fridge and freezer temperature settings (the app's tables give no scale, and a
wrong value could spoil food), the rice cooker's full cooking settings, timers of the air
conditioner, and anything the app sends that has no status to read back. The air conditioner
beeps on every command (also seen by meitetu).

## Install

**With HACS (recommended):**

1. In HACS, open the ⋮ menu → **Custom repositories**, add
   `https://github.com/Greatdane/ha-toshiba-iolife` with type **Integration**.
2. Search HACS for **Toshiba IoLIFE**, download it, and restart Home Assistant.

**Manually:** copy `custom_components/toshiba_iolife` from the
[latest release](https://github.com/Greatdane/ha-toshiba-iolife/releases/latest) into your Home
Assistant `config/custom_components/`, then restart Home Assistant.

Home Assistant 2025.6 or later is needed (2026.3 or later to show the integration's icon).

## Setup

1. Go to **Settings → Devices & services → Add integration → Toshiba IoLIFE**, then sign in with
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
if you own one of the experimental types, with the
[share appliance data](https://github.com/Greatdane/toshiba-iolife-protocol/issues/new?template=appliance-data.yml)
form. A whole cycle, with what the app showed at the time, helps most. It is included in Home Assistant backups; turn it off
under **Settings → Devices & services → Toshiba IoLIFE → Configure**.

## Development

Tests run against a fake cloud: the washer tests use real captured replies, the experimental
types use synthetic replies built from the field tables. Decoders live in
`custom_components/toshiba_iolife/decoders/` (one module per type, no Home Assistant imports);
each also builds its control bodies. Frames are built only in `api.py`, and a control frame
only by `IoLifeClient.send_control`, which raises unless the client was created with control
enabled (and, for heating commands, heating enabled). Tests check that read-only mode sends
nothing but status queries, and that with heating off no heating frame can be sent. Run them with `pip install -r requirements_test.txt && pytest`.
