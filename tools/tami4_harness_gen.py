#!/usr/bin/env python3
"""Extract the C++ lambda bodies from tami4-primo.yaml and wrap them into a
host-side test harness, so that exactly the shipped code is compiled and run
against a simulated controller.

The simulated controller reproduces what was captured from the real device on
2026-12-08: byte echo, CR as terminator, a 29 character line buffer, the reply
framing of the verified read commands, "ERROR -123" for unknown lines, and the
re-execution of the previous command by an empty line.

Usage:
  python3 tami4_harness_gen.py tami4-primo.yaml harness.cpp
  g++ -std=gnu++20 -fsanitize=address,undefined -o harness harness.cpp && ./harness

Needs PyYAML and a C++17 (or newer) compiler. The last line of a good run is
"ALL HARNESS CHECKS PASSED".
"""
import re
import sys

import yaml

src_path, out_path = sys.argv[1], sys.argv[2]


class Loader(yaml.SafeLoader):
    """SafeLoader plus ESPHome's "!lambda" tag (a templated value)."""


Loader.add_constructor("!lambda", lambda loader, node: {"lambda": loader.construct_scalar(node)})

with open(src_path) as f:
    cfg = yaml.load(f, Loader=Loader)

# ---- structure checks on the YAML itself ----
assert cfg["uart"][0]["baud_rate"] == 115200
assert cfg["uart"][0]["rx_pin"] == "GPIO4" and cfg["uart"][0]["tx_pin"] == "GPIO5"
assert "debug" not in cfg["uart"][0]
assert "script" not in cfg
assert cfg["text"][0]["max_length"] == 29
sw = {s["id"]: s for s in cfg["switch"]}
assert sw["polling_enabled"]["restore_mode"] == "ALWAYS_ON"
assert sw["control_enabled"]["restore_mode"] == "ALWAYS_OFF"
assert sw["expert_mode"]["restore_mode"] == "ALWAYS_OFF"
buttons = [b.get("name") for b in cfg["button"]]
assert buttons == ["Boil Water", "Cancel Boil", "Stop Dispensing", "Dispense Cold", "Dispense Hot",
                   "Read All Parameters", "Send Controller Command", "Refresh All",
                   "List Controller Commands", "Print Last Reply", "Dump Parameter Table", "Restart ESP"], buttons
button_lambda = {b["name"]: b["on_press"][0]["lambda"] for b in cfg["button"] if "on_press" in b}
# The main controls must be plain entities (no category), so that they show up
# as "Controls" on the Home Assistant device page.
for name in ("Boil Water", "Cancel Boil", "Stop Dispensing", "Dispense Cold", "Dispense Hot"):
    assert "entity_category" not in next(b for b in cfg["button"] if b["name"] == name)

# ---- the two selects that exist for Apple Home ----
# The Home Assistant HomeKit Bridge shows a select as one accessory with a
# switch per option. "Quick Action" presses the control buttons, "Amount
# Preset" writes fixed amounts into "Dispense Amount".
btn_by_id = {b["id"]: b["name"] for b in cfg["button"] if "id" in b}
assert sorted(btn_by_id.values()) == sorted(
    ["Boil Water", "Cancel Boil", "Stop Dispensing", "Dispense Cold", "Dispense Hot"]), btn_by_id
selects = {e["id"]: e for e in cfg["select"]}
assert sorted(selects) == ["amount_preset", "quick_action"], sorted(selects)
for e in selects.values():
    assert e["platform"] == "template" and e["optimistic"] is True and e["restore_value"] is False
    assert "set_action" not in e and "entity_category" not in e
    assert e["initial_option"] == e["options"][0] and len(e["options"]) == len(set(e["options"]))
sel_qa, sel_ap = selects["quick_action"], selects["amount_preset"]
assert sel_qa["name"] == "Quick Action" and sel_qa["options"] == [
    "Ready", "Boil Water", "Cancel Boil", "Dispense Cold", "Dispense Hot", "Stop Dispensing"], sel_qa["options"]
# "Quick Action" holds nothing but presses of the five control buttons, and
# its last block returns it to "Ready".
qa_steps = sel_qa["on_value"]["then"]
for step in qa_steps[:-1]:
    assert list(step) == ["if"] and len(step["if"]["then"]) == 1, step
    assert list(step["if"]["then"][0]) == ["button.press"], step
    assert step["if"]["then"][0]["button.press"] in btn_by_id, step
assert qa_steps[-1]["if"]["condition"]["lambda"].strip() == "return i != 0;"
assert [list(a)[0] for a in qa_steps[-1]["if"]["then"]] == ["delay", "select.set_index"]
assert qa_steps[-1]["if"]["then"][1]["select.set_index"] == {"id": "quick_action", "index": 0}
# "Amount Preset": "Custom" first, then "<number> mL" inside the limits of
# "Dispense Amount".
num_dose = next(n for n in cfg["number"] if n["id"] == "dose_ml")
assert sel_ap["name"] == "Amount Preset" and sel_ap["options"][0] == "Custom"
preset_ml = []
for text in sel_ap["options"][1:]:
    m = re.fullmatch(r"([1-9]\d*) mL", text)
    assert m, "a preset must read '<number> mL': %r" % text
    value = int(m.group(1))
    assert num_dose["min_value"] <= value <= num_dose["max_value"], text
    assert value % num_dose["step"] == 0, text
    preset_ml.append(value)
assert preset_ml, "no presets"

# Every id used in a lambda must be declared, and every declared id must be unique.
declared = [g["id"] for g in cfg["globals"]]
for section in ("uart", "text", "number", "switch", "button", "select", "text_sensor", "sensor", "binary_sensor"):
    declared += [e["id"] for e in cfg[section] if "id" in e]
assert len(declared) == len(set(declared)), "duplicate id"
names = []
for section in ("text", "number", "switch", "button", "select", "text_sensor", "sensor", "binary_sensor"):
    names += [e["name"] for e in cfg[section]]
assert len(names) == len(set(names)), "duplicate entity name"

lambdas = {
    "L_engine": cfg["interval"][0]["then"][0]["lambda"],
    "L_print": cfg["interval"][1]["then"][0]["lambda"],
    "L_btn_send": button_lambda["Send Controller Command"],
    "L_btn_refresh": button_lambda["Refresh All"],
    "L_btn_ls": button_lambda["List Controller Commands"],
    "L_btn_print": button_lambda["Print Last Reply"],
    "L_btn_dump": button_lambda["Dump Parameter Table"],
    "L_btn_boil": button_lambda["Boil Water"],
    "L_btn_boil_cancel": button_lambda["Cancel Boil"],
    "L_btn_stop": button_lambda["Stop Dispensing"],
    "L_btn_cold": button_lambda["Dispense Cold"],
    "L_btn_hot": button_lambda["Dispense Hot"],
    "L_btn_gpl": button_lambda["Read All Parameters"],
}
assert cfg["interval"][0]["interval"] == "10ms" and cfg["interval"][1]["interval"] == "100ms"

used = set()
for body in lambdas.values():
    used |= set(re.findall(r"\bid\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)", body))
missing = used - set(declared)
assert not missing, "ids used but not declared: %s" % sorted(missing)
unused = set(g["id"] for g in cfg["globals"]) - used
assert not unused, "globals never used: %s" % sorted(unused)

# No lambda may contain a bare CR write: the only write goes through "wire".
assert sum(body.count("write_array") for body in lambdas.values()) == 1
for body in lambdas.values():
    for i, line in enumerate(body.splitlines()):
        assert "\t" not in line, "tab in lambda"
        assert all(ord(ch) < 128 for ch in line), "non-ASCII in lambda: %r" % line

# Globals are generated from the YAML so that the harness cannot drift.
global_decls = []
for g in cfg["globals"]:
    global_decls.append("static %s %s = %s;" % (g["type"], g["id"], g["initial_value"]))

def ids(section, platform="template"):
    return [e["id"] for e in cfg[section] if e.get("platform") == platform and "id" in e]

entity_decls = [
    "static Text %s;" % ", ".join(ids("text")),
    "static Number %s;" % ", ".join("%s{%s}" % (n["id"], n["initial_value"]) for n in cfg["number"]),
    "static Select %s;" % ", ".join(e["id"] for e in cfg["select"]),
    "static TextSensor %s;" % ", ".join(ids("text_sensor")),
    "static Sensor %s;" % ", ".join(ids("sensor")),
    "static Bin %s;" % ", ".join(ids("binary_sensor")),
]
for s in cfg["switch"]:
    entity_decls.append("static Switch %s{%s};" % (s["id"], "true" if s["restore_mode"] == "ALWAYS_ON" else "false"))
num = cfg["number"][0]
assert num["id"] == "input_poll_s" and num["initial_value"] == 5

# ---- the automations of the selects and of "Dispense Amount", for the host ----
# Each ESPHome action becomes one host statement. The lambdas are pasted as
# they stand in the YAML; "x" and "i" are the trigger arguments.
BTN_FUNC = {"Boil Water": "L_btn_boil", "Cancel Boil": "L_btn_boil_cancel", "Stop Dispensing": "L_btn_stop",
            "Dispense Cold": "L_btn_cold", "Dispense Hot": "L_btn_hot"}
auto_lambdas = []


def delay_ms(text):
    m = re.fullmatch(r"(\d+)(ms|s)", str(text))
    assert m, text
    return int(m.group(1)) * (1000 if m.group(2) == "s" else 1)


def templ(value, ctype):
    """A templatable value: a constant, or {"lambda": body}."""
    if isinstance(value, dict):
        assert list(value) == ["lambda"], value
        auto_lambdas.append(value["lambda"])
        return "[=]() -> %s {\n%s\n}()" % (ctype, value["lambda"])
    return str(value)


def emit_actions(actions, depth):
    """Host code for a list of actions. A delay defers the rest of its list."""
    pad = "  " * depth
    out = []
    for k, act in enumerate(actions):
        assert len(act) == 1, act
        (kind, arg), = act.items()
        if kind == "if":
            assert sorted(arg) == ["condition", "then"] and list(arg["condition"]) == ["lambda"], arg
            auto_lambdas.append(arg["condition"]["lambda"])
            out.append("%sif ([=]() -> bool {\n%s\n%s}()) {" % (pad, arg["condition"]["lambda"], pad))
            out += emit_actions(arg["then"], depth + 1)
            out.append(pad + "}")
        elif kind == "button.press":
            out.append("%s%s();" % (pad, BTN_FUNC[btn_by_id[arg]]))
        elif kind == "delay":
            out.append("%sdefer_ms(%d, [=]() {" % (pad, delay_ms(arg)))
            out += emit_actions(actions[k + 1:], depth + 1)
            out.append(pad + "});")
            break
        elif kind == "select.set_index":
            assert sorted(arg) == ["id", "index"] and arg["id"] in selects, arg
            out.append("%s%s.set_index(%s);" % (pad, arg["id"], templ(arg["index"], "size_t")))
        elif kind == "number.set":
            assert sorted(arg) == ["id", "value"] and arg["id"] == "dose_ml", arg
            out.append("%s%s.set(%s);" % (pad, arg["id"], templ(arg["value"], "float")))
        else:
            raise AssertionError("action not known to the harness: %s" % kind)
    return out


def enum_names(prefix, options):
    return ", ".join("%s_%s = %d" % (prefix, re.sub(r"[^A-Z0-9]+", "_", o.upper()).strip("_"), k)
                     for k, o in enumerate(options))


def quoted(options):
    return ", ".join('"%s"' % o for o in options)


auto_cpp = ["", "// Automations of the selects and of \"Dispense Amount\", generated from the YAML."]
auto_cpp.append("enum { %s };" % enum_names("QA", sel_qa["options"]))
auto_cpp.append("enum { %s };" % enum_names("AP", sel_ap["options"]))
auto_cpp.append("static const int preset_ml[] = {0, %s};" % ", ".join(str(v) for v in preset_ml))
for name, steps in (("quick_action", sel_qa["on_value"]["then"]), ("amount_preset", sel_ap["on_value"]["then"])):
    auto_cpp.append("static void %s_on_value(const std::string &x, size_t i) {" % name)
    auto_cpp.append("  (void) x; (void) i;")
    auto_cpp += emit_actions(steps, 1)
    auto_cpp.append("}")
auto_cpp.append("static void dose_ml_on_value(float x) {")
auto_cpp.append("  (void) x;")
auto_cpp += emit_actions(num_dose["on_value"]["then"], 1)
auto_cpp.append("}")
auto_cpp += [
    "static void wire_automations() {",
    "  quick_action.options = {%s};" % quoted(sel_qa["options"]),
    "  quick_action.on_value = quick_action_on_value;",
    "  amount_preset.options = {%s};" % quoted(sel_ap["options"]),
    "  amount_preset.on_value = amount_preset_on_value;",
    "  dose_ml.min_v = %s; dose_ml.max_v = %s;" % (num_dose["min_value"], num_dose["max_value"]),
    "  dose_ml.on_value = dose_ml_on_value;",
    "}",
]
# The same rules as for the other lambdas: plain ASCII, no tabs, known ids.
for body in auto_lambdas:
    for line in body.splitlines():
        assert "\t" not in line and all(ord(ch) < 128 for ch in line), "bad character in lambda: %r" % line
    unknown = set(re.findall(r"\bid\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)", body)) - set(declared)
    assert not unknown, "ids used but not declared: %s" % sorted(unknown)

PRELUDE = r'''
// Generated file: host-side harness around the ESPHome lambdas.
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <functional>
#include <string>
#include <vector>

static uint32_t now_ms = 1000;
static uint32_t millis() { return now_ms; }

// The "delay" action of an automation: the rest of the action list runs later.
struct Deferred { uint32_t at; std::function<void()> fn; };
static std::vector<Deferred> deferred_actions;
static void defer_ms(uint32_t ms, std::function<void()> fn) { deferred_actions.push_back({now_ms + ms, fn}); }
static void run_deferred() {
  for (size_t k = 0; k < deferred_actions.size();) {
    if ((int32_t) (now_ms - deferred_actions[k].at) >= 0) {
      auto fn = deferred_actions[k].fn;
      deferred_actions.erase(deferred_actions.begin() + (long) k);
      fn();
    } else {
      k++;
    }
  }
}
// Automations that set each other's entities must come to rest. A loop would
// nest without end, so the nesting depth is checked.
static int automation_depth = 0;
struct DepthGuard {
  DepthGuard() { if (++automation_depth > 8) { printf("AUTOMATION LOOP\n"); abort(); } }
  ~DepthGuard() { automation_depth--; }
};

static std::vector<std::string> log_lines;
static bool echo_logs = true;
#define LOGX(lvl, tag, fmt, ...) do { char _b[1024]; snprintf(_b, sizeof(_b), "[" lvl "][%s] " fmt, tag, ##__VA_ARGS__); \
  log_lines.push_back(_b); if (echo_logs) printf("%8u %s\n", (unsigned) now_ms, _b); } while (0)
#define ESP_LOGI(tag, fmt, ...) LOGX("I", tag, fmt, ##__VA_ARGS__)
#define ESP_LOGW(tag, fmt, ...) LOGX("W", tag, fmt, ##__VA_ARGS__)
#define ESP_LOGD(tag, fmt, ...) LOGX("D", tag, fmt, ##__VA_ARGS__)
#define ESP_LOGV(tag, fmt, ...) do { char _b[1024]; snprintf(_b, sizeof(_b), "[V][%s] " fmt, tag, ##__VA_ARGS__); log_lines.push_back(_b); } while (0)

// ---------------------------------------------------------------------------
// Simulated Tami4 controller shell (behaviour captured from the real device).
// ---------------------------------------------------------------------------
static std::string dev_buf;                  // line buffer, 29 characters at most
static std::string dev_prev;                 // previous line, run again by an empty line
static std::deque<uint8_t> dev_to_esp;       // bytes on their way to the ESP
static std::vector<std::string> dev_executed;  // every line the shell executed
static bool dev_dead = false;                // unpowered controller: no echo, no reply
static bool dev_hold = false;                // replies are held back (late answers)
static std::string dev_held;
static int dev_fakeact_runs = 0;             // executions of the test-only "actuating" command
static std::string dev_errors;               // text line of the get_errors_bitmap reply
static int dev_wu = 10627;
static std::string dev_before_reply;         // printed between the echo and the next reply
static std::string dev_collide_head, dev_collide_tail;  // debug line that is cut by the echo

static void dev_emit(const std::string &s) { for (unsigned char c : s) dev_to_esp.push_back(c); }

static const char *const LS_NAMES[] = {
    "GPL", "GP", "SP", "RP", "RPL", "GC", "GCL", "RCL", "RC", "PD", "NM", "SM", "ST", "DCW", "DHW", "CP0", "CP1",
    "STP", "GFL", "VER", "EH1", "EH0", "SMX", "SMN", "GCS", "GHS", "HTS", "UVS", "IVS", "CVS", "HVS", "GCH", "ls",
    "temp", "input", "output", "hot", "cold", "mix", "ex", "ver", "get_hwt_type", "get_errors_bitmap", "get_wu",
    "restore_factory_settings", "set_language", "set_shipping_mode", "set_production_mode", "manual_press",
    "testing_mode", "reset", "set_debug_mode", "get_selftest_results"};

// The effect of DCW / DHW / STP / EH1 / EH0 below is ASSUMED from their names.
// It has not been observed on the device yet and only exercises the engine.
static int sim_valve = 0;                    // 0 closed, 1 cold open, 2 hot open
static bool sim_stp_broken = false;          // STP answers OK but the valve stays open
static bool sim_dose_error = false;          // DCW / DHW answer with an error
static bool sim_no_dbg = false;              // DEBUG PRINTS switched off

static std::string output_rows() {
  std::string s = "Outputs: 0,   UV_DRIVE,1\r\n 1,        FAN,0\r\n 2, COMPRESSOR,0\r\n 3,     HEATER,0\r\n";
  s += std::string(" 4, COLD_VALVE,") + (sim_valve == 1 ? "1" : "0") + "\r\n";
  s += std::string(" 5,  HOT_VALVE,") + (sim_valve == 2 ? "1" : "0") + "\r\n";
  s += std::string(" 6,INLET_VALVE,") + (sim_valve != 0 ? "1" : "0") + "\r\n";
  s += " 7,    LCDBKLT,0\r\n 8,   FEEDLINE,0\r\n 9,       LED0,0\r\n"
       "10,       LED1,0\r\n11,       LED2,1\r\n12,       LED3,1\r\n13,       LED4,1\r\n14,       LED5,1\r\n"
       "15,       LED6,0\r\n16,       LED7,1\r\n";
  return s;
}

static void dev_run(const std::string &cmd) {
  dev_executed.push_back(cmd);
  std::string r = dev_before_reply + "\r\n";
  dev_before_reply.clear();
  char tmp[96];
  if (cmd == "temp") r += "HT= 37, HB= 37, CB= 14\r\nOK\r\n";
  else if (cmd == "input") r += std::string("A2D: HT= 908, HB= 912, CB= 635\r\nButtons:    0\r\n"
                                            "Inputs: UV_POS=1, UV_READY=1, HEATER_FEEDBACK=0\r\n") + output_rows() + "OK\r\n";
  else if (cmd == "output") r += output_rows() + "OK\r\n";
  else if (cmd == "DCW" || cmd == "DHW" || cmd == "DCW 100") {
    if (sim_dose_error) r += "ERROR -5\r\n";
    else {
      sim_valve = (cmd == "DHW") ? 2 : 1;
      r += "OK\r\n";
      if (!sim_no_dbg) r += (sim_valve == 1)
          ? "DBG:\tWD: StartColdWaterDispensing\r\nDBG:\tWD: Started cold dispensing ...\r\nDBG:\tCOLD VALVE: Opened\r\nDBG:\tINLET VALVE: Opened\r\n"
          : "DBG:\tWD: StartHotWaterDispensing\r\nDBG:\tWD: Started hot dispensing ...\r\nDBG:\tHOT VALVE: Opened\r\nDBG:\tINLET VALVE: Opened\r\n";
    }
  }
  else if (cmd == "STP") {
    r += "OK\r\n";
    if (sim_valve != 0 && !sim_stp_broken) {
      if (!sim_no_dbg) r += std::string("DBG:\tWD: StopWaterDispensing\r\nDBG:\tINLET VALVE: Closed\r\nDBG:\t") +
                            (sim_valve == 1 ? "COLD" : "HOT") + " VALVE: Closed\r\nDBG:\tWD: " +
                            (sim_valve == 1 ? "Cold" : "Hot") + " dispensing done\r\n";
      sim_valve = 0;
    }
  }
  else if (cmd == "EH1") { r += "OK\r\n"; if (!sim_no_dbg) r += "DBG:\tHWT: Enable Extra Hot mode\r\nDBG:\tHEATER: ON with power 10\r\n"; }
  else if (cmd == "EH0") r += "OK\r\n";
  else if (cmd == "ver") r += "T7\r\n V2.7.21 Sep 23 2019 17:12:21\r\nOK\r\n";
  else if (cmd == "get_wu") { snprintf(tmp, sizeof(tmp), "Water Usage        %d\r\nOK\r\n", dev_wu); r += tmp; }
  else if (cmd == "get_errors_bitmap") r += dev_errors + "\r\nOK\r\n";
  else if (cmd == "get_hwt_type") r += "Hot Tank Plastic  \r\nOK\r\n";
  else if (cmd == "get_selftest_results") r += "Done   Tests: 01FFFFFF\r\nPassed Tests: 01FFFFFF\r\nFailed Tests:\r\nOK\r\n";
  else if (cmd == "ls") {
    r += "53\r\n";
    for (int i = 0; i < 53; i++) { snprintf(tmp, sizeof(tmp), "%2d,%25s\r\n", i, LS_NAMES[i]); r += tmp; }
    r += "OK\r\n";
  }
  // The next three names do not exist on the real device. They stand for "some
  // command that moves hardware", "a command that prints parameters" and "a
  // command that never answers", to exercise the engine.
  else if (cmd.rfind("FAKEACT", 0) == 0) { dev_fakeact_runs++; r += "OK\r\n"; }
  else if (cmd == "FAKEPARAMS") r += "PARAMS: [ 3]         TNORMALCOLDCUTOUT =   9\r\nPARAMS: [45]             SYSTEMCONFIG2 =  41\r\nOK\r\n";
  else if (cmd == "FAKESILENT") r.clear();
  else r += "ERROR -123\r\n";
  if (dev_hold) dev_held += r; else dev_emit(r);
}

static void dev_receive(uint8_t ch) {
  if (dev_dead) return;
  if (ch == '\r') {
    dev_to_esp.push_back('\r');  // echo
    if (!dev_collide_tail.empty()) { dev_emit(dev_collide_tail); dev_collide_tail.clear(); }
    std::string cmd;
    if (dev_buf.empty()) cmd = dev_prev;  // observed: an empty line runs the previous command again
    else { cmd = dev_buf; dev_prev = dev_buf; }
    dev_buf.clear();
    if (cmd.empty()) dev_emit("\r\nERROR -123\r\n"); else dev_run(cmd);
    return;
  }
  if (dev_buf.size() >= 29) return;  // observed: 29 characters are accepted and echoed
  if (dev_buf.empty() && !dev_collide_head.empty()) { dev_emit(dev_collide_head); dev_collide_head.clear(); }
  dev_buf += (char) ch;
  dev_to_esp.push_back(ch);
}

// ---------------------------------------------------------------------------
// ESPHome stand-ins.
// ---------------------------------------------------------------------------
static uint32_t last_delivery_ms = 0;        // last time a controller byte reached the ESP
struct TxRecord { uint32_t t; std::string bytes; uint32_t quiet_ms; bool rx_pending; };
static std::vector<TxRecord> tx_log;

struct Uart {
  std::deque<uint8_t> rx;
  std::string tx;
  int available() { return (int) rx.size(); }
  bool read_byte(uint8_t *b) { if (rx.empty()) return false; *b = rx.front(); rx.pop_front(); return true; }
  void write_array(const uint8_t *d, size_t n) {
    tx_log.push_back({now_ms, std::string((const char *) d, n), now_ms - last_delivery_ms, !dev_to_esp.empty()});
    for (size_t i = 0; i < n; i++) { tx += (char) d[i]; dev_receive(d[i]); }
  }
};
struct Text { std::string state; };
struct Number {
  float state;
  float min_v = -1e9f, max_v = 1e9f;
  int sets = 0;
  void (*on_value)(float) = nullptr;
  // number.set: a value outside the limits is refused, as on the device.
  void set(float v) {
    if (!(v >= min_v && v <= max_v)) { printf("number.set refused: %g\n", (double) v); return; }
    DepthGuard guard;
    state = v;
    sets++;
    if (on_value) on_value(v);
  }
};
struct OptIndex { bool ok; size_t v; bool has_value() const { return ok; } size_t value() const { return v; } };
struct Select {
  std::vector<std::string> options;
  bool has = false;       // false until the first option was published
  size_t index = 0;
  int sets = 0;
  void (*on_value)(const std::string &, size_t) = nullptr;
  OptIndex index_of(const char *text) const {
    for (size_t k = 0; k < options.size(); k++) if (options[k] == text) return {true, k};
    return {false, 0};
  }
  OptIndex active_index() const { return {has, index}; }
  // select.set_index: publishes the option, then runs on_value (also when unchanged).
  void set_index(size_t k) {
    if (k >= options.size()) { printf("select.set_index refused: %zu\n", k); return; }
    DepthGuard guard;
    has = true;
    index = k;
    sets++;
    if (on_value) on_value(options[k], k);
  }
};
struct Switch { bool state; void turn_off() { state = false; } void turn_on() { state = true; } };
struct TextSensor { std::string state; int count = 0; void publish_state(const std::string &s) { state = s; count++; } };
struct Sensor { float state = -999; int count = 0; void publish_state(float v) { state = v; count++; } };
struct Bin { int state = -1; int count = 0; void publish_state(bool v) { state = v; count++; } };

static Uart tami4_uart;
'''

POSTLUDE = r'''
// One 10 ms tick: some controller bytes arrive (in odd-sized pieces, so that
// lines are split across ticks), then the engine runs.
static size_t bytes_per_tick = 37;
static unsigned tick_no = 0;
static void tick() {
  for (size_t i = 0; i < bytes_per_tick && !dev_to_esp.empty(); i++) {
    tami4_uart.rx.push_back(dev_to_esp.front());
    dev_to_esp.pop_front();
    last_delivery_ms = now_ms;
  }
  run_deferred();
  L_engine();
  if (++tick_no % 10 == 0) L_print();
  now_ms += 10;
}
static void wait_ms(unsigned ms) { for (unsigned t = 0; t < ms; t += 10) tick(); }

static bool has_log(const char *needle, size_t from = 0) {
  for (size_t i = from; i < log_lines.size(); i++) if (log_lines[i].find(needle) != std::string::npos) return true;
  return false;
}
static int count_tx(const std::string &cmd, size_t from = 0) {
  int n = 0;
  for (size_t i = from; i < tx_log.size(); i++) if (tx_log[i].bytes == cmd + "\r") n++;
  return n;
}
static int count_exec(const std::string &cmd, size_t from = 0) {
  int n = 0;
  for (size_t i = from; i < dev_executed.size(); i++) if (dev_executed[i] == cmd) n++;
  return n;
}
// Type a command into the HA text field and press "Send Controller Command".
static void send_cmd(const std::string &s) { uart_command.state = s; L_btn_send(); }

#define CHECK(cond) do { if (!(cond)) { printf("CHECK FAILED line %d: %s\n", __LINE__, #cond); return 1; } } while (0)
#define SECTION(name) printf("\n===== %s =====\n", name)

int main() {
  wire_automations();
  // =========================================================================
  SECTION("1. start-up with stray bytes in the controller line buffer");
  dev_buf = "zz";  // e.g. noise from the ESP TX pin while it was resetting
  wait_ms(3900);
  CHECK(tami4_uart.tx.empty());            // nothing is sent before the start-up delay
  wait_ms(2600);
  {
    const char *expect[] = {"temp", "input", "get_errors_bitmap", "get_wu", "ver", "get_hwt_type", "get_selftest_results"};
    CHECK(tx_log.size() >= 7);
    for (int i = 0; i < 7; i++) CHECK(tx_log[i].bytes == std::string(expect[i]) + "\r");
  }
  CHECK(dev_executed[0] == "zztemp");      // the sacrificial first command absorbed the stray bytes
  CHECK(has_log("poll 'temp' answered ERROR -123"));
  CHECK(temp_ht.count == 0);
  CHECK(adc_ht.state == 908 && adc_hb.state == 912 && adc_cb.state == 635);
  CHECK(buttons_raw.state == "0");
  CHECK(in_uv_pos.state == 1 && in_uv_ready.state == 1 && in_heater_fb.state == 0);
  CHECK(out_0.state == 1 && out_1.state == 0 && out_2.state == 0 && out_3.state == 0 && out_4.state == 0);
  CHECK(out_5.state == 0 && out_6.state == 0 && out_7.state == 0 && out_8.state == 0 && out_9.state == 0);
  CHECK(out_10.state == 0 && out_11.state == 1 && out_12.state == 1 && out_13.state == 1 && out_14.state == 1);
  CHECK(out_15.state == 0 && out_16.state == 1);
  CHECK(water_usage.state == 10627);
  CHECK(errors_text.state == "none" && error_present.state == 0);
  CHECK(fw_version.state == "T7 V2.7.21 Sep 23 2019 17:12:21");
  CHECK(tank_type.state == "Hot Tank Plastic");
  CHECK(selftest.state == "Done Tests: 01FFFFFF | Passed Tests: 01FFFFFF | Failed Tests:");
  CHECK(link_ok.state == 1);
  CHECK(last_cmd_result.count == 0);       // polls never touch the manual result
  CHECK(!has_log("[I][TAMI_RX]"));         // replies to polls are not logged
  wait_ms(10000);
  CHECK(temp_ht.state == 37 && temp_hb.state == 37 && temp_cb.state == 14);

  // =========================================================================
  SECTION("2. poll cadence over two minutes");
  {
    size_t from = tx_log.size();
    echo_logs = false;
    wait_ms(120000);
    echo_logs = true;
    int n_input = count_tx("input", from), n_temp = count_tx("temp", from);
    int n_err = count_tx("get_errors_bitmap", from), n_wu = count_tx("get_wu", from);
    printf("in 120 s: input=%d temp=%d errors=%d wu=%d static=%d\n", n_input, n_temp, n_err, n_wu, count_tx("ver", from));
    CHECK(n_input >= 23 && n_input <= 25);
    CHECK(n_temp >= 11 && n_temp <= 13);
    CHECK(n_err >= 3 && n_err <= 5);
    CHECK(n_wu >= 1 && n_wu <= 3);
    CHECK(count_tx("ver", from) == 0);     // static information: every ten minutes only
    CHECK(cmd_queue.size() < 64);
  }
  // Polling can be paused, "Refresh All" still works once.
  polling_enabled.state = false;
  wait_ms(1000);
  {
    size_t from = tx_log.size();
    wait_ms(30000);
    CHECK(tx_log.size() == from);
    L_btn_refresh();
    wait_ms(3000);
    CHECK(tx_log.size() == from + 7);
    wait_ms(30000);
    CHECK(tx_log.size() == from + 7);
  }
  polling_enabled.state = true;
  input_poll_s.state = 1;                  // fast "input" polling for watching the buttons
  wait_ms(2000);
  {
    size_t from = tx_log.size();
    wait_ms(10000);
    int n_input = count_tx("input", from);
    printf("fast polling: input=%d in 10 s\n", n_input);
    CHECK(n_input >= 9 && n_input <= 11);
  }
  input_poll_s.state = 5;
  wait_ms(6000);

  // =========================================================================
  SECTION("3. safety tiers of the manual command field");
  {
    size_t from = tx_log.size();
    int runs = dev_fakeact_runs;
    polling_enabled.state = false;         // keep the wire silent so that every TX is ours
    wait_ms(3000);
    from = tx_log.size();

    send_cmd("FAKEACT 200");               // not a verified read-only command
    wait_ms(500);
    CHECK(tx_log.size() == from && dev_fakeact_runs == runs);
    CHECK(last_cmd_result.state == "FAKEACT 200 -> BLOCKED: turn on 'Control Enabled' first");

    send_cmd("");                          // an empty line would repeat the previous command
    wait_ms(500);
    CHECK(tx_log.size() == from);
    CHECK(last_cmd_result.state.find("empty command") != std::string::npos);
    send_cmd("   ");
    wait_ms(500);
    CHECK(tx_log.size() == from);

    send_cmd("  ver  ");                   // read-only: allowed without any switch, blanks trimmed
    wait_ms(500);
    CHECK(tx_log.size() == from + 1 && tx_log.back().bytes == "ver\r");
    CHECK(last_cmd_result.state == "ver -> OK | T7 | V2.7.21 Sep 23 2019 17:12:21");
    {
      size_t i_reply = 0, i_sum = 0;
      for (size_t i = 0; i < log_lines.size(); i++) {
        if (log_lines[i].find("[TAMI_RX]") != std::string::npos && log_lines[i].find("V2.7.21 Sep 23") != std::string::npos) i_reply = i;
        if (log_lines[i].find("ver -> OK") != std::string::npos) i_sum = i;
      }
      CHECK(i_reply > 0 && i_sum > i_reply);
    }
    from = tx_log.size();

    control_enabled.state = true;
    const char *expert[] = {"reset", "Reset", "RESET now", "restore_factory_settings", "set_shipping_mode 1",
                            "set_production_mode", "testing_mode", "RP 3", "rpl", "RC", "RCL", "SP 53 40", "reset,1"};
    for (const char *e : expert) {
      send_cmd(e);
      wait_ms(300);
      CHECK(tx_log.size() == from);
      CHECK(last_cmd_result.state == std::string(e) + " -> BLOCKED: needs 'Expert Mode' as well");
    }
    send_cmd("123456789012345678901234567890");  // 30 characters
    wait_ms(300);
    CHECK(tx_log.size() == from);
    CHECK(last_cmd_result.state.find("29 character") != std::string::npos);
    send_cmd("ab\x01" "c");
    wait_ms(300);
    CHECK(tx_log.size() == from);
    send_cmd("?");
    wait_ms(300);
    CHECK(tx_log.size() == from);

    send_cmd("FAKEACT 200");               // control tier, now allowed
    wait_ms(600);
    CHECK(dev_fakeact_runs == runs + 1);
    CHECK(last_cmd_result.state == "FAKEACT 200 -> OK");
    CHECK(tx_log.size() == from + 2);
    CHECK(tx_log[from].bytes == "FAKEACT 200\r");
    CHECK(tx_log[from + 1].bytes == "temp\r"); // harmless follow-up, sent by itself
    CHECK(dev_prev == "temp");
    // A stray CR on the wire now repeats "temp", not the actuating command.
    size_t stray_from = log_lines.size();
    dev_receive('\r');
    wait_ms(300);
    CHECK(dev_fakeact_runs == runs + 1);
    CHECK(dev_executed.back() == "temp");
    CHECK(has_log("unsolicited OK", stray_from));
    from = tx_log.size();

    control_enabled.state = false;         // expert alone is not enough
    expert_mode.state = true;
    send_cmd("reset");
    wait_ms(300);
    CHECK(tx_log.size() == from);
    CHECK(last_cmd_result.state == "reset -> BLOCKED: turn on 'Control Enabled' first");
    control_enabled.state = true;
    send_cmd("reset");                     // both switches: sent (the simulator does not know it)
    wait_ms(600);
    CHECK(tx_log.size() == from + 2 && tx_log[from].bytes == "reset\r" && tx_log[from + 1].bytes == "temp\r");
    CHECK(last_cmd_result.state == "reset -> ERROR -123");
    expert_mode.state = false;
    control_enabled.state = false;
    polling_enabled.state = true;
    wait_ms(1000);
  }

  // =========================================================================
  SECTION("4. ordering: manual commands overtake polls, keep their own order");
  {
    control_enabled.state = true;
    L_btn_refresh();                       // seven polls are queued
    tick();
    send_cmd("FAKEACT 1");
    tick();
    send_cmd("FAKEACT 2");
    size_t from = tx_log.size();
    wait_ms(4000);
    std::vector<std::string> seq;
    for (size_t i = from; i < tx_log.size(); i++) seq.push_back(tx_log[i].bytes);
    for (auto &s : seq) printf("  tx: %s\n", s.substr(0, s.size() - 1).c_str());
    // One poll may already be on the wire when the first manual command arrives.
    size_t k = 0;
    while (k < seq.size() && seq[k] != "FAKEACT 1\r") k++;
    CHECK(k <= 1 && k + 3 < seq.size());
    CHECK(seq[k + 1] == "temp\r");         // follow-up comes before the second manual command
    CHECK(seq[k + 2] == "FAKEACT 2\r");
    CHECK(seq[k + 3] == "temp\r" || seq[k + 3] == "input\r");
    control_enabled.state = false;
  }

  // =========================================================================
  SECTION("5. long reply: ls");
  {
    size_t log_from = log_lines.size();
    L_btn_ls();                            // read-only, works with both switches off
    wait_ms(1500);
    CHECK(last_cmd_result.state.rfind("ls -> OK | 53 | 0, GPL | 1, GP | 2, SP", 0) == 0);
    CHECK(last_cmd_result.state.size() <= 250);
    CHECK(has_log("52,     get_selftest_results", log_from));
    int rows = 0;
    for (char ch : last_reply) if (ch == '\n') rows++;
    CHECK(rows == 1 + 1 + 53);             // ">>> ls", "53", 53 rows
    CHECK(last_reply.rfind(">>> ls\n53\n 0,                      GPL\n", 0) == 0);
    log_from = log_lines.size();
    L_btn_print();
    wait_ms(3000);
    int printed = 0;
    for (size_t i = log_from; i < log_lines.size(); i++) if (log_lines[i].find("[TAMI_REPLY]") != std::string::npos) printed++;
    CHECK(printed == 14 + 1);              // 55 lines, four per message, plus the end marker
    CHECK(has_log("44, restore_factory_settings", log_from));
    CHECK(has_log("--- end of reply", log_from));
    CHECK(print_pos == -1);
  }

  // =========================================================================
  SECTION("6. parameter records printed by a command, and the table dump");
  {
    control_enabled.state = true;
    send_cmd("FAKEPARAMS");
    wait_ms(600);
    CHECK(last_cmd_result.state == "FAKEPARAMS -> OK");
    CHECK(param_table.find("\n[3] TNORMALCOLDCUTOUT=9\n") != std::string::npos);
    CHECK(param_table.find("\n[45] SYSTEMCONFIG2=41\n") != std::string::npos);
    CHECK((int) param_count.state == 2);
    CHECK(last_reply.find("PARAMS: [45]             SYSTEMCONFIG2 =  41\n") != std::string::npos);
    dev_emit("PARAMS: [45]             SYSTEMCONFIG2 =   1\r\nPARAMS: [ 4]                    DUMMY4 =   7\r\n");
    wait_ms(300);
    CHECK((int) param_count.state == 3);
    CHECK(param_table.find("\n[45] SYSTEMCONFIG2=1\n") != std::string::npos);
    CHECK(param_table.find("SYSTEMCONFIG2=41") == std::string::npos);
    size_t log_from = log_lines.size();
    L_btn_dump();
    CHECK(has_log("3 parameter(s) known", log_from));
    control_enabled.state = false;
  }

  // =========================================================================
  SECTION("7. telemetry of DEBUG PRINTS (lines captured on the device)");
  {
    int ht_count = temp_ht.count;
    dev_emit("[PERIODIC_TEMP] HT= 36, HB= 35, CB= 11\r\n********** [PERIODIC IO PRINTS] ***********\r\n"
             "A2D: HT= 913, HB= 915, CB= 663\r\nInputs: UV_POS=1, UV_READY=0, HEATER_FEEDBACK=0\r\n"
             "Outputs: 0,   UV_DRIVE,0\r\n 1,        FAN,1\r\n 2, COMPRESSOR,1\r\n 3,     HEATER,0\r\n 6,INLET_VALVE,0\r\n"
             "11,       LED2,1\r\n16,       LED7,0\r\n********** [END OF PERIODIC IO PRINTS] ***********\r\n");
    wait_ms(400);
    CHECK(temp_ht.count > ht_count);
    CHECK(adc_ht.state == 913 && adc_cb.state == 663);
    CHECK(in_uv_ready.state == 0);
    CHECK(out_0.state == 0 && out_1.state == 1 && out_2.state == 1 && out_16.state == 0);
    CHECK(!in_io_block);
    wait_ms(6000);                         // the next polls restore the simulator values
    CHECK(out_1.state == 0 && out_16.state == 1 && in_uv_ready.state == 1);

    dev_emit("DBG:\tWD: Started cold dispensing ...\r\nDBG:\tCOLD VALVE: Opened\r\nDBG:\tWD: ColdDosageCalc : 302\r\n"
             "DBG:\tINLET VALVE: Opened\r\nDBG:\tWD: ColdDosageCalc : 300\r\nDBG:\tWD: ColdDosageCalc : 299\r\n");
    wait_ms(300);
    CHECK(dispensing.state == 1 && out_4.state == 1 && out_6.state == 1);
    CHECK(dosage_left.state == 30.0f);
    CHECK(last_event.state == "INLET VALVE: Opened");
    dev_emit("DBG:\tINLET VALVE: Closed\r\nDBG:\tCOLD VALVE: Closed\r\nDBG:\tWD: Cold dispensing done\r\n"
             "DBG:\tWD: COLD Water usage:153378\r\nDBG:\tWD: Num of Cold dispensings:23019\r\n"
             "DBG:\tWD: INLET Water usage:161001\r\n");
    wait_ms(300);
    CHECK(dispensing.state == 0 && out_4.state == 0 && out_6.state == 0 && dosage_left.state == 0);
    CHECK(cold_count.state == 23019 && cold_usage.state == 153378 && inlet_usage.state == 161001);
    CHECK(last_event.state == "WD: Cold dispensing done");
    dev_emit("DBG:\tUV: Turn UV lamp on\r\nDBG:\tUVLAMP: ON\r\nDBG:\tHEATER: Paused for 5 seconds\r\nDBG:\tCOMPRESSOR: ON\r\n");
    wait_ms(200);
    CHECK(out_0.state == 1 && out_2.state == 1 && last_event.state == "COMPRESSOR: ON");
    dev_emit("DBG:\tMMI: Max dispensing time elapsed, stop dispensing\r\nDBG:\tWD: StopWaterDispensing\r\n");
    wait_ms(200);
    CHECK(dispensing.state == 0);
    wait_ms(6000);
  }

  // =========================================================================
  SECTION("8. IO block printed between the echo and the reply of a manual command");
  {
    control_enabled.state = true;
    dev_before_reply =
        "\r\n[PERIODIC_TEMP] HT= 40, HB= 39, CB= 9\r\n********** [PERIODIC IO PRINTS] ***********\r\n"
        "A2D: HT= 900, HB= 901, CB= 600\r\nInputs: UV_POS=1, UV_READY=1, HEATER_FEEDBACK=1\r\n"
        "Outputs: 0,   UV_DRIVE,1\r\n 3,     HEATER,1\r\n********** [END OF PERIODIC IO PRINTS] ***********\r\n";
    send_cmd("FAKEACT 7");
    wait_ms(800);
    CHECK(last_cmd_result.state == "FAKEACT 7 -> OK");   // no telemetry leaked into the reply
    CHECK(last_reply == ">>> FAKEACT 7\n");
    CHECK(temp_ht.state == 40 || temp_ht.state == 37);    // 37 again if the follow-up "temp" already ran
    CHECK(adc_ht.state == 900 && in_heater_fb.state == 1 && out_3.state == 1);
    control_enabled.state = false;
    wait_ms(6000);
    CHECK(out_3.state == 0);
  }

  // =========================================================================
  SECTION("9. echo that lands inside a debug line");
  {
    // The line is cut after "CB= 1": a careless parser would publish 1 degree.
    polling_enabled.state = false;
    wait_ms(3000);
    int cb_count = temp_cb.count, err_count = error_present.count;
    dev_collide_head = "[PERIODIC_TEMP] HT= 37, HB= 37, CB= 1";
    dev_collide_tail = "4\r\n";
    send_cmd("get_errors_bitmap");
    wait_ms(600);
    CHECK(last_cmd_result.state.rfind("get_errors_bitmap -> OK", 0) == 0);
    CHECK(temp_cb.count == cb_count);       // damaged line rejected as a whole
    CHECK(temp_cb.state == 14);
    CHECK(error_present.state == 0 && errors_text.state == "none");
    CHECK(error_present.count == err_count);
    // Same, cut in the middle of the tag, with a poll instead of a manual command.
    dev_collide_head = "[PERIO";
    dev_collide_tail = "DIC_TEMP] HT= 37, HB= 37, CB= 14\r\n";
    size_t from = tx_log.size();
    L_btn_refresh();
    wait_ms(3000);
    CHECK(tx_log.size() >= from + 7);
    CHECK(error_present.state == 0 && errors_text.state == "none");
    CHECK(fw_version.state == "T7 V2.7.21 Sep 23 2019 17:12:21");
    CHECK(tank_type.state == "Hot Tank Plastic");
    polling_enabled.state = true;
    wait_ms(1000);
  }

  // =========================================================================
  SECTION("10. error bitmap: believed only after two identical reads");
  {
    size_t from = tx_log.size();
    dev_errors = "00000004";               // the real text format is not known yet
    L_btn_refresh();
    wait_ms(3000);
    CHECK(count_tx("get_errors_bitmap", from) == 2);   // regular read plus the confirming read
    CHECK(error_present.state == 1 && errors_text.state == "00000004");
    dev_errors = "";
    L_btn_refresh();
    wait_ms(3000);
    CHECK(error_present.state == 0 && errors_text.state == "none");
    CHECK(err_candidate.empty());
  }

  // =========================================================================
  SECTION("11. controller unplugged, then back");
  {
    dev_dead = true;
    size_t log_from = log_lines.size();
    wait_ms(12000);
    CHECK(link_ok.state == 0);
    CHECK(has_log("no answer to", log_from));
    CHECK(cmd_queue.size() < 128);         // the queue does not grow while nobody answers
    control_enabled.state = true;
    send_cmd("FAKEACT 9");
    echo_logs = false;
    wait_ms(21000);
    echo_logs = true;
    CHECK(last_cmd_result.state == "FAKEACT 9 -> NO ANSWER");
    {
      // One warning for the first missed poll, one for the manual command.
      int warnings = 0;
      for (size_t i = log_from; i < log_lines.size(); i++) if (log_lines[i].find("no answer to") != std::string::npos) warnings++;
      printf("warnings while unplugged for 33 s: %d\n", warnings);
      CHECK(warnings == 2);
    }
    control_enabled.state = false;
    dev_dead = false;
    dev_buf.clear();
    int ver_before = count_tx("ver");
    // Boot banner as captured (NUL bytes included).
    dev_emit(std::string(12, '\0') + "DBG:\tT7\r\n V2.7.21\r\nDBG:\tParameter Count: 94\r\nDBG:\tPlastic Hot Tank\r\n"
             "DBG:\tEnergy Saving ON\r\nDBG:\tHeater Feedback OFF\r\nDBG:\tSystem POST...\r\n");
    wait_ms(6000);
    CHECK(link_ok.state == 1);
    CHECK(count_tx("ver") == ver_before + 1);          // static information is read again after a controller boot
    CHECK(last_event.state == "System POST...");
  }

  // =========================================================================
  SECTION("12. a reply that arrives after its time-out");
  {
    polling_enabled.state = false;
    wait_ms(3000);
    dev_wu = 10700;
    dev_hold = true;
    size_t log_from = log_lines.size();
    send_cmd("get_wu");
    wait_ms(15500);
    CHECK(last_cmd_result.state == "get_wu -> NO ANSWER");
    CHECK(link_ok.state == 0);
    dev_hold = false;
    dev_emit(dev_held);
    dev_held.clear();
    wait_ms(500);
    CHECK(water_usage.state == 10700);     // parsed by content although nobody waits for it
    CHECK(has_log("unsolicited OK", log_from));
    polling_enabled.state = true;
    wait_ms(8000);
    CHECK(link_ok.state == 1);
    (void) log_from;
  }

  // =========================================================================
  SECTION("13. commands are sent in the gaps of a busy line");
  {
    size_t from = tx_log.size();
    // 10 Hz countdown lines as during dispensing, for 20 seconds.
    echo_logs = false;
    for (int i = 200; i > 0; i--) {
      char tmp[64];
      snprintf(tmp, sizeof(tmp), "DBG:\tWD: ColdDosageCalc : %d\r\n", i);
      dev_emit(tmp);
      wait_ms(100);
    }
    echo_logs = true;
    int sent = 0;
    uint32_t min_quiet = 1000000;
    for (size_t i = from; i < tx_log.size(); i++) {
      sent++;
      CHECK(!tx_log[i].rx_pending);
      if (tx_log[i].quiet_ms < min_quiet) min_quiet = tx_log[i].quiet_ms;
    }
    printf("sent %d commands between countdown lines, smallest quiet time %u ms\n", sent, (unsigned) min_quiet);
    CHECK(sent >= 5 && min_quiet >= 30);
    CHECK(dosage_left.state == 1.0f);
    CHECK(temp_ht.state == 37 && link_ok.state == 1);
  }

  // =========================================================================
  SECTION("14. the control switches switch themselves off");
  {
    control_enabled.state = true;
    expert_mode.state = true;
    echo_logs = false;
    wait_ms(600000);
    CHECK(control_enabled.state);
    send_cmd("FAKEACT 3");                 // a manual command restarts the 15 minutes
    wait_ms(600000);
    CHECK(control_enabled.state && expert_mode.state);
    wait_ms(310000);
    echo_logs = true;
    CHECK(!control_enabled.state && !expert_mode.state);
    CHECK(has_log("control switched off"));
  }

  // =========================================================================
  SECTION("15. different arrival patterns of the same bytes");
  {
    const size_t rates[] = {5, 11, 115, 4096};
    for (size_t rate : rates) {
      bytes_per_tick = rate;
      temp_ht.state = -999; adc_ht.state = -999; water_usage.state = -999; out_16.state = -1; buttons_raw.state.clear();
      size_t log_from = log_lines.size();
      L_btn_refresh();
      wait_ms(8000);
      CHECK(temp_ht.state == 37 && adc_ht.state == 908 && water_usage.state == 10700);
      CHECK(out_16.state == 1 && buttons_raw.state == "0" && link_ok.state == 1);
      CHECK(!has_log("[W]", log_from));
      // A debug line glued to the end of a reply, and a reply cut in two by a pause.
      dev_emit("[PERIODIC_TEMP] HT= 38, HB= 36, CB= 12\r\nDBG:\tCOMPRESSOR: OFF\r\n");
      wait_ms(1000);
      CHECK(temp_ht.state == 38 && temp_cb.state == 12 && out_2.state == 0);
    }
    bytes_per_tick = 37;
    wait_ms(11000);
    CHECK(temp_ht.state == 37);
  }

  // =========================================================================
  SECTION("16. line noise: random bytes must not confuse or crash the engine");
  {
    uint32_t seed = 12345;
    auto rnd = [&]() -> uint32_t { seed = seed * 1664525u + 1013904223u; return seed >> 8; };
    const char *fragments[] = {"OK\r\n", "ERROR -123\r\n", "ERROR 7\r\n", "\r", "\n", "PARAMS: [", "DBG:\t", "HT= ", ", HB= ",
                               ", CB= ", "Outputs:", " 3,     HEATER,", "[PERIODIC_TEMP] ", "A2D: HT= 9", "Buttons: ",
                               "Water Usage ", "99999999999999999999", "-", "1", "0", ",", " ", "=", "]",
                               "********** [PERIODIC IO PRINTS] ***********\r\n", "[END OF PERIODIC IO PRINTS]\r\n", "temp", "input\r"};
    const int n_frag = sizeof(fragments) / sizeof(fragments[0]);
    size_t tx_from = tx_log.size();
    echo_logs = false;
    for (int i = 0; i < 60000; i++) {
      uint32_t r = rnd();
      if (r % 3 == 0) dev_emit(fragments[(r >> 4) % n_frag]);
      else { std::string s(1, (char) ((r >> 4) & 0xFF)); dev_emit(s); }
      if (r % 7 == 0) tick();
    }
    wait_ms(3000);
    echo_logs = true;
    printf("noise: %zu commands sent meanwhile, %zu log lines in total, parameter table %zu bytes, temp published %d times\n",
           tx_log.size() - tx_from, log_lines.size(), param_table.size(), temp_ht.count);
    // Whatever arrived, the engine only ever transmitted its own poll commands.
    for (size_t i = tx_from; i < tx_log.size(); i++) {
      const std::string &b = tx_log[i].bytes;
      CHECK(b == "temp\r" || b == "input\r" || b == "get_errors_bitmap\r" || b == "get_wu\r" || b == "ver\r" ||
            b == "get_hwt_type\r" || b == "get_selftest_results\r");
    }
    CHECK(rx_buf.size() <= 400 && cmd_reply.size() <= 1000 && last_reply.size() <= 8500 && cmd_queue.size() < 256);
    CHECK(param_table.size() < 200000);
    // Noise may have produced plausible-looking values; clean data must win again.
    in_io_block = false;
    dev_errors.clear();
    L_btn_refresh();
    wait_ms(40000);
    L_btn_refresh();
    wait_ms(5000);
    CHECK(temp_ht.state == 37 && temp_hb.state == 37 && temp_cb.state == 14);
    CHECK(adc_ht.state == 908 && water_usage.state == 10700 && link_ok.state == 1);
    CHECK(error_present.state == 0 && errors_text.state == "none");
    CHECK(fw_version.state == "T7 V2.7.21 Sep 23 2019 17:12:21" && tank_type.state == "Hot Tank Plastic");
  }

  // =========================================================================
  SECTION("17. button sequences captured on the device (13:44, water connected)");
  {
    polling_enabled.state = false;         // the simulator would contradict the captured valve states
    wait_ms(3000);
    // hot button held, then released
    dev_emit("DBG:\tMMI: MMI_Pressed: MMI_nPressDiableDelayTimer=0\r\nDBG:\tMMI: Hot button is pressed, start dispensing\r\n"
             "DBG:\tWD: StartHotWaterDispensing\r\nDBG:\tHWT: Set Dispense Heating\r\nDBG:\tWD: Started hot dispensing ...\r\n"
             "DBG:\tHOT VALVE: Opened\r\nDBG:\tHWT: Reset Dispense Heating\r\nDBG:\tINLET VALVE: Opened\r\n");
    wait_ms(400);
    CHECK(dispensing.state == 1 && out_5.state == 1 && out_6.state == 1 && out_4.state == 0);
    dev_emit("DBG:\tMMI: MMI_Released: MMI_nPressDiableDelayTimer=0\r\nDBG:\tMMI: Hot button is released, stop dispensing water\r\n"
             "DBG:\tWD: StopWaterDispensing\r\nDBG:\tINLET VALVE: Closed\r\n");
    wait_ms(300);
    CHECK(dispensing.state == 1);          // the hot valve closes 0.3 s after the inlet valve
    dev_emit("DBG:\tHOT VALVE: Closed\r\nDBG:\tWD: Hot dispensing done\r\nDBG:\tWD: HOT Water usage:165405\r\n"
             "DBG:\tWD: INLET Water usage:318882\r\nDBG:\tWD: Num of Extra hot cycles:5722\r\n"
             "DBG:\tWD: HEATING 70-80 GRADIENT:26\r\nDBG:\tWD: HEATER Usage:17946972\r\nDBG:\tMMI: Buttons disable released\r\n");
    wait_ms(400);
    CHECK(dispensing.state == 0 && out_5.state == 0 && out_6.state == 0);
    CHECK(hot_usage.state == 165405 && inlet_usage.state == 318882 && exhot_cycles.state == 5722);
    CHECK(heating_gradient.state == 26);
    CHECK(heater_hours.state > 4985.2f && heater_hours.state < 4985.3f);
    CHECK(last_event.state == "WD: Hot dispensing done");
    // extra hot button
    out_3.state = 0;
    dev_emit("DBG:\tMMI: EXHOT BTN PRESSED\r\nDBG:\tMMI: MMI_Pressed: MMI_nPressDiableDelayTimer=0\r\n"
             "DBG:\tMMI: MMI_Released: MMI_nPressDiableDelayTimer=0\r\nDBG:\tMMI: EXHOT BTN RELEASED\r\n"
             "DBG:\tMMI: Extra hot button is pressed\r\nDBG:\tMMI: preEh : 1\r\nDBG:\tHWT: Set Manual Heating\r\n"
             "DBG:\tHWT: Enable Extra Hot mode\r\nDBG:\tHEATER: ON with power 10\r\n");
    wait_ms(400);
    CHECK(out_3.state == 1 && last_event.state == "HEATER: ON with power 10");
    // warm cup: cold valve first, then the hot valve takes over without a pause
    dev_emit("DBG:\tMMI: enumLCDMode=28\r\nDBG:\tMMI: Warm button is pressed, start dispensing\r\nDBG:\tWD: StartWarmWaterDispensing\r\n"
             "DBG:\tWD: Te - SWD\r\nDBG:\tWD: StartColdWaterDispensing\r\nDBG:\tWD: Started cold dispensing ...\r\n"
             "DBG:\tUV: Turn UV lamp on\r\nDBG:\tUVLAMP: ON\r\nDBG:\tUV: UV lamp is working, set it ready\r\n"
             "DBG:\tCWT: Disable cold water gradient calculation\r\nDBG:\tCOLD VALVE: Opened\r\nDBG:\tINLET VALVE: Opened\r\n"
             "DBG:\tWD: ColdDosageCalc : 10\r\n");
    wait_ms(500);
    CHECK(dispensing.state == 1 && out_4.state == 1 && out_5.state == 0 && dosage_left.state == 1.0f);
    dev_emit("DBG:\tWD: StartHotWaterDispensing\r\nDBG:\tWD: Started hot dispensing ...\r\nDBG:\tHOT VALVE: Opened\r\n"
             "DBG:\tCOLD VALVE: Closed\r\nDBG:\tCWT: InitGradientCalculation\r\nDBG:\tWD: Cold dispensing done\r\n"
             "DBG:\tWD: COLD Water usage:153478\r\nDBG:\tWD: INLET Water usage:318883\r\nDBG:\tWD: Num of Cold dispensings:23035\r\n"
             "DBG:\tWD: COOLING GRADIENT:384\r\nDBG:\tWD: Compressor Usage:10833241\r\n");
    wait_ms(500);
    CHECK(dispensing.state == 1);          // still pouring: this used to drop to OFF here
    CHECK(out_4.state == 0 && out_5.state == 1);
    CHECK(cold_usage.state == 153478 && cold_count.state == 23035 && cooling_gradient.state == 384);
    CHECK(compressor_hours.state > 3009.2f && compressor_hours.state < 3009.3f);
    dev_emit("DBG:\tMMI: enumLCDMode=13\r\nDBG:\tWD: StopWaterDispensing\r\nDBG:\tINLET VALVE: Closed\r\n"
             "DBG:\tMMI: MMI_Released: MMI_nPressDiableDelayTimer=18\r\nDBG:\tHOT VALVE: Closed\r\nDBG:\tWD: Hot dispensing done\r\n"
             "DBG:\tWD: HOT Water usage:165407\r\nDBG:\tWD: INLET Water usage:318885\r\nDBG:\tWD: Num of Extra hot cycles:5723\r\n"
             "DBG:\tWD: HEATING 70-80 GRADIENT:26\r\nDBG:\tWD: HEATER Usage:17946978\r\n");
    wait_ms(500);
    CHECK(dispensing.state == 0 && out_5.state == 0 && exhot_cycles.state == 5723 && hot_usage.state == 165407);
    // manual heating messages: the sensor lines stay out of the event text
    dev_emit("DBG:\tHWT: Manual Heating, DisableHotWaterDispensing, top temp is OK, bottom temp is too low\r\n"
             "DBG:\tHWT: TopSensor=93\r\nDBG:\tHWT: ButtomSensor=69\r\nDBG:\tHEATER: HeaterOnTimeLeft=9\r\n");
    wait_ms(300);
    CHECK(last_event.state == "HWT: Manual Heating, DisableHotWaterDispensing, top temp is OK, bottom temp is too low");
    // cold button and jug
    dev_emit("DBG:\tMMI: Cold button is pressed, start timing\r\nDBG:\tMMI: enumLCDMode=28\r\nDBG:\tMMI: Cold button is pressed, start water\r\n"
             "DBG:\tWD: StartColdWaterDispensing\r\nDBG:\tWD: Started cold dispensing ...\r\nDBG:\tCOLD VALVE: Opened\r\n");
    wait_ms(300);
    CHECK(dispensing.state == 1 && last_event.state == "COLD VALVE: Opened");
    dev_emit("DBG:\tMMI: Cold button is released, stop dispensing water\r\nDBG:\tWD: StopWaterDispensing\r\nDBG:\tINLET VALVE: Closed\r\n"
             "DBG:\tCOLD VALVE: Closed\r\nDBG:\tCWT: InitGradientCalculation\r\nDBG:\tWD: Cold dispensing done\r\n");
    wait_ms(300);
    CHECK(dispensing.state == 0);
    dev_emit("Buttons:   16\r\n");
    wait_ms(200);
    CHECK(buttons_raw.state == "16");
    polling_enabled.state = true;
    wait_ms(8000);
    CHECK(out_3.state == 0 && buttons_raw.state == "0");
  }

  // =========================================================================
  SECTION("18. control buttons (the simulated effect of the commands is an assumption)");
  {
    control_enabled.state = false;
    expert_mode.state = false;
    size_t from = tx_log.size();
    L_btn_boil();
    wait_ms(500);
    CHECK(count_tx("EH1", from) == 1 && out_3.state == 1);
    CHECK(last_cmd_result.state == "EH1 -> OK");
    L_btn_boil_cancel();
    wait_ms(500);
    CHECK(count_tx("EH0", from) == 1);
    L_btn_stop();
    wait_ms(2500);
    CHECK(count_tx("STP", from) == 1);
    // A dose needs the control switch, and a refused dose leaves no timer behind.
    L_btn_cold();
    wait_ms(8000);
    CHECK(count_tx("DCW", from) == 0 && count_tx("STP", from) == 1);
    CHECK(last_cmd_result.state == "DCW -> BLOCKED: turn on 'Control Enabled' first");
    CHECK(!dose_pending && dose_request_ms == 0 && dose_hold_ms == 0);
    L_btn_gpl();
    wait_ms(500);
    CHECK(count_tx("GPL", from) == 0);

    control_enabled.state = true;
    L_btn_gpl();
    wait_ms(600);
    CHECK(count_tx("GPL", from) == 1);
    // Hot stays locked until a stop has been seen to close a valve.
    CHECK(!stop_verified);
    L_btn_hot();
    wait_ms(500);
    CHECK(count_tx("DHW", from) == 0);
    CHECK(last_cmd_result.state == "Dispense Hot is locked: run Dispense Cold once first");

    // 200 mL at 2 L/min: six seconds between start and stop.
    dose_ml.state = 200;
    flow_rate.state = 2;
    from = tx_log.size();
    L_btn_cold();
    wait_ms(1000);
    CHECK(count_tx("DCW", from) == 1 && dispensing.state == 1 && out_4.state == 1 && dose_pending);
    wait_ms(8000);
    uint32_t t_start = 0, t_stop = 0;
    for (size_t i = from; i < tx_log.size(); i++) {
      if (tx_log[i].bytes == "DCW\r") t_start = tx_log[i].t;
      if (tx_log[i].bytes == "STP\r") t_stop = tx_log[i].t;
    }
    printf("dose of 200 mL: start at %u, stop at %u, %u ms apart\n", (unsigned) t_start, (unsigned) t_stop, (unsigned) (t_stop - t_start));
    CHECK(count_tx("STP", from) == 1);
    CHECK(t_stop - t_start >= 6000 && t_stop - t_start <= 6500);
    CHECK(dispensing.state == 0 && out_4.state == 0 && sim_valve == 0);
    CHECK(stop_verified && has_log("remote stop verified"));

    // Now hot is allowed: 100 mL = three seconds.
    dose_ml.state = 100;
    from = tx_log.size();
    L_btn_hot();
    wait_ms(1000);
    CHECK(count_tx("DHW", from) == 1 && out_5.state == 1 && dispensing.state == 1);
    wait_ms(4000);
    CHECK(count_tx("STP", from) == 1 && out_5.state == 0 && dispensing.state == 0);

    // The stop button ends a long dose at once and cancels its timer.
    dose_ml.state = 1000;
    from = tx_log.size();
    L_btn_cold();
    wait_ms(2000);
    CHECK(dose_pending && sim_valve == 1);
    L_btn_stop();
    wait_ms(3000);
    CHECK(count_tx("STP", from) == 1 && sim_valve == 0 && !dose_pending);
    echo_logs = false;
    wait_ms(32000);
    echo_logs = true;
    CHECK(count_tx("STP", from) == 1);

    // A flow rate of 4 L/min halves the time.
    dose_ml.state = 200;
    flow_rate.state = 4;
    from = tx_log.size();
    L_btn_cold();
    wait_ms(5000);
    t_start = t_stop = 0;
    for (size_t i = from; i < tx_log.size(); i++) {
      if (tx_log[i].bytes == "DCW\r") t_start = tx_log[i].t;
      if (tx_log[i].bytes == "STP\r") t_stop = tx_log[i].t;
    }
    CHECK(t_stop - t_start >= 3000 && t_stop - t_start <= 3500);
    flow_rate.state = 2;

    // If STP does not stop the water, say so and lock hot again.
    sim_stp_broken = true;
    dose_ml.state = 100;
    from = tx_log.size();
    size_t log_from = log_lines.size();
    L_btn_cold();
    wait_ms(6000);
    CHECK(count_tx("STP", from) == 1 && sim_valve == 1);
    CHECK(has_log("still open", log_from) && !stop_verified);
    CHECK(last_cmd_result.state == "STP did not stop the water - press any front button");
    L_btn_hot();
    wait_ms(500);
    CHECK(count_tx("DHW", from) == 0);
    sim_stp_broken = false;
    sim_valve = 0;                         // somebody pressed a front button
    wait_ms(7000);
    CHECK(dispensing.state == 0 && out_4.state == 0);

    // A start command that is refused by the controller schedules nothing.
    sim_dose_error = true;
    from = tx_log.size();
    L_btn_cold();
    wait_ms(9000);
    CHECK(count_tx("DCW", from) == 1 && count_tx("STP", from) == 0 && !dose_pending);
    CHECK(last_cmd_result.state == "DCW -> ERROR -5");
    sim_dose_error = false;

    // Typed by hand: a bare start is stopped after five seconds, one with an
    // argument is left alone.
    from = tx_log.size();
    send_cmd("DCW");
    wait_ms(8000);
    t_start = t_stop = 0;
    for (size_t i = from; i < tx_log.size(); i++) {
      if (tx_log[i].bytes == "DCW\r") t_start = tx_log[i].t;
      if (tx_log[i].bytes == "STP\r") t_stop = tx_log[i].t;
    }
    CHECK(count_tx("STP", from) == 1 && t_stop - t_start >= 5000 && t_stop - t_start <= 5500);
    from = tx_log.size();
    send_cmd("DCW 100");
    wait_ms(9000);
    CHECK(count_tx("DCW 100", from) == 1 && count_tx("STP", from) == 0 && sim_valve == 1);
    L_btn_stop();
    wait_ms(3000);
    CHECK(sim_valve == 0);

    // With DEBUG PRINTS off the valve states come from "input" polls only.
    sim_no_dbg = true;
    stop_verified = false;
    dose_ml.state = 100;
    from = tx_log.size();
    L_btn_cold();
    wait_ms(6000);
    CHECK(count_tx("STP", from) == 1 && sim_valve == 0);
    CHECK(stop_verified && dispensing.state == 0);
    sim_no_dbg = false;

    // No answer to the start command: a stop is sent anyway.
    dev_dead = true;
    from = tx_log.size();
    L_btn_cold();
    echo_logs = false;
    wait_ms(19000);
    echo_logs = true;
    CHECK(count_tx("DCW", from) == 1 && count_tx("STP", from) == 1 && !dose_pending);
    dev_dead = false;
    dev_buf.clear();
    wait_ms(12000);
    CHECK(link_ok.state == 1);
    control_enabled.state = false;
    dose_ml.state = 200;
  }

  // =========================================================================
  SECTION("19. Quick Action select (one entity that presses the control buttons)");
  {
    control_enabled.state = false;
    size_t from = tx_log.size();
    // Boil and cancel work without the control switch, exactly like the buttons.
    quick_action.set_index(QA_BOIL_WATER);
    wait_ms(500);
    CHECK(count_tx("EH1", from) == 1 && quick_action.index == QA_BOIL_WATER);
    wait_ms(700);
    CHECK(quick_action.index == QA_READY);       // back to "Ready" after one second
    quick_action.set_index(QA_CANCEL_BOIL);
    wait_ms(1300);
    CHECK(count_tx("EH0", from) == 1 && quick_action.index == QA_READY);
    // A dose is refused while "Control Enabled" is off.
    quick_action.set_index(QA_DISPENSE_COLD);
    wait_ms(1300);
    CHECK(count_tx("DCW", from) == 0);
    CHECK(last_cmd_result.state == "DCW -> BLOCKED: turn on 'Control Enabled' first");
    // With the switch on: start, six seconds for 200 mL, stop.
    control_enabled.state = true;
    dose_ml.state = 200;
    flow_rate.state = 2;
    from = tx_log.size();
    quick_action.set_index(QA_DISPENSE_COLD);
    wait_ms(9000);
    CHECK(count_tx("DCW", from) == 1 && count_tx("STP", from) == 1 && !dose_pending);
    CHECK(stop_verified);
    quick_action.set_index(QA_DISPENSE_HOT);
    wait_ms(9000);
    CHECK(count_tx("DHW", from) == 1 && count_tx("STP", from) == 2 && !dose_pending);
    // "Ready" sends nothing, "Stop Dispensing" sends one stop.
    from = tx_log.size();
    quick_action.set_index(QA_READY);
    wait_ms(300);
    CHECK(count_tx("EH1", from) + count_tx("EH0", from) + count_tx("DCW", from) + count_tx("DHW", from) +
          count_tx("STP", from) == 0);
    quick_action.set_index(QA_STOP_DISPENSING);
    wait_ms(2500);
    CHECK(count_tx("STP", from) == 1);
    // While a dose is running, choosing a dispense option again stops the
    // water instead of starting a second dose. Apple Home sends the same
    // choice again when a lit switch is tapped.
    dose_ml.state = 1000;                        // a 30 second dose
    from = tx_log.size();
    quick_action.set_index(QA_DISPENSE_COLD);
    wait_ms(3000);
    CHECK(count_tx("DCW", from) == 1 && count_tx("STP", from) == 0 && dose_pending);
    quick_action.set_index(QA_DISPENSE_COLD);
    CHECK(user_cmd_request == "STP" && dose_request_ms == 0);   // only the stop button was pressed
    wait_ms(2500);
    CHECK(count_tx("DCW", from) == 1 && count_tx("STP", from) == 1 && !dose_pending);
    from = tx_log.size();
    quick_action.set_index(QA_DISPENSE_COLD);
    wait_ms(3000);
    CHECK(count_tx("DCW", from) == 1 && dose_pending);
    quick_action.set_index(QA_DISPENSE_HOT);     // the other dispense option stops it as well
    wait_ms(2500);
    CHECK(count_tx("DHW", from) == 0 && count_tx("STP", from) == 1 && !dose_pending);
    wait_ms(1500);
    CHECK(quick_action.index == QA_READY && deferred_actions.empty());
    control_enabled.state = false;
    dose_ml.state = 200;
  }

  // =========================================================================
  SECTION("20. Amount Preset select (fixed amounts, in step with Dispense Amount)");
  {
    // Start-up, order A: the select publishes "Custom" first, then the number restores 200.
    amount_preset.has = false;
    amount_preset.index = 0;
    dose_ml.state = NAN;
    amount_preset.set_index(AP_CUSTOM);
    wait_ms(300);
    dose_ml.set(200);
    CHECK(amount_preset.index == AP_200_ML);
    // The same with 0, which is what the device holds before the first value.
    amount_preset.has = false;
    amount_preset.index = 0;
    dose_ml.state = 0;
    amount_preset.set_index(AP_CUSTOM);
    wait_ms(300);
    CHECK(amount_preset.index == AP_CUSTOM && dose_ml.state == 0);
    dose_ml.set(250);
    CHECK(amount_preset.index == AP_250_ML);
    // Order B: the number first, then the select's own "Custom".
    amount_preset.has = false;
    amount_preset.index = 0;
    dose_ml.state = NAN;
    dose_ml.set(200);
    CHECK(amount_preset.index == AP_200_ML);
    amount_preset.set_index(AP_CUSTOM);
    CHECK(amount_preset.index == AP_CUSTOM);     // corrected after the short delay
    wait_ms(300);
    CHECK(amount_preset.index == AP_200_ML && dose_ml.state == 200);
    // Choosing a preset writes the amount once and does not start a dose.
    size_t from = tx_log.size();
    int sets = dose_ml.sets;
    amount_preset.set_index(AP_500_ML);
    wait_ms(300);
    CHECK(dose_ml.state == 500 && dose_ml.sets == sets + 1 && amount_preset.index == AP_500_ML);
    CHECK(count_tx("DCW", from) + count_tx("DHW", from) + count_tx("STP", from) == 0);
    // Choosing the preset that is already set writes nothing.
    sets = dose_ml.sets;
    amount_preset.set_index(AP_500_ML);
    CHECK(dose_ml.sets == sets);
    // An amount typed in Home Assistant: a preset value selects the preset, any other value "Custom".
    dose_ml.set(330);
    CHECK(amount_preset.index == AP_330_ML);
    dose_ml.set(180);
    CHECK(amount_preset.index == AP_CUSTOM && dose_ml.state == 180);
    wait_ms(300);
    CHECK(amount_preset.index == AP_CUSTOM && dose_ml.state == 180);
    // "Custom" chosen by hand while the amount is a preset goes back to that preset.
    dose_ml.set(250);
    amount_preset.set_index(AP_CUSTOM);
    wait_ms(300);
    CHECK(amount_preset.index == AP_250_ML && dose_ml.state == 250);
    // Every preset writes the number that stands in its text.
    for (size_t k = 1; k < amount_preset.options.size(); k++) {
      amount_preset.set_index(k);
      CHECK(dose_ml.state == (float) preset_ml[k] && amount_preset.index == k);
    }
    // An amount outside the limits of the number is refused and changes nothing.
    dose_ml.set(5000);
    CHECK(dose_ml.state == (float) preset_ml[amount_preset.options.size() - 1]);
    // The chosen amount is what "Dispense Cold" pours: 500 mL at 2 L/min is 15 seconds.
    amount_preset.set_index(AP_500_ML);
    control_enabled.state = true;
    flow_rate.state = 2;
    from = tx_log.size();
    quick_action.set_index(QA_DISPENSE_COLD);
    wait_ms(14000);
    CHECK(count_tx("DCW", from) == 1 && count_tx("STP", from) == 0 && dose_pending);
    wait_ms(3000);
    CHECK(count_tx("STP", from) == 1 && !dose_pending);
    control_enabled.state = false;
    dose_ml.set(200);
    wait_ms(1500);
    CHECK(amount_preset.index == AP_200_ML && deferred_actions.empty());
  }

  // =========================================================================
  SECTION("21. invariants over the whole run");
  {
    // No empty line was ever sent, and nothing but printable ASCII plus CR.
    CHECK(!tami4_uart.tx.empty() && tami4_uart.tx[0] != '\r');
    CHECK(tami4_uart.tx.find("\r\r") == std::string::npos);
    for (unsigned char ch : tami4_uart.tx) CHECK(ch == '\r' || (ch >= 0x20 && ch <= 0x7E));
    for (auto &r : tx_log) CHECK(r.bytes.size() >= 2 && r.bytes.size() <= 30 && r.bytes.back() == '\r');
    // Whatever stood in the controller's "previous command" slot after one of our
    // actuating commands was replaced by a read-only one right away.
    auto read_only = [](const std::string &b) {
      return b == "temp\r" || b == "input\r" || b == "get_errors_bitmap\r" || b == "get_wu\r" || b == "ver\r" ||
             b == "get_hwt_type\r" || b == "get_selftest_results\r" || b == "ls\r" || b == "output\r";
    };
    int others = 0;
    for (size_t i = 0; i + 1 < tx_log.size(); i++) {
      if (read_only(tx_log[i].bytes)) continue;
      others++;
      // One exception: after a start command that got no answer, the stop
      // goes out first and the harmless read right after it.
      bool ok_next = read_only(tx_log[i + 1].bytes) || (tx_log[i + 1].bytes == "STP\r" && tx_log[i].bytes != "STP\r");
      if (!ok_next) printf("not followed by a read: %s then %s\n", tx_log[i].bytes.c_str(), tx_log[i + 1].bytes.c_str());
      CHECK(ok_next);
    }
    printf("%d commands that are not verified reads, each followed by a read\n", others);
    // The simulator executed the actuating test command exactly as often as it was sent.
    CHECK(count_exec("FAKEACT 200") == 1 && count_exec("FAKEACT 1") == 1 && count_exec("FAKEACT 2") == 1);
    printf("total commands sent: %zu, simulated time: %u s\n", tx_log.size(), (unsigned) (now_ms / 1000));
  }

  printf("\nALL HARNESS CHECKS PASSED\n");
  return 0;
}
'''

with open(out_path, "w") as out:
    out.write(PRELUDE)
    out.write("\n".join(entity_decls) + "\n\n")
    out.write("// globals, generated from the YAML\n" + "\n".join(global_decls) + "\n\n#define id(x) (x)\n")
    for name, body in lambdas.items():
        out.write("\nstatic auto %s = []() {\n%s\n};\n" % (name, body))
    out.write("\n".join(auto_cpp) + "\n")
    out.write(POSTLUDE)
print("wrote", out_path, "with", len(lambdas), "lambdas,", len(global_decls), "globals")
