# tami4-primo-esphome

Local Home Assistant integration for the **Tami4 Primo** water bar (Strauss Water). An ESP32-C6 running ESPHome talks to the controller's service UART over four wires. No cloud and no Bluetooth module are involved, and the original controller, buttons and display keep working.

[עברית](README.he.md) · Full guide with the story behind it: [English](docs/full-guide.md), [עברית](docs/full-guide.he.md)

![A dose started from the phone through Home Assistant](images/demo.gif)

> **Tested on one unit only:** a Tami4 Primo made in May 2021, board `TP PCB MCU VER 7.0`, controller `T7`, firmware `V2.7.21 Sep 23 2019`. Other models and firmware versions may differ. The unit runs on mains power and holds water at 95 °C, so read [Safety](#safety) first.

## Features

| Area | What you get | Status |
| --- | --- | --- |
| Temperatures | Hot tank top and bottom, cold tank | Verified |
| Outputs | Heater, compressor, fan, valves, UV lamp, LEDs | Verified |
| Counters and info | Total water, errors, firmware version, self-test result, heater and compressor run time | Verified |
| Live events | Dispensing, valves, presses on the front buttons | Verified, needs DEBUG PRINTS on the unit |
| Control | Boil, cancel boil, dispense cold or hot water by amount in mL, stop | Works on the test unit |
| Apple Home | One accessory for all actions ("Quick Action") | Works on the test unit |
| Apple Home | Amount presets ("Amount Preset") | New, not tested on the unit yet |
| Not available | Warm (mixed) water, jug, settings such as cup size, target temperatures and child lock | Open |

## Safety

- **Mains voltage.** Unplug the unit before opening it. The controller board is low voltage, but there is 230 V inside the unit.
- **UV-C lamp.** It turns on about 9 seconds after power-up. Do not run the opened unit with the lamp exposed to your eyes.
- **Dry heater.** Keep the heater switch at the back off until the unit is connected to water and the hot tank is full.
- **Hot water from a distance.** Pouring near-boiling water with no cup in place is a scald hazard. It is not known whether the remote command respects the child lock. Remote dispensing is off until "Control Enabled" is turned on.
- **Empty line.** Never send the controller an empty line: it runs the previous command again.
- **Warranty.** Opening the unit and soldering to the board most likely voids the warranty. Use at your own risk. This project is not affiliated with or endorsed by Strauss Water.

## Hardware

| Part | Notes |
| --- | --- |
| ESP32-C6 development board | The firmware uses GPIO4 (receive) and GPIO5 (transmit) |
| XL4015 step-down module | Set to 5.0 V before the ESP is connected |
| Resistors | 2.2 kΩ, 10 kΩ, 1 kΩ |

**Where to buy:**

- [ESP32-C6 development board](https://s.click.aliexpress.com/e/_c4t7ZP6d)
- [XL4015 step-down module](https://s.click.aliexpress.com/e/_c3ToVF25)
- [Resistor kit](https://s.click.aliexpress.com/e/_c3t2vlYv)


Connection points on the controller board:

| Point | Signal | Idle voltage |
| --- | --- | --- |
| TP1 | TX1, transmit from the controller | 3.56 V |
| TP2 | RX1, receive at the controller | 3.36 V |
| TP7 | 12 V supply | Marked `+12V` |
| Mounting screw at the corner next to J1 | GND | 0 V |
| TP6 | VDD, 3.58 to 3.59 V | Not used |
| TP3, TP4, TP5 | Marked `H_UP`, `H_DN`, `C_DN`: sensor lines | Do not connect |

![The controller board with the four wires and the connection points marked](images/board-wires-annotated.jpg)

## Wiring

![Wiring diagram: four wires, three resistors, one step-down module](images/wiring.png)

| From | Through | To |
| --- | --- | --- |
| TP7 (+12 V) | XL4015 step-down module set to 5.0 V | 5V pin of the ESP |
| Corner screw (GND) | Negative input and output of the module | GND of the ESP |
| TP1 (TX1) | 2.2 kΩ in series, plus 10 kΩ from GPIO4 to ground | GPIO4 |
| GPIO5 | 1 kΩ in series | TP2 (RX1) |

UART settings: 115200 baud, 8 data bits, no parity, 1 stop bit.

- Do not power the ESP from TP6. 3.59 V is at the top of the ESP32-C6 supply range, and the controller's linear regulator was not designed for a Wi-Fi load.
- Use a step-down converter and set it before connecting the ESP. XL4015 modules arrive set to a high voltage.
- Do not plug USB into the ESP while the unit powers it. Update over OTA.

## Installation

1. In ESPHome, create a device for your ESP32-C6 board. Paste the content of [`esphome/tami4-primo.yaml`](esphome/tami4-primo.yaml) below the header that the wizard generated. The file starts at `uart:` and holds no Wi-Fi or API settings. A typical header (adjust it to your board):

   ```yaml
   esphome:
     name: tami4-primo
     friendly_name: Tami4 Primo

   esp32:
     board: esp32-c6-devkitc-1
     framework:
       type: esp-idf

   logger:

   api:
     encryption:
       key: !secret api_encryption_key

   ota:
     - platform: esphome
       password: !secret ota_password

   wifi:
     ssid: !secret wifi_ssid
     password: !secret wifi_password
   ```

2. Flash once over USB on the bench, before the ESP is connected to the unit.
3. Wire it as shown above and close the unit.
4. On the Tami, hold OK and BACK together for about 5 seconds to open the technician menu, and turn on DEBUG PRINTS. The polled values work without it. Live events and the usage counters need it.
5. Home Assistant finds the device through the ESPHome integration.
6. Before the first hot dose, turn on "Control Enabled" and run "Dispense Cold" once with a cup in place. The firmware uses that dose to check that the remote stop works.

Compiled and run with ESPHome 2026.11.2.

## Entities

| Kind | Entities |
| --- | --- |
| Actions | Boil Water, Cancel Boil, Dispense Cold, Dispense Hot, Stop Dispensing |
| Amount | Dispense Amount (30 to 2000 mL), Amount Preset |
| Apple Home | Quick Action, Amount Preset |
| Temperatures | Hot Tank Top Temperature, Hot Tank Bottom Temperature, Cold Tank Temperature |
| State | Dispensing, Controller Error, Controller Link, UV Ready, Heater Feedback, one binary sensor per controller output |
| Counters | Total Water Usage, Extra Hot Cycles, Heater Run Time, Compressor Run Time |
| Text | Controller Errors, Last Controller Event, Firmware Version, Self Test Results |
| Configuration | Control Enabled, Expert Mode, Dispense Flow Rate, Polling Enabled, Input Poll Interval |
| Tools | Controller Command, Send Controller Command, Last Command Result, Read All Parameters, Refresh All |

Dispensing by amount is timing: a start command, a wait of amount divided by flow rate, then a stop. The default flow rate is 2 L/min, which is what the controller itself assumes. Calibrate it in "Dispense Flow Rate".

## Safety mechanisms in the firmware

| Mechanism | What it does |
| --- | --- |
| Control Enabled | Must be on for remote dispensing. Off after every restart, and it turns itself off after 15 minutes without a manual command |
| Expert Mode | A second switch for commands whose names suggest a reset, an erase or a parameter write |
| Stop check | After every stop command the firmware checks that the outlet valves closed, and warns if they did not |
| Hot dispensing lock | "Dispense Hot" opens only after one cold dose has stopped properly since the last restart |
| 5 second cap | A dispense command typed by hand without an amount is stopped after 5 seconds |
| No empty line | After every command that is not a read, the firmware sends a harmless read at once |

## Apple Home

Through the Home Assistant HomeKit Bridge every entity becomes a separate accessory. Two `select` entities avoid a tile per button, because the bridge shows a select as one accessory with a switch per option.

- **Quick Action** offers the five actions. Choosing an option presses the matching button and the select returns to "Ready". While a dose is running, choosing a dispense option again stops the water.
- **Amount Preset** offers fixed amounts from 100 mL to 1000 mL. Choosing one writes it into "Dispense Amount" and never starts a dose. Edit the list in the option texts of the entity in the YAML.

In the bridge options, add the Select domain and pick these two entities. Remote dispensing still needs "Control Enabled".

## How it works

The controller exposes a text shell on its service UART. A command is a name followed by CR. The controller echoes it, prints reply lines and ends with `OK` or `ERROR <n>`. Its own `ls` command lists 53 commands. The firmware polls the read commands, parses the debug prints, and sends these control commands:

| Action | Command |
| --- | --- |
| Boil Water, Cancel Boil | `EH1`, `EH0` |
| Dispense Cold, Dispense Hot | `DCW`, `DHW`, then `STP` after the dose time |
| Stop Dispensing | `STP` |

The command table, the exact replies, the debug events of every front button and the counters are in [`docs/protocol.md`](docs/protocol.md).

## Known limitations

- Tested on one unit and one firmware version.
- The text replies and possible arguments of the control commands have not been examined. It is not known whether `DHW` respects the child lock.
- No command is known yet for the warm cup and the jug.
- The settings are not exposed. The controller has 94 parameters, 21 are identified, and the syntax of `GP` and `SP` is not known.
- "Amount Preset" has not run on the unit yet.

## Development

[`tools/tami4_harness_gen.py`](tools/tami4_harness_gen.py) is optional. It extracts the C++ snippets from the YAML, wraps them around a simulated controller and runs 21 test sections on a PC:

```sh
python3 tools/tami4_harness_gen.py esphome/tami4-primo.yaml harness.cpp
g++ -std=gnu++20 -fsanitize=address,undefined -o harness harness.cpp && ./harness
```

It needs PyYAML and a C++17 compiler. A good run ends with `ALL HARNESS CHECKS PASSED`. The simulator reproduces what was captured from the real controller. Its behaviour for the control commands is an assumption, so it tests the firmware's logic and not the controller.

## Contributing

Reports from other controller boards and firmware versions are welcome. Open an issue with the replies of `ver` and `ls`, and send only commands that your own unit lists.

## Documentation

- [Full guide](docs/full-guide.md) ([עברית](docs/full-guide.he.md)): the hardware in detail, photos of the build, and how the shell was found.
- [Protocol notes](docs/protocol.md): the shell, the command table, replies, events and counters.

## License

[MIT](LICENSE)
