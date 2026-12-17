import gc
import json
import time
import tkinter as tk
import unittest
import zipfile
from functools import partial
from unittest.mock import Mock, patch

from minecraft_server_agent.interfaces.desktop import ServerWindow
from minecraft_server_agent.application.commands import ChatReply
from minecraft_server_agent.interfaces.display import Screen
from minecraft_server_agent.interfaces.profile import Profile
from minecraft_server_agent.infrastructure.modrinth import Modrinth
from test_controller import FakeServerTestCase


class DesktopWindowTests(FakeServerTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        try:
            cls.display = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"No display available: {exc}") from exc
        cls.display.withdraw()
        cls.addClassCleanup(cls.display.destroy)

    def setUp(self):
        super().setUp()
        # Collect released Tcl variables here before a worker thread can run GC.
        gc.collect()
        self.root = tk.Toplevel(self.display)
        self.root.withdraw()
        self.addCleanup(self.close_window)
        self.path = self.jar.parent / "settings.json"
        self.window = ServerWindow(self.root, self.jar, "java", "2G", path=self.path)

    def close_window(self):
        self.window._destroy()

    def pump_until(self, condition, message):
        deadline = time.monotonic() + 5
        while not condition():
            self.assertLess(time.monotonic(), deadline, message)
            self.root.update()
            time.sleep(0.01)

    def press(self, action):
        """Trigger a button action and run the event loop until it has finished."""
        action()
        self.pump_until(lambda: not self.window.busy, "Window stayed busy")
        self.root.update()

    def controls(self):
        return (
            self.window.status.get(),
            str(self.window.start_button["state"]),
            str(self.window.stop_button["state"]),
        )

    def log_text(self):
        return self.window.log.get("1.0", "end")

    def test_start_then_stop_updates_controls(self):
        self.assertEqual(self.controls(), ("已停止", "normal", "disabled"))

        self.press(self.window._start)
        self.assertEqual(self.controls(), ("运行中", "disabled", "normal"))

        self.press(self.window._stop)
        self.assertEqual(self.controls(), ("已停止", "normal", "disabled"))
        self.assertNotIn("仍未退出", self.log_text())

    def test_input_shortcuts_history_and_local_confirmation(self):
        self.window.input.insert(0, "/backup")
        self.press(self.window._submit)
        snapshot = self.window.controller.storage.snapshots()[0]
        self.assertIn(snapshot, self.window.activity.get("1.0", "end"))
        self.assertFalse(self.window.chat.get("1.0", "end").strip())
        self.window._recall(-1)
        self.assertEqual(self.window.input.get(), "/backup")
        self.window._prefill("/restore " + snapshot)
        with patch("minecraft_server_agent.interfaces.desktop.messagebox.askyesno", return_value=False):
            self.press(self.window._submit)
        self.assertIn("已取消恢复", self.window.activity.get("1.0", "end"))
        self.press(self.window.start_button.invoke)
        self.window._prefill("/say 你好")
        self.press(self.window.send.invoke)
        self.assertEqual(self.servers[-1].commands, ["say 你好"])
        self.press(self.window.stop_button.invoke)
        self.assertFalse(self.window.chat.get("1.0", "end").strip())

    def test_home_ai_link_configure_and_chat_without_operation_noise(self):
        w = self.window
        self.assertEqual(w.ai_button["text"], "连接 AI")
        w.ai_button.invoke()
        self.assertEqual(w._current, "settings")
        self.assertEqual(w.prefs.tabs.select(), str(w.prefs.model))
        for name, value in (("use_model", True), ("model", "demo"), ("url", "https://example.test/v1"),
                            ("api_key", "never-print-this"), ("version", "1.21.11"), ("loader", "fabric")):
            w.prefs.fields[name].set(value)
        with patch.object(Modrinth, "search", return_value=[]):
            self.press(w.prefs.save.invoke)
        self.assertEqual(w.ai_button["text"], "开始对话")
        w.ai_button.invoke()
        self.assertEqual(w._current, "assistant")
        client = Mock()
        client.complete.return_value = {"role": "assistant", "content": "可以使用本机地址。"}
        w.session.agent.client = client
        w.analyze.invoke()
        self.assertIn("日志", w.input.get())
        client.complete.assert_not_called()
        self.assertFalse(w.chat.get("1.0", "end").strip())
        w._prefill("怎样连接服务器？")
        self.press(w.send.invoke)
        original = w.chat.get("1.0", "end")
        self.assertIn("怎样连接服务器？", original)
        self.assertIn("可以使用本机地址。", original)
        self.assertIn("user", w.chat.tag_names(w.chat.search("怎样", "1.0")))
        self.assertIn("assistant", w.chat.tag_names(w.chat.search("可以", "1.0")))
        self.assertEqual(w.chat.tag_cget("user", "background"), "#d6ebff")
        self.assertEqual(w.chat.tag_cget("assistant", "background"), "white")
        for text in ("/status", "/unknown", "搜索模组 demo", "/help"):
            w._prefill(text)
            self.press(w.send.invoke)
        self.press(w.summary.invoke)
        self.assertEqual(w.tabs.select(), str(w.activity_page))
        self.press(w.navigation["mods"].invoke)
        self.press(w.navigation["backups"].invoke)
        self.press(w.start_button.invoke)
        self.press(w.stop_button.invoke)
        self.assertEqual(original, w.chat.get("1.0", "end"))
        self.assertNotIn("怎样连接服务器", w.activity.get("1.0", "end"))
        client.complete.assert_called_once()

    def test_unconfigured_assistant_preserves_draft_and_does_not_echo(self):
        w = self.window
        w._prefill("还没接入 AI")
        self.press(w.send.invoke)
        self.assertEqual(w.input.get(), "还没接入 AI")
        self.assertIn("助手设置", w.footer["text"])
        self.assertFalse(w.chat.get("1.0", "end").strip())

    def test_local_install_receipts_are_not_ai_replies(self):
        w = self.window
        w._finish("chat", ChatReply("已处理。", ("回退指令 /restore 123",)), False)
        transcript = w.chat.get("1.0", "end")
        self.assertIn("已处理。", transcript)
        self.assertNotIn("/restore", transcript)
        self.assertIn("/restore 123", w.activity.get("1.0", "end"))
        w._finish("chat", ChatReply("", ("回退指令 /restore 456",)), False)
        self.assertEqual(w.chat.get("1.0", "end"), transcript)
        self.assertIn("/restore 456", w.activity.get("1.0", "end"))

    def test_grouped_mod_rows_stable_on_refresh_and_keep_file_details(self):
        folder = self.jar.parent / "mods"
        folder.mkdir()
        for version in ("1", "2", "3"):
            with zipfile.ZipFile(folder / f"example-{version}.jar", "w") as jar:
                jar.writestr("fabric.mod.json", json.dumps({"id": "example", "version": version}))
        w = self.window
        for _ in range(3):
            self.press(w.navigation["mods"].invoke)
            self.press(w.actions["/mods"].invoke)
            self.assertEqual(len(w.installed.get_children()), 1)
        self.assertIn("多份文件", w.mods_tip["text"])
        w.installed.selection_set(w.installed.get_children()[0])
        self.root.update()
        with patch("minecraft_server_agent.interfaces.desktop.messagebox.showinfo") as dialog:
            w.mod_files.invoke()
        for file in folder.iterdir():
            self.assertIn(file.name, dialog.call_args.args[1])
        self.assertEqual(len(list(folder.iterdir())), 3)
        self.assertFalse(w.chat.get("1.0", "end").strip())

    def test_stop_that_times_out_shows_waiting_until_server_exits(self):
        self.fake_options = {"exits_on_stop": False}
        controller = self.window.controller
        controller.stop = partial(controller.stop, timeout=0.05)
        self.press(self.window._start)

        self.press(self.window._stop)
        self.assertIn("已发送关闭命令，但服务器在 0.05 秒后仍未退出。", self.log_text())
        self.assertEqual(self.controls(), ("正在等待服务器退出...", "disabled", "normal"))

        self.servers[0].exit(0)
        self.pump_until(lambda: self.window.status.get() == "已停止", "Status did not follow the exit")
        self.assertEqual(self.controls(), ("已停止", "normal", "disabled"))

    def test_failed_start_shows_failure_until_next_action(self):
        self.fake_options = {"startup_lines": (), "exit_code": 1}

        self.press(self.window._start)
        self.assertIn("ERROR: Server exited during startup (exit code 1)", self.log_text())
        self.assertEqual(self.controls(), ("操作失败", "normal", "disabled"))

        self.fake_options = {}
        self.press(self.window._start)
        self.assertEqual(self.controls(), ("运行中", "disabled", "normal"))

    def test_settings_can_apply_and_reject_invalid_drafts(self):
        w = self.window
        w.navigation["settings"].invoke()
        w.prefs.fields["memory"].set("4G")
        w.prefs.fields["use_model"].set(True)
        w.prefs.fields["model"].set("test")
        w.prefs.fields["url"].set("https://example.test/v1")
        w.prefs.fields["api_key"].set("session-only")
        self.press(w.prefs.save.invoke)
        self.assertEqual(w.controller.memory, "4G")
        self.assertEqual(w.session.agent.engine, "langgraph")
        self.assertNotIn("session-only", self.path.read_text())
        self.assertEqual(w._current, "home")
        w.show("settings")
        w.prefs.fields["memory"].set("-bad")
        self.press(w.prefs.save.invoke)
        self.assertEqual(w.controller.memory, "4G")
        self.assertEqual(Profile.load(self.path).memory, "4G")
        self.assertIn("内存", w.footer["text"])

    def test_no_command_required_for_backup_restore_broadcast_and_game_settings(self):
        w = self.window
        self.press(w.start_button.invoke)
        w.broadcast.insert(0, "即将维护")
        self.press(w.announce_button.invoke)
        self.press(w.actions["/save"].invoke)
        self.assertEqual(self.servers[0].commands, ["say 即将维护", "save-all flush"])
        self.press(w.stop_button.invoke)
        w.show("settings")
        w.prefs.tabs.select(w.prefs.rules)
        w.prefs.game["players"].set("7")
        with patch("minecraft_server_agent.interfaces.desktop.messagebox.askyesno", return_value=True):
            self.press(w.prefs.save.invoke)
        self.assertEqual(w._game["max-players"], "7")
        self.press(w.navigation["backups"].invoke)
        first = w.snapshots.get_children()[0]
        w.snapshots.selection_set(first)
        self.root.update()
        with patch("minecraft_server_agent.interfaces.desktop.messagebox.askyesno", return_value=True):
            self.press(w.restore_button.invoke)
        self.assertEqual(w._game["max-players"], "20")
        self.assertEqual(len(w.snapshots.get_children()), 2)

    def test_mod_search_and_install_use_selected_id(self):
        w = self.window
        w.show("settings")
        w.prefs.fields["loader"].set("fabric")
        w.prefs.fields["version"].set("1.21.11")
        with patch.object(Modrinth, "search", return_value=[{"project": "demo", "title": "Demo Mod",
                                                              "downloads": 1200}]):
            self.press(w.prefs.save.invoke)
            self.press(w.navigation["mods"].invoke)
            w.query.insert(0, "Demo")
            self.press(w.search_button.invoke)
        self.assertEqual(w.hits.get_children(), ("demo",))
        w.hits.selection_set("demo")
        self.root.update()
        with patch.object(Modrinth, "resolve") as resolve, patch(
            "minecraft_server_agent.interfaces.desktop.messagebox.askyesno", return_value=True
        ):
            resolve.return_value.dependencies = ()
            resolve.return_value.filename = "demo.jar"
            resolve.return_value.download.return_value = b"test"
            self.press(w.install_button.invoke)
            resolve.assert_called_once_with("demo")
        self.assertEqual(len(w.installed.get_children()), 1)
        self.assertTrue((self.jar.parent / "mods/demo.jar").is_file())

    def test_mod_notice_remains_visible_after_refresh(self):
        w = self.window
        self.assertIn("暂缓", w.navigation["mods"]["text"])
        self.press(w.navigation["mods"].invoke)
        self.assertIn("暂停开发", w.mod_notice["text"])
        self.assertTrue(w.mod_notice.winfo_manager())
        self.assertEqual(str(w.actions["/mods"]["state"]), "normal")

    def test_dpi_switch_keeps_drafts_and_rescales_without_accumulation(self):
        w = self.window
        w.prefs.fields["memory"].set("4G")
        w._prefill("未发送的文字")
        for dpi in (96, 192, 144, 96):
            screen = Screen(3200, 2000, dpi)
            with patch.object(Screen, "read", return_value=screen):
                w.layout._check_monitor()
                self.root.update_idletasks()
                self.assertEqual(w.layout.screen, screen)
                self.assertEqual(int(w.start_button["padx"]), screen.px(16))
                self.assertEqual(self.root.minsize(), screen.minimum)
                self.assertEqual(w.layout.font("Microsoft YaHei UI", 14, False)["size"], -screen.px(14))
                self.assertEqual(w.prefs.fields["memory"].get(), "4G")
                self.assertEqual(w.input.get(), "未发送的文字")
                self.assertEqual(w._current, "home")

    def test_minimum_layout_keeps_home_and_save_controls_visible(self):
        w = self.window
        self.root.attributes("-alpha", 0)
        self.root.deiconify()
        self.root.geometry("%dx%d" % w.layout.screen.minimum)
        self.root.update()
        for widget in (w.copy_button, w.address, w.player_info, w.start_button, w.announce_button,
                       w.ai_button, w.ai_hint):
            self.assertTrue(widget.winfo_ismapped())
            self.assertGreaterEqual(widget.winfo_height(), widget.winfo_reqheight())
        w.show("settings")
        self.root.update()
        for widget in (w.prefs.save, w.prefs.new_server):
            self.assertTrue(widget.winfo_ismapped())
            self.assertGreaterEqual(widget.winfo_height(), widget.winfo_reqheight())

    def test_empty_first_launch_has_a_file_picker(self):
        root = tk.Toplevel(self.display)
        root.withdraw()
        w = ServerWindow(root, path=self.path)
        self.addCleanup(w._destroy)
        self.assertIsNone(w.controller)
        self.assertEqual(w._current, "settings")
        with patch("minecraft_server_agent.interfaces.preferences.filedialog.askopenfilename",
                   return_value=str(self.jar)):
            w.prefs.choose_jar()
        w.prefs.save.invoke()
        self.pump_until(lambda: not w.busy, "setup failed")
        self.assertEqual(w.controller.jar, self.jar.resolve())
        self.assertEqual(w._current, "home")
        self.assertFalse((self.jar.parent / "eula.txt").exists())

    def test_new_server_wizard_only_prepares_a_draft(self):
        w = self.window
        w.show("settings")
        selected = self.jar.parent / "new"
        selected.mkdir()
        fresh = selected / "minecraft-server-1.21.11.jar"
        fresh.touch()
        w.prefs.fields["version"].set("1.21.11")
        with patch("minecraft_server_agent.interfaces.desktop.filedialog.askdirectory",
                   return_value=str(selected)), patch.object(w.backend, "provision", return_value=fresh):
            self.press(w.prefs.new_server.invoke)
        self.assertEqual(w.controller.jar, self.jar.resolve())
        self.assertEqual(w.prefs.fields["jar"].get(), str(fresh))
        self.press(w.prefs.save.invoke)
        self.assertEqual(w.controller.jar, fresh.resolve())
        self.assertFalse((selected / "eula.txt").exists())
        with patch("minecraft_server_agent.interfaces.desktop.messagebox.askyesno", return_value=False):
            self.press(w.eula_button.invoke)
        self.assertFalse((selected / "eula.txt").exists())
        with patch("minecraft_server_agent.interfaces.desktop.messagebox.askyesno", return_value=True):
            self.press(w.eula_button.invoke)
        self.assertTrue(w._game["eula"])
        self.assertEqual(self.servers, [])


if __name__ == "__main__":
    unittest.main()
