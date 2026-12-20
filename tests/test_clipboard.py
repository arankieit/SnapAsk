"""Clipboard polling must never touch the real clipboard during tests."""
import sys
import unittest
from unittest.mock import Mock, patch


@unittest.skipUnless(sys.platform == "win32", "Windows clipboard")
class ClipboardTests(unittest.TestCase):
    def test_sequence_and_retry(self):
        import ask_screen as core
        import snapask_web as web
        for cls in (web.App, core.App):
            with self.subTest(app=cls.__module__):
                app = cls.__new__(cls)
                app.cfg = {"clipboard_watch": True, "clipboard_text_watch": True}
                app._capturing = app._closing = app.closing = False
                app._askbar_visible = app._overlay_visible = False
                app._askbar_state = app.askbar = app.overlay = None
                app._clip_seq = 10
                app._clip_text_seen = ""
                app.root = Mock()
                app._open_askbar_from_text = Mock()
                with patch.object(core.USER32, "GetClipboardSequenceNumber", return_value=10) as seq, \
                        patch.object(core.ImageGrab, "grabclipboard", side_effect=[OSError("busy"), None, None]) as grab, \
                        patch.object(core, "clipboard_get_text", side_effect=[None, "sample text"]) as read, \
                        patch.object(core, "clipboard_owner_exe", return_value="example.exe"):
                    app._clip_tick()
                    read.assert_not_called()
                    grab.assert_not_called()
                    seq.return_value = 11
                    app._clip_tick()
                    app._clip_tick()
                    app._clip_tick()
                    app._clip_tick()
                    self.assertEqual(grab.call_count, 3)
                    self.assertEqual(read.call_count, 2)
                    app._open_askbar_from_text.assert_called_once_with("sample text")
                    if cls is core.App:
                        self.assertEqual(app.root.after.call_count, 5)

    def test_copy_handles_failures_and_transfers_ownership(self):
        import ctypes
        import snapask_web_core as bridge
        buf = ctypes.create_string_buffer(64)
        for failure in ("lock", "open", "empty", "set", None):
            with self.subTest(failure=failure), patch.object(bridge, "_K") as kernel, \
                    patch.object(bridge, "_U") as ui:
                kernel.GlobalAlloc.return_value = 42
                kernel.GlobalLock.return_value = None if failure == "lock" else ctypes.addressof(buf)
                ui.OpenClipboard.return_value = failure != "open"
                ui.EmptyClipboard.return_value = failure != "empty"
                ui.SetClipboardData.return_value = failure != "set"
                self.assertEqual(bridge.BaseApi(None).copy_text("sample"), failure is None)
                self.assertEqual(ui.CloseClipboard.called, failure not in ("lock", "open"))
                if failure:
                    kernel.GlobalFree.assert_called_once_with(42)
                else:
                    kernel.GlobalFree.assert_not_called()
                    self.assertEqual(buf.raw[:12], "sample".encode("utf-16-le"))
