# Tami4 Primo, local in Home Assistant: the full guide

English · [עברית](full-guide.he.md) · [Project README](../README.md)

This is the long version: the hardware, the wiring, how the controller's shell was found, and what was learned on the way. For installation in short, see the project README.

An ESP32-C6 running ESPHome, connected with four wires to the controller board of a Tami4 Primo water bar (Strauss Water), gives Home Assistant local monitoring and control. No cloud and no Strauss Bluetooth module are involved. The original controller, buttons and display keep working as before.

![A dose started from the phone through Home Assistant](../images/demo.gif)

[Full video, 25 seconds](../images/demo.mp4)

> Everything here was found and tested on **one machine**: a Tami4 Primo made in May 2021, controller "T7", firmware `V2.7.21 Sep 23 2019`. Other models and firmware versions may differ. Read [Safety](#safety) before you open anything.

## What it gives

| Capability | Status |
| --- | --- |
| Temperatures: hot tank top and bottom, cold tank | Verified |
| Output states: heater, compressor, fan, valves, UV lamp, LEDs | Verified |
| Total water counter, errors, firmware version, self-test result | Verified |
| Live events: dispensing, valves, presses on the front buttons | Verified, needs DEBUG PRINTS in the technician menu |
| Remote boil | Works on my unit |
| Dispensing cold or hot water by amount in mL, and stop | Works on my unit |
| One accessory in Apple Home (the "Quick Action" entity) | Works on my unit |
| Choosing the amount in Apple Home (the "Amount Preset" entity) | New, not tested on my unit yet |
| Warm (mixed) water remotely | Open |
| Settings: cup size, target temperatures, child lock | Open |

## Safety

This work happens inside an appliance that is connected to mains power and heats water to 95 °C. If you are not used to working with electricity, do not open it.

- **Mains voltage.** Unplug the unit before opening it. The controller board runs on low voltage, but there is 230 V inside the unit.
- **UV-C lamp.** It turns on about 9 seconds after power-up. Do not run the opened unit with the lamp exposed to your eyes.
- **Dry heater.** Keep the heater switch at the back off until the unit is connected to water and the hot tank is full.
- **Hot water from a distance.** Strauss's own app boils remotely but does not pour. Pouring near-boiling water with no cup in place is a scald hazard, and I have not checked whether the remote command bypasses the child lock. In this firmware remote dispensing sits behind a separate switch.
- **Destructive commands.** The controller's shell has commands such as `restore_factory_settings`, `reset`, `set_shipping_mode` and `set_production_mode`. I have not tried them, and the firmware blocks them by default.
- **Empty line.** Never send the controller an empty line. It runs the previous command again, which turns an innocent test tool into a hazard the moment the previous command was a dispense.
- **Warranty.** Opening the unit and soldering to the board most likely voids the manufacturer's warranty. This repository documents what worked on one machine. Use it at your own risk. It is not affiliated with or endorsed by Strauss Water.

## Hardware

The connection uses three test points and one screw on the controller board, all on the low-voltage side.

| Item | What I found |
| --- | --- |
| Unit | Tami4 Primo (Strauss Water), made in May 2021 |
| Controller board | `TP PCB MCU VER 7.0`, `002805 REV01` |
| Microcontroller | Microchip PIC18F87K22-I/PT, 20 MHz crystal |
| Controller firmware | `T7`, `V2.7.21 Sep 23 2019 17:12:21` |
| Board regulator (U7) | LM317BD2T, a linear regulator that outputs about 3.6 V |
| U4 | 74LVC541A, a buffer and not a communication chip |
| White 4-pin connector | The same four lines as the test points: VDD, TX1, RX1, GND |

Connection points, with the voltages I measured with a multimeter:

| Point | Signal | Idle voltage |
| --- | --- | --- |
| TP1 | TX1, transmit from the controller | 3.56 V |
| TP2 | RX1, receive at the controller | 3.36 V |
| TP7 | 12 V supply | Marked `+12V` on the board |
| Mounting screw at the corner next to J1 | GND | 0 V |
| TP6 | VDD, the controller's own supply. Not used | 3.58 to 3.59 V |
| TP3, TP4, TP5 | Marked `H_UP`, `H_DN` and `C_DN`. By their labels these are the temperature sensor lines. Nothing is connected to them | Not measured |

![The controller board with the four wires and the connection points marked](../images/board-wires-annotated.jpg)

The link is a plain UART: 115200 baud, 8 data bits, no parity, 1 stop bit.

The white connector is probably where the Bluetooth module sits in the Primo Connect model. I checked continuity between it and the test points and soldered to the test points, which is easier than soldering to the fine-pitch pins.

## Wiring

![Wiring diagram: four wires, three resistors, one step-down module](../images/wiring.png)

Four wires leave the controller board: 12 V and ground for power, and the two UART lines. The three resistors sit on the UART lines, right at the ESP.

| From | Through | To | Why |
| --- | --- | --- | --- |
| TP7 (+12 V) | XL4015 step-down module, set to 5.0 V | 5V pin of the ESP | The ESP draws hundreds of mA in transmit peaks, and the 12 V rail feeds it without loading the controller's regulator |
| Corner screw next to J1 (GND) | The negative input and output of the module | GND of the ESP | Common ground. The black wire is clamped under the screw |
| TP1 (TX1) | 2.2 kΩ in series, plus 10 kΩ from GPIO4 to ground | GPIO4, receive | Voltage divider: 3.56 V becomes about 2.9 V |
| GPIO5, transmit | 1 kΩ in series | TP2 (RX1) | Limits the current between the two boards |

The ESP32-C6 and the converter, back to back. One of the resistors is visible next to the ESP pins.

![The ESP32-C6 on the back of the XL4015 module, with the four wires to the controller board](../images/esp-converter-wired.jpg)

After insulation and hot glue:

![The module after gluing, connected to the controller board](../images/esp-converter-glued.jpg)

Important:

- **Do not power the ESP from TP6 (VDD).** 3.59 V is at the top of the ESP32-C6 supply range of 3.0 to 3.6 V, and the controller's linear regulator was not designed for a Wi-Fi load.
- **Set the converter before you connect the ESP.** XL4015 modules arrive set to a high voltage, and it takes more than ten turns counter-clockwise before the output starts to drop.
- **Do not plug USB into the ESP while the unit powers it.** Firmware updates go over OTA.

Assembly: the ESP sits back to back on the converter and is fixed with hot glue. Insulate well between the two boards, and keep the ESP antenna away from metal. Inside the closed unit my Wi-Fi signal is -38 dBm.

Inside the unit the module sits at the top, on the yellow insulation:

![The opened unit, with the module glued on top of the yellow insulation](../images/inside-unit.jpg)

## Firmware

[`esphome/tami4-primo.yaml`](../esphome/tami4-primo.yaml) holds everything that talks to the controller. It starts at `uart:`. Keep your own `esphome`, `esp32`, `logger`, `api`, `ota` and `wifi` blocks above it.

### Install

1. In ESPHome, create a device for your ESP32-C6 board and paste the content of `esphome/tami4-primo.yaml` below the header that the wizard generated. A typical header looks like this (not part of the tested file, adjust it to your board):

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

2. Flash it once over USB on the bench, before the ESP is connected to the unit. After that, update over OTA only.
3. Wire it as shown above and close the unit.
4. On the Tami, hold OK and BACK together for about 5 seconds to open the technician menu and turn on DEBUG PRINTS. The polled values (temperatures, outputs, errors, the water counter) work without it. Live events and the usage counters need it.
5. Home Assistant finds the device through the ESPHome integration.
6. Before the first hot dose: turn on "Control Enabled" and run "Dispense Cold" once with a cup in place. That is how the firmware checks that the remote stop works.

I compiled and ran it with ESPHome 2026.11.2.

### What the firmware does

- **One command at a time.** It sends a command, skips the echo, collects lines until `OK` or `ERROR`, and only then sends the next one.
- **Steady polling.** `temp` every 10 seconds, `input` every 5, errors every 30, the water counter every minute.
- **Parsing by content.** Every line is recognised by its structure and checked as a whole, so a damaged line never becomes a wrong value.
- **Never an empty line.** After every command that is not a read it sends `temp` at once, so that the command a stray CR could repeat is always harmless.
- **Sends only when the line is quiet.** It waits for 30 ms of silence before sending, so that the echo does not land inside a debug line.

### Safety mechanisms

| Mechanism | What it does |
| --- | --- |
| Control Enabled | A switch that must be on for remote dispensing. Off after every restart, and it turns itself off after 15 minutes without a manual command |
| Expert Mode | A second switch for commands whose names suggest a reset, an erase or a parameter write |
| Stop check | After every `STP` the firmware checks that the outlet valves closed, and warns if they did not |
| Hot dispensing lock | "Dispense Hot" opens only after one cold dose has stopped properly since the last restart |
| 5 second cap | A dispense command typed by hand without an amount is stopped after 5 seconds |

### Control commands

The control commands were picked from the controller's own `ls` table by their names and by the function names the controller prints:

| Action in Home Assistant | Command |
| --- | --- |
| Boil Water | `EH1` |
| Cancel Boil | `EH0` |
| Dispense Cold | `DCW`, then `STP` after the dose time |
| Dispense Hot | `DHW`, then `STP` after the dose time |
| Stop Dispensing | `STP` |

Dispensing by amount is timing: a start command, a wait of amount divided by flow rate, then `STP`. The flow rate can be calibrated in the "Dispense Flow Rate" entity. The default is 2 L/min, which is what the controller itself assumes.

### Main entities

| Kind | Entities |
| --- | --- |
| Actions | Boil Water, Cancel Boil, Dispense Cold, Dispense Hot, Stop Dispensing, Dispense Amount, Quick Action, Amount Preset |
| Temperatures | Hot Tank Top Temperature, Hot Tank Bottom Temperature, Cold Tank Temperature |
| State | Dispensing, Output Heater, Output Compressor, the valves, UV, Controller Link, Controller Error |
| Counters | Total Water Usage, Extra Hot Cycles, Heater Run Time, Compressor Run Time |
| Tools | Controller Command for a manual command, Last Command Result, Buttons Raw |

### Apple Home

Through the Home Assistant HomeKit Bridge every entity becomes a separate accessory, so five buttons become five tiles. Two `select` entities avoid that, because the bridge shows a select as one accessory with a switch per option:

- **Quick Action** offers the five actions. Choosing an option presses the matching button, with the same safety rules, and the select returns to "Ready" after a second. While a dose is running, choosing a dispense option again stops the water. This works on my unit.
- **Amount Preset** offers fixed amounts from 100 mL to 1000 mL. Choosing one writes it into "Dispense Amount" and never starts a dose. An amount typed in Home Assistant selects the matching preset, or "Custom" when there is none. The list is edited in one place in the YAML. This part is new and has not been tested on my unit yet.

To use them, add the Select domain in the bridge options and pick only these two entities. The amount is offered as presets because the bridge does not support number entities.

### Optional: the host test tool

[`tools/tami4_harness_gen.py`](../tools/tami4_harness_gen.py) is not needed to install or use anything. It is for people who change the YAML. It extracts the C++ snippets from the YAML, wraps them around a simulated controller and runs 21 test sections on a PC:

```sh
python3 tools/tami4_harness_gen.py esphome/tami4-primo.yaml harness.cpp
g++ -std=gnu++20 -fsanitize=address,undefined -o harness harness.cpp && ./harness
```

It needs PyYAML and a C++17 compiler. The last line of a good run is `ALL HARNESS CHECKS PASSED`. The simulator behaves like the real controller in what was captured (echo, a 29 character buffer, the empty line that repeats the previous command, the reply formats). Its behaviour for the control commands is an assumption, so it tests the firmware's logic and not the controller.

## The controller shell

The UART carries a simple text shell: send a command name and CR, and get text lines followed by `OK` or `ERROR <number>`.

- **Framing.** 115200 8N1, ASCII. A command ends with CR (0x0D). LF does not end a line.
- **Echo.** The controller echoes every byte it receives. The echo comes from the receive interrupt, so it can land in the middle of a debug line.
- **Length.** The line buffer takes 29 characters.
- **Reply.** Lines ending in `\r\n`, then `OK` or `ERROR <n>`. An unknown command returns `ERROR -123`.
- **Empty line.** A CR with no characters runs the previous command again. I saw it seven times in a row.

The `ls` command prints the controller's own table of 53 commands. The full table, the exact replies of the read commands, the debug events of every front button and the counters are in [`protocol.md`](protocol.md).

## How I got here

One command, `ls`, which prints every command the controller knows. It took hours of attempts to reach it, and most of them failed.

| Step | What I tried | What came out |
| --- | --- | --- |
| 1 | Identified the board, measured voltages, connected an ESP at 115200 | A boot banner: `T7`, `V2.7.21` |
| 2 | Sent text to the controller: `?`, `help`, `version`, `AT` | The controller echoes every byte and answers `ERROR -123` to everything |
| 3 | Changed settings from the unit's own menu, and ran a factory reset | Lines of the form `PARAMS: [number] name = value`. This identified 21 of 94 parameters |
| 4 | Analysed the Primo Connect app, versions 1.2.12 and 1.2.14 | The app speaks Bluetooth only. The UART protocol is not in it |
| 5 | Searched for documentation online and in the ha-tami4-primo project | Documentation of the Bluetooth protocol. Nothing about the internal UART |
| 6 | Technician menu: hold OK and BACK for about 5 seconds, then DEBUG PRINTS | Full telemetry: temperatures every 5 seconds, outputs every minute, live events |
| 7 | Characterised the command parser | A line ends with CR, a 29 character buffer, no backspace |
| 8 | The `ls` command | A table of 53 commands |
| 9 | The read commands from the table, one at a time | All of them answer in readable text and end with `OK` |
| 10 | Connected water and pressed every physical button | A code for every button, and the internal function names of every action |
| 11 | Control buttons in Home Assistant | Boil, and dispensing by amount |

What helped in the end was not guessing commands but listening to the controller: the technician menu, the debug prints and the `ls` command are tools the manufacturer left inside.

## What is verified, and what is open

Verified on my unit:

- The physical connection, the voltages and the UART settings.
- Nine read commands and the structure of their replies: `ls`, `temp`, `input`, `output`, `ver`, `get_wu`, `get_errors_bitmap`, `get_hwt_type` and `get_selftest_results`.
- The debug stream: button codes, event names and counters.
- The firmware compiles with ESPHome 2026.11.2 and runs inside the closed unit. Polling does not disturb the front buttons.
- A dose started from Home Assistant pours and stops by itself (see the video).
- The "Quick Action" entity shows up in Apple Home as one accessory.

Still open:

- The arguments of the control commands, if they take any, and whether `DHW` respects the child lock.
- A command for the warm cup and for the jug.
- The settings (cup size, target temperatures, child lock). The controller has 94 parameters, 21 of them are identified, and the syntax of `GP` and `SP` is not known yet.
- How the end of a boil cycle looks in the debug stream.
- What `get_errors_bitmap` prints when there is a real fault.
- The relation between the inlet counter and the litre counter (divide by 30) rests on a single data point.
- Other models and firmware versions have not been checked.

If you have a different controller or version: start with `ver` and `ls`, compare with the table in `protocol.md`, and send only commands that your own unit lists.

## License

[MIT](../LICENSE).
