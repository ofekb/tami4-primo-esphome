# The service UART of the Tami4 Primo controller

Captured on one unit: controller "T7", firmware `V2.7.21 Sep 23 2019 17:12:21`, board `TP PCB MCU VER 7.0`. Everything below is what that unit printed. Where something is an interpretation, it says so.

## Line settings

115200 baud, 8 data bits, no parity, 1 stop bit, ASCII. TX1 idles at 3.56 V, so a 3.3 V input needs a divider.

## The shell

| Property | Observed behaviour |
| --- | --- |
| Terminator | CR (0x0D) ends a command. LF does not |
| Echo | Every received byte is echoed. The echo comes from the receive interrupt and can land inside a debug line |
| Line buffer | 29 characters are accepted and echoed. There is no backspace |
| Reply | `\r\n`, then zero or more lines ending in `\r\n`, then `OK\r\n` or `ERROR <n>\r\n` |
| Unknown command | `ERROR -123` |
| Empty line | A bare CR runs the previous command again (seen seven times in a row). After boot, or after an invalid line, it returns `ERROR -123` |

The empty-line behaviour matters for safety. A tool that sends a CR "to flush the line" will repeat whatever ran last, including a dispense command.

## The command table (`ls`)

`ls` prints the number of commands and then one row per command:

```text
53
 0,                      GPL
 1,                       GP
 2,                       SP
 ...
```

The full list, in table order:

| # | Command | # | Command | # | Command |
| --- | --- | --- | --- | --- | --- |
| 0 | `GPL` | 18 | `GFL` | 36 | `hot` |
| 1 | `GP` | 19 | `VER` | 37 | `cold` |
| 2 | `SP` | 20 | `EH1` | 38 | `mix` |
| 3 | `RP` | 21 | `EH0` | 39 | `ex` |
| 4 | `RPL` | 22 | `SMX` | 40 | `ver` |
| 5 | `GC` | 23 | `SMN` | 41 | `get_hwt_type` |
| 6 | `GCL` | 24 | `GCS` | 42 | `get_errors_bitmap` |
| 7 | `RCL` | 25 | `GHS` | 43 | `get_wu` |
| 8 | `RC` | 26 | `HTS` | 44 | `restore_factory_settings` |
| 9 | `PD` | 27 | `UVS` | 45 | `set_language` |
| 10 | `NM` | 28 | `IVS` | 46 | `set_shipping_mode` |
| 11 | `SM` | 29 | `CVS` | 47 | `set_production_mode` |
| 12 | `ST` | 30 | `HVS` | 48 | `manual_press` |
| 13 | `DCW` | 31 | `GCH` | 49 | `testing_mode` |
| 14 | `DHW` | 32 | `ls` | 50 | `reset` |
| 15 | `CP0` | 33 | `temp` | 51 | `set_debug_mode` |
| 16 | `CP1` | 34 | `input` | 52 | `get_selftest_results` |
| 17 | `STP` | 35 | `output` | | |

Only the read commands in the next section have been run and understood. For most of the others neither the arguments nor the exact effect is known. A guess from the names alone: a leading G reads, S writes, R resets, and P, C and L stand for parameter, counter and list.

## Verified read commands

Replies exactly as captured (`\r\n` shown as line breaks, the closing `OK` omitted):

```text
> temp
HT= 37, HB= 37, CB= 14

> ver
T7
 V2.7.21 Sep 23 2019 17:12:21

> get_wu
Water Usage        10627

> get_errors_bitmap
(one empty line when there are no errors)

> get_hwt_type
Hot Tank Plastic

> get_selftest_results
Done   Tests: 01FFFFFF
Passed Tests: 01FFFFFF
Failed Tests:

> output
Outputs: 0,   UV_DRIVE,1
 1,        FAN,0
 2, COMPRESSOR,0
 3,     HEATER,0
 4, COLD_VALVE,0
 5,  HOT_VALVE,0
 6,INLET_VALVE,0
 7,    LCDBKLT,0
 8,   FEEDLINE,0
 9,       LED0,0
 ... up to 16,       LED7

> input
A2D: HT= 908, HB= 912, CB= 635
Buttons:    0
Inputs: UV_POS=1, UV_READY=1, HEATER_FEEDBACK=0
Outputs: ... (the same rows as "output")
```

`HT` and `HB` are the top and bottom sensors of the hot tank and `CB` is the cold tank, in degrees Celsius. The `A2D` values are the raw readings of the same three sensors. `get_wu` is in litres (see the counters below).

## Front buttons

`Buttons:` in the `input` reply is a decimal bit mask of the physical front buttons. It shows the raw state even while the controller is ignoring presses.

| Button | Code | Behaviour |
| --- | --- | --- |
| Cold | 1 | Pours while held |
| Hot | 2 | Pours while held |
| Extra hot (boil) | 4 | Acts when the button is released |
| Warm (mixed) | 8 | One touch, a fixed dose. Another press stops it |
| Jug | 16 | One touch, 30 seconds. Another press stops it |

## Debug prints

In the technician menu (hold OK and BACK together for about 5 seconds) there is a DEBUG PRINTS option. With it on, the controller prints on the same UART:

- `[PERIODIC_TEMP] HT= .., HB= .., CB= ..` every 5 seconds.
- A block headed `********** [PERIODIC IO PRINTS] ***********` about once a minute, with the same rows as `input`.
- Live event lines of the form `DBG:<TAB><MODULE>: text`.

After power-up the controller prints a banner: `T7`, ` V2.7.21 ...`, `Parameter Count: 94`, `Plastic Hot Tank`, `Energy Saving ON`, `Heater Feedback OFF`, `HEATER: Powerup delay 30`, `System POST...`.

### Event sequences

The lines below are the controller's own text, in the order they were printed. The `DBG:<TAB>` prefix is left out.

Hot button, held and released:

```text
MMI: Hot button is pressed, start dispensing
WD: StartHotWaterDispensing
HWT: Set Dispense Heating
WD: Started hot dispensing ...
HOT VALVE: Opened
INLET VALVE: Opened
MMI: Hot button is released, stop dispensing water
WD: StopWaterDispensing
INLET VALVE: Closed
HOT VALVE: Closed
WD: Hot dispensing done
WD: HOT Water usage:165405
WD: INLET Water usage:318882
WD: Num of Extra hot cycles:5722
WD: HEATING 70-80 GRADIENT:26
WD: HEATER Usage:17946972
MMI: Buttons disable released
```

Cold button, held and released:

```text
MMI: Cold button is pressed, start timing
MMI: Cold button is pressed, start water
WD: StartColdWaterDispensing
WD: Started cold dispensing ...
CWT: Disable cold water gradient calculation
COLD VALVE: Opened
MMI: Cold button is released, stop dispensing water
WD: StopWaterDispensing
INLET VALVE: Closed
COLD VALVE: Closed
WD: Cold dispensing done
WD: COLD Water usage:153479
WD: INLET Water usage:318886
WD: Num of Cold dispensings:23036
WD: COOLING GRADIENT:384
WD: Compressor Usage:10833241
```

Extra hot (boil):

```text
MMI: EXHOT BTN PRESSED
MMI: EXHOT BTN RELEASED
MMI: Extra hot button is pressed
MMI: preEh : 1
HWT: Set Manual Heating
HWT: Enable Extra Hot mode
HEATER: ON with power 10
```

Warm (mixed) cup: the cold valve opens first, then the hot valve takes over.

```text
MMI: Warm button is pressed, start dispensing
WD: StartWarmWaterDispensing
WD: Te - SWD
WD: StartColdWaterDispensing
COLD VALVE: Opened
WD: StartHotWaterDispensing
WD: Started hot dispensing ...
HOT VALVE: Opened
COLD VALVE: Closed
```

Jug:

```text
MMI: Jug button is pressed, start dispensing jug
WD: DispenseColdWaterJug
```

During a boil cycle the controller blocks hot dispensing while the bottom of the tank is too cold, and releases it again. In my log this happened at 69 and 70 degrees (one observation):

```text
HWT: Manual Heating, DisableHotWaterDispensing, top temp is OK, bottom temp is too low
HWT: TopSensor=93
HWT: ButtomSensor=69
HWT: Manual Heating, EnableHotWaterDispensing, Top&Bottom temp OK for dispensing
HWT: TopSensor=94
HWT: ButtomSensor=70
```

### What the logs showed

- **Valve order.** On start the outlet valve opens first and the inlet valve after it. On stop the inlet closes first and the outlet about 0.3 seconds later.
- **Lock-out after a dose.** For about two seconds after every dose the controller ignores presses. The line `MMI: Buttons disable released` marks the end of that window.
- **The hot tank fills from the bottom.** During a hot dose the bottom sensor drops while the top one stays at 95 degrees.

## Counters

Printed after every dose:

| Line | Meaning |
| --- | --- |
| `WD: HOT Water usage:` | Hot dispensing counter |
| `WD: COLD Water usage:` | Cold dispensing counter |
| `WD: INLET Water usage:` | Inlet valve counter, about one count per second of open valve |
| `WD: Num of Extra hot cycles:` | Number of boil cycles |
| `WD: Num of Cold dispensings:` | Number of cold doses |
| `WD: HEATER Usage:` | Heater run time in seconds |
| `WD: Compressor Usage:` | Compressor run time in seconds |
| `WD: HEATING 70-80 GRADIENT:`, `WD: COOLING GRADIENT:` | Internal gradient values, meaning not known |

`get_wu` equals the inlet counter divided by 30 (10629 against 318877, one data point). So the controller assumes a flow of 2 L/min, the unit of `get_wu` is litres, and 200 mL is about 6 seconds of open valve. The firmware in this repository uses the same model for dosing.

## Parameters

The banner reports `Parameter Count: 94`. Changing a setting from the unit's own menu prints a line of the form `PARAMS: [number] name = value`, which identified 21 of the parameters. The syntax of the `GP` and `SP` commands is not known yet.

## Control commands used by the firmware

Chosen from the `ls` table by their names and by the function names in the events above: `EH1` and `EH0` (extra hot on and off), `DCW` and `DHW` (dispense cold and hot water), `STP` (stop). A dose started with them pours and stops on my unit. Their text replies, any arguments they take, and whether `DHW` respects the child lock have not been examined yet.

## Rules I kept while exploring

- Only commands that the unit itself lists in `ls`, one at a time, each understood before the next.
- Never an empty line.
- No dispensing or heating while the unit is not connected to water.
- The commands whose names suggest a reset, an erase, a parameter write or a factory mode were never sent.
