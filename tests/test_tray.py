"""Windows tray integration without changing the user's tray or running instance."""
import ctypes
import os
import queue
import sys
import threading
import unittest
from ctypes import wintypes
from unittest.mock import Mock, patch


@unittest.skipUnless(sys.platform == 'win32', 'Windows tray')
class TrayTests(unittest.TestCase):
    def test_notifications_and_native_menu(self):
        import ask_screen as core
        u = core.USER32
        ready = threading.Event()
        commands = queue.Queue()
        items = []
        u.GetMenuItemID.argtypes = [wintypes.HMENU, ctypes.c_int]
        u.GetMenuItemCount.argtypes = [wintypes.HMENU]
        u.SendMessageW.argtypes = u.PostMessageW.argtypes

        def select(menu, *args):
            items[:] = [u.GetMenuItemID(menu, i) for i in range(u.GetMenuItemCount(menu))]
            return core.TrayIcon.CMD_RESTART

        def notify(op, data):
            ready.set()
            return True

        with patch.object(core.SHELL32, 'Shell_NotifyIconW', notify), \
                patch.object(u, 'SetForegroundWindow'), patch.object(core, 'log'), \
                patch.object(u, 'TrackPopupMenu', select):
            tray = core.TrayIcon('test', commands.put)
            try:
                self.assertTrue(ready.wait(3), core.log.call_args_list)
                u.PostMessageW(tray.hwnd, tray.WM_TRAY, 1, 0x205)
                self.assertEqual(commands.get(timeout=2), 'restart')
                self.assertIn(tray.CMD_QUIT, items)
                self.assertIn(tray.CMD_RESTART, items)
                self.assertIn(tray.CMD_DATA, items)
                self.assertIn(tray.CMD_ACHIEVEMENTS, items)
                u.SendMessageW(tray.hwnd, tray.WM_TRAY, 1, 0x7B)
                self.assertEqual(commands.get(timeout=2), 'restart')
                u.PostMessageW(tray.hwnd, tray.WM_TRAY, 1, 0x202)
                self.assertEqual(commands.get(timeout=2), 'capture')
            finally:
                tray.destroy()
                tray._thread.join(2)
                self.assertFalse(tray._thread.is_alive())

    def test_restart_waits_for_existing_mutex(self):
        import ask_screen as core
        name = 'Local\\SnapAsk.TrayTest.' + str(os.getpid())
        old = core.KERNEL32.CreateMutexW(None, False, name)
        self.assertTrue(old)
        with patch.object(core, 'MUTEX_NAME', name), patch.object(core, '_mutex', None, create=True):
            try:
                def release_once(_):
                    nonlocal old
                    self.assertTrue(old)
                    self.assertTrue(core.KERNEL32.CloseHandle(old))
                    old = None

                with patch.object(core.time, 'sleep', side_effect=release_once) as wait:
                    self.assertTrue(core.acquire_after_restart())
                    wait.assert_called_once()
            finally:
                if old:
                    core.KERNEL32.CloseHandle(old)
                if core._mutex:
                    core.KERNEL32.CloseHandle(core._mutex)

    def test_restart_launch(self):
        import ask_screen as core
        for frozen in (False, True):
            app = Mock()
            with patch.object(sys, 'frozen', frozen, create=True), patch.object(core.subprocess, 'Popen') as run:
                core.restart_app(app, __file__)
                expected = [sys.executable] + ([] if frozen else [os.path.abspath(__file__)])
                self.assertEqual(run.call_args.args[0], expected + ['--restart'])
                app.quit.assert_called_once()
                run.side_effect = OSError()
                with patch.object(core, 'log'):
                    core.restart_app(app, __file__)
                app.quit.assert_called_once()
                app.toast.assert_called_once()
