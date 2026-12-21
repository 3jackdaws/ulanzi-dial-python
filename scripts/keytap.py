"""A CGEventTap that swallows key presses system-wide, for recording bindings.

macOS handles shortcuts like cmd+tab (app switcher) and ctrl+left (Spaces) before any app sees
them, so a window can't record them; a session event tap sits in front of the Dock and can.
Needs Accessibility permission, like posting keys does.
"""
import ctypes as C

_cg = C.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
_cf = C.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")

_CALLBACK = C.CFUNCTYPE(C.c_void_p, C.c_void_p, C.c_uint32, C.c_void_p, C.c_void_p)
_cg.CGEventTapCreate.restype = C.c_void_p
_cg.CGEventTapCreate.argtypes = [C.c_uint32, C.c_uint32, C.c_uint32, C.c_uint64, _CALLBACK, C.c_void_p]
_cg.CGEventTapEnable.argtypes = [C.c_void_p, C.c_bool]
_cg.CGEventGetIntegerValueField.restype = C.c_int64
_cg.CGEventGetIntegerValueField.argtypes = [C.c_void_p, C.c_uint32]
_cg.CGEventGetFlags.restype = C.c_uint64
_cg.CGEventGetFlags.argtypes = [C.c_void_p]
_cf.CFMachPortCreateRunLoopSource.restype = C.c_void_p
_cf.CFMachPortCreateRunLoopSource.argtypes = [C.c_void_p, C.c_void_p, C.c_long]
_cf.CFMachPortInvalidate.argtypes = [C.c_void_p]
_cf.CFRunLoopGetCurrent.restype = C.c_void_p
_cf.CFRunLoopAddSource.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p]
_cf.CFRunLoopRemoveSource.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p]
_cf.CFRelease.argtypes = [C.c_void_p]
_COMMON_MODES = C.c_void_p.in_dll(_cf, "kCFRunLoopCommonModes")

SESSION_TAP, HEAD_INSERT, DEFAULT_OPTIONS = 1, 0, 0
KEY_DOWN, KEY_UP = 10, 11
DISABLED = (0xFFFFFFFE, 0xFFFFFFFF)  # tap disabled by timeout / by user input
AUTOREPEAT, KEYCODE = 8, 9  # CGEventField


class KeyTap:
    """While alive, swallows every key down/up and calls on_key(keycode, flags) for each fresh
    key down. Events arrive while the creating thread's run loop runs (Dial.pump).
    Raises OSError when macOS refuses the tap (no Accessibility permission)."""

    def __init__(self, on_key):
        self.on_key = on_key
        self._callback = _CALLBACK(self._handle)  # keep a reference: the tap calls it
        self._port = _cg.CGEventTapCreate(SESSION_TAP, HEAD_INSERT, DEFAULT_OPTIONS,
                                          (1 << KEY_DOWN) | (1 << KEY_UP), self._callback, None)
        if not self._port:
            raise OSError("can't create a keyboard event tap (needs Accessibility permission)")
        self._source = _cf.CFMachPortCreateRunLoopSource(None, self._port, 0)
        self._loop = _cf.CFRunLoopGetCurrent()
        _cf.CFRunLoopAddSource(self._loop, self._source, _COMMON_MODES)
        _cg.CGEventTapEnable(self._port, True)

    def _handle(self, proxy, kind, event, info):
        if kind in DISABLED:  # macOS turns slow taps off; turn it back on
            _cg.CGEventTapEnable(self._port, True)
            return event
        if kind == KEY_DOWN and not _cg.CGEventGetIntegerValueField(event, AUTOREPEAT):
            self.on_key(_cg.CGEventGetIntegerValueField(event, KEYCODE), _cg.CGEventGetFlags(event))
        return None  # swallow it

    def stop(self):
        if not self._port:
            return
        _cg.CGEventTapEnable(self._port, False)
        _cf.CFRunLoopRemoveSource(self._loop, self._source, _COMMON_MODES)
        _cf.CFMachPortInvalidate(self._port)
        _cf.CFRelease(self._source)
        _cf.CFRelease(self._port)
        self._port = self._source = None
