#!/usr/bin/env python3
"""Control a Ulanzi D100H dial via Ulanzi's own SDK (Ulanzi_Studio.dylib, "KehwinDeviceManager").

The dylib comes from the Ulanzi Studio installer (3.5.10; 3.4.x builds work too). It talks to
the dial over BLE/HID and reports everything back as JSON messages through a callback. Getters are
async: getDeviceX(id) returns true when sent, the answer arrives as {"type": "deviceX", ...}.

Usage:
  scripts/ulanzi.py info                          battery, firmware, SN, LED, motor
  scripts/ulanzi.py listen                        print every message from the dial
  scripts/ulanzi.py get Battery                   -> getDeviceBattery
  scripts/ulanzi.py set MotorStrength 128         -> setDeviceMotorStrength(id, 128)
  scripts/ulanzi.py set DialMiniLedBrightness 50
  scripts/ulanzi.py call getSdkVersion            call any exported function by name
  scripts/ulanzi.py functions                     list exported get/set functions

Close Ulanzi Studio first; it holds the same connection.
"""
import ctypes as C
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # repo root
LIB_PATHS = [
    os.environ.get("ULANZI_LIB", ""),
    os.path.join(ROOT, "lib", "Ulanzi_Studio.dylib"),
    "/Applications/Ulanzi Studio.app/Contents/Frameworks/Ulanzi_Studio.dylib",
]
CUSTOM_CODE = b"BF1C7D81"  # what Ulanzi Studio passes to sdkInit

_cf = C.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
_cf.CFRunLoopRunInMode.argtypes = [C.c_void_p, C.c_double, C.c_bool]
_RUNLOOP_MODE = C.c_void_p.in_dll(_cf, "kCFRunLoopDefaultMode")

ConnCB = C.CFUNCTYPE(None, C.c_char_p, C.c_int)
MsgCB = C.CFUNCTYPE(None, C.c_char_p, C.c_char_p)

# SDK 3.x (Ulanzi Studio 3.5+) exports only KD_DeviceMethodEntry(), which returns a table: a layout
# version, then function pointers whose symbols are scrambled. These are the slots' old export names,
# worked out from the Objective-C method each one forwards to; None marks the ones it doesn't use.
SDK_TABLE_VERSION = 4
SDK_TABLE = (
    None, "registerSystemBluetoothStatusCallbackListener", "registerDeviceConnectedCallbackListener",
    "registerDeviceDisconnectedCallbackListener", "registerErrorCallbackListener",
    "registerDeviceMessageCallbackListener", "registerDeviceAudioCallbackListener", "sdkInit", None,
    "getSdkVersion", "getDeviceCount", "isDeviceExists", "getDeviceName", "getDeviceVendorId",
    "getDeviceProductId", "isDeviceActive", "getDeviceId", "getConnectionMode", None, None, None,
    "enterOfflineMode", "getDongleVersion", "getDongleFlashId", "getDeviceActive",
    "getDeviceStandbyStatus", "setDeviceStandbyStatus", "getDeviceVersion", "getDeviceHardwareVersion",
    "getDeviceFlashId", "getDongleSN", "setDongleSN", "getDeviceSN", "setDeviceSN", "getDeviceUUID",
    "setDeviceUUID", None, "getDeviceMacAddress", "getDeviceBattery", "getDeviceChargingStatus",
    "getDeviceBrightness", "setDeviceBrightness", "getDeviceAllDpi", "setDeviceDpi",
    "getDeviceAIButtonFunc", "setDeviceAIButtonFunc", "getDeviceSupportButtonFunc", "getDeviceButtonFunc",
    "setDeviceButtonFunc", "getDeviceButtonParam", "setDeviceButtonFixedFunction",
    "getDeviceScreenShutdownTime", "setDeviceScreenShutdownTime", "getDeviceReportRate",
    "setDeviceReportRate", "getDeviceSupportLedEffect", "getDeviceStandbyTime", "setDeviceStandbyTime",
    "getDeviceSleepTime", "setDeviceSleepTime", "getDeviceCursorFunctionDpi",
    "setDeviceCursorFunctionDpi", "getDeviceCountdownTime", "setDeviceCountdownTime",
    "getDeviceSupportCursorFunction", "getDeviceCursorFunctionStatus", "getDeviceCurrentCursorFunction",
    "getDeviceSpotlightStatus", "setDeviceSpotlightStatus", "getDeviceMagnifierGlassStatus",
    "setDeviceMagnifierGlassStatus", "getDeviceDigitalLaserStatus", "setDeviceDigitalLaserStatus",
    "getDevicePhysicalLaserStatus", "setDevicePhysicalLaserStatus", "getDeviceAnnotationStatus",
    "setDeviceAnnotationStatus", "getDeviceAirMouseStatus", "setDeviceAirMouseStatus",
    "getDeviceKeyPageUpLongPressFunction", "setDeviceKeyPageUpLongPressFunction",
    "getDeviceKeyPageDownLongPressFunction", "setDeviceKeyPageDownLongPressFunction",
    "getDeviceMotorVibrationParams", "setDeviceMotorVibrationParams", "getExpertMouseSWStatus",
    "setExpertMouseSWStatus", "getDeviceWheelEnableStatus", "getDeviceWheelLevel", "setDeviceWheelLevel",
    "getDeviceButtonShortcutFunction", "setDeviceButtonShortcutFunction",
    "getDeviceButtonShortcutFunction2", "setDeviceButtonShortcutFunction2",
    "getDeviceButtonShortcutFunction3", "setDeviceButtonShortcutFunction3",
    "getDeviceAudioButtonSystemMode", "setDeviceAudioButtonSystemMode", "getDeviceMotorStrength",
    "setDeviceMotorStrength", "getDeviceMicNRLevel", "setDeviceMicNRLevel", "getDeviceMicGainParam",
    "setDeviceMicGainParam", "getDeviceHooksMode", "setDeviceHooksMode", "getDeviceMuteMode",
    "setDeviceMuteMode", "getDeviceMuteEnableStatus", "setDeviceMuteEnableStatus", "getHeadphoneJackMode",
    "setHeadphoneJackMode", "getDeviceIndicatorLightAllParams", "setDeviceIndicatorLightCurrentMode",
    "setDeviceIndicatorLightAllOnModeBrightnessLevel", "setDeviceIndicatorLightWorkModeType",
    "setDeviceIndicatorLightWorkModeTime", "setDeviceIndicatorLightWorkModeBreatheLevel",
    "setDeviceIndicatorLightWorkModeBreatheBrightnessLevel",
    "setDeviceIndicatorLightWorkModeAlwaysOnBrightnessLevel", None, None, None,
    "getDeviceDialMiniLedParams", "setDeviceDialMiniLedCurrentMode", "setDeviceDialMiniLedWorkModeType",
    "setDeviceDialMiniLedWorkModeBreatheSpeed", "setDeviceDialMiniLedBrightness",
    "setDeviceDialMiniLedHeartbeat", "getMouseRAY01WheelCfgParam", "setMouseRAY01WheelCfgParam",
    "getMouseRAY01WheelWorkMode", "setMouseRAY01WheelWorkMode", "getMouseRAY01WheelLowFlag",
    "setMouseRAY01WheelLowFlag", "getDeviceWheelRatchetMode", "setDeviceWheelRatchetMode",
    "getDeviceLcdGifParam", "setDeviceLcdGifParam", "startDeviceUploadImage", "stopDeviceUploadImage",
    "setDongleReboot", "setDeviceReboot", "startDongleUpgrade", "stopDongleUpgrade", "startDeviceUpgrade",
    "stopDeviceUpgrade",
)


class SDK:
    """The functions of SDK 3.x by their old names, so they're called like the exports of 2.x."""

    def __init__(self, lib):
        entry = lib.KD_DeviceMethodEntry
        entry.restype = C.POINTER(C.c_void_p)
        table = entry()
        if table[0] != SDK_TABLE_VERSION:
            sys.exit(f"unsupported Ulanzi_Studio.dylib (function table version {table[0]})")
        self._name = lib._name
        self.names = [n for n in SDK_TABLE if n]
        for i, name in enumerate(SDK_TABLE, 1):
            if name:
                setattr(self, name, lib._FuncPtr(table[i]))


def load_sdk(path):
    lib = C.CDLL(path)
    return SDK(lib) if hasattr(lib, "KD_DeviceMethodEntry") else lib  # 2.x exports its functions


class Dial:
    def __init__(self, debug=False):
        path = next((p for p in LIB_PATHS if p and os.path.exists(p)), None)
        if not path:
            sys.exit("Ulanzi_Studio.dylib not found (set ULANZI_LIB)")
        self.lib = load_sdk(path)
        self.devices = []
        self.messages = []
        self.on_message = None
        # keep references so the callbacks aren't garbage collected
        self._cbs = (ConnCB(self._connected), ConnCB(self._disconnected), MsgCB(self._message))
        self.lib.registerDeviceConnectedCallbackListener(self._cbs[0])
        self.lib.registerDeviceDisconnectedCallbackListener(self._cbs[1])
        self.lib.registerDeviceMessageCallbackListener(self._cbs[2])
        self.lib.sdkInit.argtypes = [C.c_char_p, C.c_bool]
        saved = os.dup(2)  # sdkInit NSLogs a banner to stderr; hide it
        if not debug:
            os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
        try:
            self.lib.sdkInit(CUSTOM_CODE, debug)
        finally:
            os.dup2(saved, 2)
            os.close(saved)

    def _connected(self, dev_id, mode):
        self.devices.append(dev_id.decode())

    def _disconnected(self, dev_id, mode):
        d = dev_id.decode()
        if d in self.devices:
            self.devices.remove(d)
        self._message(dev_id, json.dumps({"type": "disconnected"}).encode())

    def _message(self, dev_id, raw):
        try:
            msg = json.loads(raw)
        except ValueError:
            msg = {"type": "raw", "data": raw.decode(errors="replace")}
        self.messages.append(msg)
        if self.on_message:
            self.on_message(dev_id.decode(), msg)

    def pump(self, seconds):
        """Run the CoreFoundation run loop so SDK callbacks fire."""
        end = time.time() + seconds
        while time.time() < end:
            _cf.CFRunLoopRunInMode(_RUNLOOP_MODE, min(0.1, max(0.0, end - time.time())), False)

    def wait_connected(self, timeout=10):
        end = time.time() + timeout
        while not self.devices and time.time() < end:
            self.pump(0.1)
        if not self.devices:
            sys.exit("no Ulanzi dial connected (is it paired/on, and Ulanzi Studio closed?)")
        return self.devices[0]

    def call(self, name, *args, restype=C.c_bool):
        fn = getattr(self.lib, name)
        fn.restype = restype
        conv = [a.encode() if isinstance(a, str) else a for a in args]
        return fn(*conv)

    def get(self, what, *args, timeout=2.0):
        """Call getDevice<what>(id, ...) and wait for its JSON reply."""
        want = "device" + what
        self.messages.clear()
        if not self.call(_fn_name("get", what, self.lib), self.devices[0], *args):
            return None
        end = time.time() + timeout
        while time.time() < end:
            self.pump(0.05)
            for m in self.messages:
                if m.get("type", "").lower() == want.lower():
                    return m
        # some replies use a different type name; hand back whatever arrived
        return self.messages[0] if self.messages else None

    def set(self, what, *args, settle=0.5):
        ok = self.call(_fn_name("set", what, self.lib), self.devices[0], *args)
        self.pump(settle)  # let the write go out (and catch any ack)
        return ok


def _fn_name(prefix, what, lib):
    for name in (f"{prefix}Device{what}", f"{prefix}{what}"):
        if hasattr(lib, name):
            return name
    sys.exit(f"no function {prefix}Device{what} / {prefix}{what}")


def _parse(a):
    if a.lower() in ("true", "on"):
        return 1
    if a.lower() in ("false", "off"):
        return 0
    try:
        return int(a, 0)
    except ValueError:
        return a


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return
    cmd, args = argv[0], [_parse(a) for a in argv[1:]]
    dial = Dial(debug=os.environ.get("ULANZI_DEBUG") == "1")

    if cmd == "functions":
        if isinstance(dial.lib, SDK):
            names = dial.lib.names
        else:
            import subprocess
            out = subprocess.run(["nm", "-gU", "-arch", "arm64", dial.lib._name],
                                 capture_output=True, text=True).stdout
            names = [l.split()[-1][1:] for l in out.splitlines()]
        print("\n".join(sorted(n for n in names if n.startswith(("get", "set")) and len(n) > 3)))
        return

    dev = dial.wait_connected()

    if cmd == "info":
        print("device:", dev)
        for what in ("Version", "Battery", "SN", "DialMiniLedParams", "MotorStrength"):
            print(json.dumps(dial.get(what)))
    elif cmd == "listen":
        dial.on_message = lambda d, m: print(json.dumps(m), flush=True)
        print(f"listening to {dev}, ctrl-c to stop", file=sys.stderr)
        try:
            while True:
                dial.pump(1)
        except KeyboardInterrupt:
            pass
    elif cmd == "get":
        print(json.dumps(dial.get(args[0], *args[1:]), indent=2))
    elif cmd == "set":
        print("ok" if dial.set(args[0], *args[1:]) else "failed")
        for m in dial.messages:
            print(json.dumps(m))
    elif cmd == "call":
        fn_args = [dev if a == "@" else a for a in args[1:]]  # "@" = device id
        if args[0] in ("getSdkVersion", "sdkVersion"):
            print(dial.call(args[0], restype=C.c_char_p).decode())
        else:
            print(dial.call(args[0], *fn_args, restype=C.c_int))
            dial.pump(1)
            for m in dial.messages:
                print(json.dumps(m))
    else:
        sys.exit(f"unknown command {cmd!r}, see --help")


if __name__ == "__main__":
    main(sys.argv[1:])
