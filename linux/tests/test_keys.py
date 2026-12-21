import glob
import os
import select
import stat
import struct
import unittest

import keys


class ParseTest(unittest.TestCase):
    def test_combos_and_sequences(self):
        self.assertEqual(keys.parse("ctrl+shift+z"), [[29, 42, 44]])
        self.assertEqual(keys.parse("esc esc"), [[1], [1]])
        self.assertEqual(keys.parse("cmd+space"), [[125, 57]])
        self.assertEqual(keys.parse("playpause"), [[164]])

    def test_keys_go_down_in_order_and_up_in_reverse(self):
        self.assertEqual(keys.events("ctrl+c"), [(29, 1), (46, 1), (46, 0), (29, 0)])

    def test_bad_specs(self):
        self.assertTrue(keys.bad("hyper+k"))
        self.assertTrue(keys.bad("ctrl+nosuchkey"))
        self.assertFalse(keys.bad("volumeup"))


def event_node(name):
    """/dev/input/eventN for the input device called name, made if missing (containers don't get new nodes)."""
    for path in glob.glob("/sys/class/input/input*/name"):
        with open(path) as f:
            if f.read().strip() != name:
                continue
        for dev in glob.glob(os.path.join(os.path.dirname(path), "event*", "dev")):
            node = "/dev/input/" + os.path.basename(os.path.dirname(dev))
            if not os.path.exists(node):
                with open(dev) as f:
                    major, minor = map(int, f.read().split(":"))
                os.makedirs("/dev/input", exist_ok=True)
                os.mknod(node, 0o600 | stat.S_IFCHR, os.makedev(major, minor))
            return node
    raise LookupError(name)


@unittest.skipUnless(os.access("/dev/uinput", os.W_OK), "needs /dev/uinput (Linux; make linux-test runs it in Docker)")
class UinputTest(unittest.TestCase):
    def setUp(self):
        self.kb = keys.Keyboard()
        self.addCleanup(self.kb.close)
        self.fd = os.open(event_node(keys.DEVICE_NAME), os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, self.fd)

    def received(self):
        """(code, value) of the key events delivered so far."""
        out, size = [], struct.calcsize("llHHi")
        while select.select([self.fd], [], [], 0.2)[0]:
            data = os.read(self.fd, size * 64)
            for i in range(0, len(data), size):
                _, _, kind, code, value = struct.unpack_from("llHHi", data, i)
                if kind == keys.EV_KEY:
                    out.append((code, value))
        return out

    def test_a_combo_reaches_the_kernel(self):
        self.kb.press("ctrl+shift+z")
        self.assertEqual(self.received(), [(29, 1), (42, 1), (44, 1), (44, 0), (42, 0), (29, 0)])

    def test_media_keys_and_sequences(self):
        self.kb.press("playpause esc esc")
        self.assertEqual(self.received(), [(164, 1), (164, 0), (1, 1), (1, 0), (1, 1), (1, 0)])
