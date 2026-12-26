"""Exercise the real CLI routing without opening a listener or starting a thread."""
from contextlib import ExitStack, redirect_stdout
from io import StringIO
import sys
import unittest
from unittest.mock import patch

import teleprompter_sync as sync


class Rehearsal(unittest.TestCase):
    def run_mode(self, mode):
        output = StringIO()
        with ExitStack() as stack:
            stack.enter_context(patch.object(sys, "argv", ["sync", "--network", mode]))
            stack.enter_context(redirect_stdout(output))
            stack.enter_context(patch.object(sync.signal, "signal"))
            stack.enter_context(patch.object(sync.threading, "Thread"))
            discover = stack.enter_context(patch.object(sync, "get_lan_ip", return_value="192.0.2.1"))
            server = stack.enter_context(patch.object(sync, "QuietThreadingHTTPServer"))
            sync.main()
        return server.call_args.args[0], discover.called, output.getvalue()

    def test_local_rehearsal(self):
        address, discovered, output = self.run_mode("none")
        self.assertEqual(address, ("127.0.0.1", 8765))
        self.assertFalse(discovered)
        self.assertIn("本机测试提词地址", output)
        self.assertNotIn("局域网/热点提词地址", output)

    def test_wifi_still_offers_phone_link(self):
        address, discovered, output = self.run_mode("wifi")
        self.assertEqual(address, ("0.0.0.0", 8765))
        self.assertTrue(discovered)
        self.assertIn("局域网/热点提词地址", output)
