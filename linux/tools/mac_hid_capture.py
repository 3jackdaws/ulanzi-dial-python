#!/usr/bin/env python3
"""macOS tool for working out the dial's HID protocol, for the Linux version (which talks to it directly).

  mac_hid_capture.py            list the dial's HID interfaces and their report descriptors (read-only)
  mac_hid_capture.py --capture [seconds]
                                also print every input report as hex until Ctrl+C. Opens the dial without
                                taking it over, so it can run next to the app or Ulanzi Studio and see what
                                the SDK gets.
"""
import ctypes as C
import sys
import time

cf = C.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
iokit = C.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
VID, PID = 0xFFF1, 0x82

for name, res, args in [
    ("CFStringCreateWithCString", C.c_void_p, [C.c_void_p, C.c_char_p, C.c_uint32]),
    ("CFNumberCreate", C.c_void_p, [C.c_void_p, C.c_int, C.c_void_p]),
    ("CFNumberGetValue", C.c_bool, [C.c_void_p, C.c_int, C.c_void_p]),
    ("CFDictionaryCreate", C.c_void_p, [C.c_void_p, C.c_void_p, C.c_void_p, C.c_long, C.c_void_p, C.c_void_p]),
    ("CFSetGetCount", C.c_long, [C.c_void_p]),
    ("CFSetGetValues", None, [C.c_void_p, C.c_void_p]),
    ("CFDataGetLength", C.c_long, [C.c_void_p]),
    ("CFDataGetBytePtr", C.c_void_p, [C.c_void_p]),
    ("CFGetTypeID", C.c_ulong, [C.c_void_p]),
    ("CFNumberGetTypeID", C.c_ulong, []),
    ("CFDataGetTypeID", C.c_ulong, []),
    ("CFRunLoopGetCurrent", C.c_void_p, []),
    ("CFRunLoopRunInMode", C.c_int32, [C.c_void_p, C.c_double, C.c_bool]),
]:
    getattr(cf, name).restype, getattr(cf, name).argtypes = res, args
for name, res, args in [
    ("IOHIDManagerCreate", C.c_void_p, [C.c_void_p, C.c_uint32]),
    ("IOHIDManagerSetDeviceMatching", None, [C.c_void_p, C.c_void_p]),
    ("IOHIDManagerCopyDevices", C.c_void_p, [C.c_void_p]),
    ("IOHIDManagerOpen", C.c_int32, [C.c_void_p, C.c_uint32]),
    ("IOHIDManagerScheduleWithRunLoop", None, [C.c_void_p, C.c_void_p, C.c_void_p]),
    ("IOHIDManagerRegisterInputReportCallback", None, [C.c_void_p, C.c_void_p, C.c_void_p]),
    ("IOHIDDeviceGetProperty", C.c_void_p, [C.c_void_p, C.c_void_p]),
]:
    getattr(iokit, name).restype, getattr(iokit, name).argtypes = res, args

REPORT_CB = C.CFUNCTYPE(None, C.c_void_p, C.c_int32, C.c_void_p, C.c_int, C.c_uint32,
                        C.POINTER(C.c_uint8), C.c_long)
REPORT_TYPES = {0: "input", 1: "output", 2: "feature"}


def cfstr(s):
    return cf.CFStringCreateWithCString(None, s.encode(), 0x08000100)  # UTF-8


def cfnum(n):
    v = C.c_int32(n)
    return cf.CFNumberCreate(None, 3, C.byref(v))  # kCFNumberSInt32Type


def prop(dev, key):
    """A device property: int for numbers, bytes for data, None otherwise."""
    ref = iokit.IOHIDDeviceGetProperty(dev, cfstr(key))
    if not ref:
        return None
    if cf.CFGetTypeID(ref) == cf.CFNumberGetTypeID():
        v = C.c_int64()
        cf.CFNumberGetValue(ref, 4, C.byref(v))  # kCFNumberSInt64Type
        return v.value
    if cf.CFGetTypeID(ref) == cf.CFDataGetTypeID():
        return C.string_at(cf.CFDataGetBytePtr(ref), cf.CFDataGetLength(ref))
    return None


def manager():
    mgr = iokit.IOHIDManagerCreate(None, 0)
    keys = (C.c_void_p * 2)(cfstr("VendorID"), cfstr("ProductID"))
    values = (C.c_void_p * 2)(cfnum(VID), cfnum(PID))
    callbacks = C.c_void_p.in_dll(cf, "kCFTypeDictionaryKeyCallBacks"), \
        C.c_void_p.in_dll(cf, "kCFTypeDictionaryValueCallBacks")
    match = cf.CFDictionaryCreate(None, keys, values, 2, C.addressof(callbacks[0]), C.addressof(callbacks[1]))
    iokit.IOHIDManagerSetDeviceMatching(mgr, match)
    return mgr


def describe(mgr):
    devices = iokit.IOHIDManagerCopyDevices(mgr)
    if not devices:
        sys.exit("no dial found: is it paired and on?")
    n = cf.CFSetGetCount(devices)
    refs = (C.c_void_p * n)()
    cf.CFSetGetValues(devices, refs)
    for i, dev in enumerate(refs):
        page, usage = prop(dev, "PrimaryUsagePage"), prop(dev, "PrimaryUsage")
        print(f"interface {i}: usage page 0x{page or 0:04x} usage 0x{usage or 0:02x}, "
              f"input {prop(dev, 'MaxInputReportSize')} / output {prop(dev, 'MaxOutputReportSize')} / "
              f"feature {prop(dev, 'MaxFeatureReportSize')} bytes")
        descriptor = prop(dev, "ReportDescriptor")
        if descriptor:
            print(f"  report descriptor ({len(descriptor)} bytes): {descriptor.hex(' ')}")


def capture(mgr, seconds=float("inf")):
    start = time.monotonic()

    @REPORT_CB
    def on_report(ctx, result, sender, kind, report_id, data, length):
        print(f"{time.monotonic() - start:8.3f} {REPORT_TYPES.get(kind, kind)} id {report_id}: "
              f"{bytes(data[:length]).hex(' ')}", flush=True)

    iokit.IOHIDManagerRegisterInputReportCallback(mgr, on_report, None)
    iokit.IOHIDManagerScheduleWithRunLoop(mgr, cf.CFRunLoopGetCurrent(), C.c_void_p.in_dll(cf, "kCFRunLoopDefaultMode"))
    if iokit.IOHIDManagerOpen(mgr, 0):  # kIOHIDOptionsTypeNone: shared, not seized
        sys.exit("can't open the dial (Input Monitoring permission for this terminal?)")
    print("capturing: press buttons and turn the knob, Ctrl+C to stop", flush=True)
    end = start + seconds
    try:
        while time.monotonic() < end:
            cf.CFRunLoopRunInMode(C.c_void_p.in_dll(cf, "kCFRunLoopDefaultMode"), 1.0, False)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    mgr = manager()
    describe(mgr)
    if "--capture" in sys.argv:
        args = sys.argv[sys.argv.index("--capture") + 1:]
        capture(mgr, float(args[0]) if args else float("inf"))
