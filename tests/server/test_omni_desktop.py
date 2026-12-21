"""Run with python -m unittest discover -s tests/server -p test_omni_desktop.py."""

import os
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from ultron import owner_lock, phone_link, ultron_desktop
from ultron.server import local_skills
from ultron.speech import personal
from ultron.server import assistant_tools as notes
from ultron.server import browser_control, desktop_control, pc_control, pilot_mode, ultron_safety, vision_mode
from ultron.server import ultron_brain as brain
from ultron.server import ultron_omni as omni


class DesktopTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.multiple(
            omni, HOME=root, STATE_FILE=root / "settings.json", OMNI_DB=root / "jobs.db",
            AUDIT_FILE=root / "audit.log", STUDIO_DIR=root / "studio",
        ))
        stack.enter_context(patch.object(ultron_safety, "DB_PATH", root / "notes.db"))
        stack.enter_context(patch.object(personal, "PROFILE", root / "profile.json"))
        stack.enter_context(patch.multiple(local_skills, LIBRARY=root / "Library", DEVICE_CONFIG=root / "devices.json"))
        stack.enter_context(patch.multiple(brain, _DRAFTS={}, _FINAL={}, _VISION={},
                                           _history_file=lambda: root / "history.jsonl",
                                           _KEY_FAILED={}, _KEY_TURN={"n": 0}))
        stack.enter_context(patch.multiple(notes, is_own_echo=lambda _: False, remember_said=lambda _: None,
                                           _LAST_FILES={}))
        self.root = root
        self.app = FastAPI()
        self.app.include_router(brain.ultron_router)
        self.client = stack.enter_context(TestClient(self.app, base_url="http://127.0.0.1"))

    def ask(self, message, stream=False, **options):
        response = self.client.post(
            "/v1/ultron/reply" + ("/stream" if stream else ""),
            json={"messages": [{"role": "user", "content": message}], **options},
        )
        self.assertEqual(response.status_code, 200)
        return response.text if stream else response.json()["text"]

    def test_private_camera_and_chat_both_routes(self):
        def local(*args, **kwargs):
            self.assertTrue(kwargs["private"])
            yield "Local reply."
            return {"content": "Local reply."}

        with patch.object(brain, "_local_stream", local), patch.object(brain, "_prefetch") as prefetch, \
                patch.object(vision_mode, "look", return_value="blue") as look, \
                patch.object(brain, "_endpoint", side_effect=AssertionError("cloud")), \
                patch.object(pilot_mode, "active", return_value=True):
            for streaming in (False, True):
                text = self.ask("My name is Example. What color?", streaming, image="image", local_only=True)
                self.assertEqual(text, "Local reply.")
                self.assertTrue(look.call_args.kwargs["local_only"])
            prefetch.assert_not_called()
        self.assertEqual(notes.memory_facts(), [])

    def test_stop_before_camera_or_tools(self):
        with patch.object(vision_mode, "look") as look, patch.object(brain, "_chat_stream") as chat:
            self.assertIn("Emergency", self.ask("Emergency stop", image="image"))
            self.assertIn("Emergency", self.ask("Look at this", True, image="image"))
            self.assertFalse(omni.active())
            self.assertEqual(self.client.post("/v1/ultron/speak", json={"text": "private"}).status_code, 409)
            self.assertFalse(self.client.post("/v1/ultron/pilot?on=true").json()["on"])
            look.assert_not_called()
            chat.assert_not_called()

    def test_no_network_on_private_vision_without_model(self):
        with patch.object(vision_mode, "local_model", return_value=None), \
                patch.object(vision_mode.httpx, "post") as post:
            self.assertEqual(vision_mode.look("/9j/", "color", local_only=True), "")
            post.assert_not_called()

    def test_private_tool_and_confirmation_isolation(self):
        brain._DRAFTS["voice"] = {"kind": "pc", "action": "close_app", "args": {}}
        with patch.object(pc_control, "execute") as execute, patch.object(brain, "_instant", return_value="skip"):
            self.assertEqual(self.ask("yes", local_only=True), "skip")
            execute.assert_not_called()
        for name in ("close_app", "set_startup", "open_url", "forget", "power"):
            self.assertFalse(omni.auto_confirm_allowed(name, {"action": name}, "pc_control"))
        self.assertIn("unavailable", brain._run_tool("private:test", "web_search", {}))

    def test_invalid_settings_fail_closed(self):
        omni.STATE_FILE.write_text('{"kill_switch":"false"}')
        self.assertTrue(omni.kill_switch())
        self.assertTrue(omni.offline())

    def test_memory_recall_and_correction(self):
        self.assertEqual(omni.extract_facts("I am from Chennai."), ["User lives in Chennai."])
        self.assertEqual(omni.extract_facts("What is my favorite color?"), [])
        notes.save_fact("Atlas project uses WebGL")
        for n in range(45):
            notes.save_fact(f"Other project {n}")
        self.assertIn("Atlas", self.ask("What do you remember about Atlas?"))
        for color in ("blue", "red", "blue"):
            self.assertTrue(notes.save_fact(f"My favorite color is {color}"))
            self.assertEqual(notes.memory_facts()[0], f"My favorite color is {color}")
        self.assertFalse(notes.save_fact("my favorite color is blue."))
        self.assertNotIn("My favorite color is red", notes.memory_facts())

    def test_literal_memory_deletion(self):
        notes.save_fact("100% ready")
        notes.save_fact("Other")
        action = notes.run("forget", {"fact": "%"}, "forget 100%")
        self.assertEqual(len(notes.memory_facts()), 2)
        notes.execute(action["action"], action["args"])
        self.assertEqual(notes.memory_facts(), ["Other"])

    def test_recurring_commands_and_approval(self):
        self.assertFalse(omni._parse_days("mondayx"))
        self.assertIsNone(omni._parse_at("20:15 pm"))
        self.assertEqual(omni._parse_at("12 am"), "00:00")
        self.assertIn("Scheduled", self.ask("Open Calculator every weekday at 9 am"))
        self.assertIn("already exists", self.ask("Open Calculator every weekday at 9 am"))
        self.assertIn("09:00", self.ask("List my routines"))
        self.assertIn("Say yes", self.ask("Delete automation 1"))
        self.assertEqual(len(omni.list_automations()), 1)
        self.assertIn("Removed", self.ask("yes"))
        self.assertEqual(omni.list_automations(), [])

    def test_history_retries_and_secret_redaction(self):
        turn = {"id": "test", "role": "user", "text": "password: example-only"}
        self.assertEqual(brain._append_history({"entries": [turn, turn]})["added"], 1)
        self.assertEqual(brain._append_history({"entries": [turn]})["added"], 0)
        self.assertNotIn("example-only", brain._history_tail(10)[0]["text"])

    def test_model_choice(self):
        with patch.dict(os.environ, ULTRON_PROVIDER="nvidia"), patch.object(brain, "BRAIN_MODEL", "super-vl"):
            self.assertIn("lightning", brain._choose_model("Tell me a joke"))
            self.assertEqual(brain._choose_model("Debug this code"), "super-vl")
            self.assertIn("ultra", brain._choose_model("Review this", "deep"))

    def test_no_battery_and_power(self):
        with patch.object(pc_control.psutil, "sensors_battery", return_value=None):
            self.assertIn("doesn't report", self.ask("Battery level"))
        battery = Mock(percent=75, power_plugged=False, secsleft=600)
        with patch.object(pc_control.psutil, "sensors_battery", return_value=battery):
            self.assertIn("75 percent", self.ask("Battery status"))
            self.assertEqual(pc_control.battery_status()["minutes_remaining"], 10)

    def test_mic_threshold(self):
        gate = ultron_desktop.speech_threshold
        self.assertLess(gate(25, .5), 150)
        self.assertLess(gate(25, .8), gate(25, .3))
        self.assertGreater(gate(250, .5), gate(25, .5))
        self.assertGreater(gate(25, .5, True), gate(25, .5))

    def test_scene_composition_and_limits(self):
        _, body = omni._scene_parts("3 red cubes and 2 gold spheres in a circle")
        self.assertEqual(body.count("#ff2a1f"), 3)
        self.assertEqual(body.count("#ffc247"), 2)
        self.assertLessEqual(len(omni._scene_parts("99 cubes")[1].splitlines()), 24)
        self.assertNotIn("unpkg", omni._SCENE_HTML)

    def test_browser_failed_navigation(self):
        page = Mock()
        page.goto.return_value = Mock(status=404, ok=False)
        worker = Mock()
        worker._page.return_value = page
        worker.call.side_effect = lambda fn: fn(worker)
        with patch.object(browser_control, "_w", return_value=worker):
            self.assertIn("404", browser_control.execute("browser_goto", {"url": "https://example.org/"}))


    def test_private_brain_voice_prefers_offline_voice(self):
        def ask(local_only):
            mouth = Mock(gen=0)
            resp = Mock()
            resp.iter_text.return_value = iter(["Hello sir."])
            ctx = Mock()
            ctx.__enter__ = Mock(return_value=resp)
            ctx.__exit__ = Mock(return_value=False)
            with patch.object(ultron_desktop.httpx, "stream", return_value=ctx), \
                    patch.object(omni, "state", return_value={**omni._DEFAULTS, "local_only": local_only}):
                ultron_desktop.Brain(mouth).ask("hi")
            return mouth.say.call_args.kwargs.get("private")

        self.assertIs(ask(True), True)
        self.assertIs(ask(False), False)

    def test_remote_phone_cannot_approve_a_desktop_draft(self):
        key = self.root / "phone.key"
        key.write_text("test-pairing-key", encoding="utf-8")
        brain._DRAFTS["voice"] = {"ts": time.time(), "kind": "pc", "mod": "ultron.server.pc_control",
                                 "say": "Confirm?", "action": "noop", "args": {}}

        def fake_stream(*args, **kwargs):
            yield "Remote reply."
            return {"content": "Remote reply."}

        with patch.object(phone_link, "KEY", key), patch.object(brain, "_chat_stream", fake_stream):
            client = TestClient(self.app, base_url="http://mypc.tail1234.ts.net",
                                headers={phone_link.HEADER: "test-pairing-key"})
            response = client.post("/v1/ultron/reply", json={
                "conversation_id": "voice",
                "messages": [{"role": "user", "content": "yes"}],
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["text"], "Remote reply.")
        self.assertIn("voice", brain._DRAFTS)

    def test_conversation_id_is_validated(self):
        with self.assertRaises(ValidationError):
            brain._ReplyRequest(conversation_id="bad id!", messages=[{"role": "user", "content": "hi"}])
        self.assertEqual(
            brain._ReplyRequest(conversation_id="paired-phone", messages=[]).conversation_id,
            "paired-phone",
        )

    def test_file_search_results_belong_to_their_conversation(self):
        with tempfile.TemporaryDirectory() as folder:
            alpha, beta = Path(folder) / "alpha.txt", Path(folder) / "beta.txt"
            alpha.write_text("a", encoding="utf-8")
            beta.write_text("b", encoding="utf-8")
            notes._LAST_FILES.update({
                "voice": (time.monotonic(), [alpha]),
                "phone:voice": (time.monotonic(), [beta]),
            })
            out = notes.run("move_file", {"number": 1, "to_folder": "Documents"}, "",
                            conversation="phone:voice")
            self.assertIn("beta.txt", out["confirm"])
            self.assertNotIn("alpha.txt", out["confirm"])
            notes._LAST_FILES["voice"] = (time.monotonic() - 301, [alpha])
            self.assertIn("search first", notes.run(
                "move_file", {"number": 1, "to_folder": "Documents"}, "", conversation="voice"))

    def test_keys_that_submit_or_delete_need_confirmation(self):
        self.assertTrue(desktop_control.keys_need_confirmation("enter"))
        self.assertTrue(desktop_control.keys_need_confirmation("ctrl+enter"))
        self.assertTrue(desktop_control.keys_need_confirmation("alt+f4"))
        self.assertFalse(desktop_control.keys_need_confirmation("f12"))
        self.assertFalse(desktop_control.keys_need_confirmation("ctrl+s"))

    def test_local_only_blocks_restart_and_voice_setup(self):
        self.assertIn("isn't available", self.ask("restart yourself", local_only=True))
        self.assertIn("isn't available", self.ask("learn my voice", local_only=True))
        self.assertIn("isn't available", self.ask("open pilot mode", local_only=True))

    def test_stop_phrase_works_while_speaking(self):
        self.assertTrue(ultron_desktop._STOP.match("Stop."))
        self.assertTrue(ultron_desktop._STOP.match("podhum"))
        self.assertFalse(ultron_desktop.is_barge_in("stop", ["A long sentence Ultron is saying now"]))
        self.assertTrue(ultron_desktop.is_barge_in("what is the weather", ["A long sentence Ultron is saying now"]))

    def test_nvidia_keys_fail_over(self):
        from ultron.server import cloud_router

        key_file = self.root / "keys.env"
        key_file.write_text("NVIDIA_API_KEY=from-file\n", encoding="utf-8")
        env = {
            "ULTRON_PROVIDER": "nvidia",
            "NVIDIA_API_KEY": "first",
            "NVIDIA_API_KEY_2": "second",
        }
        calls = []

        def fake_stream(method, url, json=None, headers=None, timeout=None):
            calls.append(headers["Authorization"])
            if len(calls) == 1:
                request = brain.httpx.Request("POST", url)
                raise brain.httpx.HTTPStatusError(
                    "401", request=request, response=brain.httpx.Response(401, request=request)
                )
            ctx, resp = Mock(), Mock()
            resp.iter_lines.return_value = iter([
                'data: {"model":"m","choices":[{"delta":{"content":"Hello"}}]}',
                "data: [DONE]",
            ])
            ctx.__enter__ = Mock(return_value=resp)
            ctx.__exit__ = Mock(return_value=False)
            return ctx

        with patch.dict(os.environ, env), \
                patch.object(cloud_router, "_CLOUD_ENV_FILE", key_file), \
                patch.object(brain.httpx, "stream", side_effect=fake_stream):
            self.assertEqual(set(brain._nvidia_keys()), {"first", "second", "from-file"})
            gen = brain._chat_stream([{"role": "user", "content": "hi"}], False)
            out = []
            try:
                while True:
                    out.append(next(gen))
            except StopIteration as stop:
                message = stop.value
        self.assertEqual("".join(out), "Hello")
        self.assertEqual(message["content"], "Hello")
        self.assertEqual(len(calls), 2)
        self.assertNotEqual(calls[0], calls[1])
        self.assertTrue(brain._key_failed(calls[0].removeprefix("Bearer ")))
        self.assertFalse(brain._key_failed(calls[1].removeprefix("Bearer ")))

    def test_provider_isolation_and_cooldown(self):
        with patch.dict(os.environ, {"ULTRON_PROVIDER": "openai", "OPENAI_API_KEY": "correct"}):
            self.assertEqual(brain._provider_keys(), [None])
            self.assertEqual(brain._endpoint("test", key="wrong")[1]["Authorization"], "Bearer correct")
        with patch.object(brain, "_nvidia_keys", return_value=["mock"]), \
                patch.dict(os.environ, {"ULTRON_PROVIDER": "nvidia"}), \
                patch.object(brain.time, "monotonic", return_value=1500) as clock:
            brain._mark_key_failed("mock")
            self.assertEqual(brain._provider_keys(), [])
            with patch.object(brain, "_local", return_value={"content": "local"}), patch.object(brain.httpx, "post") as post:
                self.assertEqual(brain._chat([], False)["content"], "local")
                post.assert_not_called()
            clock.return_value = 1801
            self.assertEqual(brain._provider_keys(), ["mock"])
            with patch.dict(os.environ, {"ULTRON_API_BASE": "https://example.invalid"}):
                self.assertEqual(brain._provider_keys(), [])

    def test_vision_rotation(self):
        request = brain.httpx.Request("POST", "https://example.invalid")
        responses = [
            brain.httpx.Response(429, request=request),
            brain.httpx.Response(200, request=request, json={"choices": [{"message": {"content": "green"}}]}),
        ]
        with patch.object(brain, "_nvidia_keys", return_value=["a", "b"]), \
                patch.object(vision_mode, "_DOWN", {}), patch.object(vision_mode, "jpeg_b64", return_value="AA=="), \
                patch.object(brain.httpx, "post", side_effect=responses) as post:
            self.assertEqual(vision_mode.look("test", "color?"), "green")
            self.assertEqual([c.kwargs["headers"]["Authorization"] for c in post.call_args_list], ["Bearer a", "Bearer b"])
            self.assertEqual(brain._ordered_keys(), ["b"])

    def test_speech_examples(self):
        for phrase, label in (("tell me the curent time", "time"), ("battery evlo iruku", "battery"),
                              ("are you readdy", "ready"), ("மணி என்ன", "time"),
                              ("what is the time in paris", None), ("delete battery status", None)):
            self.assertEqual(personal.intent(phrase), label)
        self.assertTrue(ultron_desktop._STOP.fullmatch("நிறுத்து"))
        self.assertIn("நேரம்", self.ask("மணி என்ன"))
        with self.assertRaises(ValueError):
            personal.save("", "open: send something")
        personal.save("Ultron, சென்னை", "time: clock please")
        self.assertIn("சென்னை", personal.hotwords())
        self.assertEqual(personal.intent("clock please"), "time")
        personal.save("", "")
        self.assertIsNone(personal.intent("clock please"))

    def test_speech_profile_owner(self):
        path = "/v1/ultron/speech-profile"
        data = {"words": "Ultron", "examples": "ready: listening ah"}
        with patch.object(owner_lock, "KEY", self.root / "owner.key"):
            auth = {"x-ultron-owner": owner_lock.enable()}
            self.assertEqual(self.client.post(path, json=data).status_code, 403)
            self.assertEqual(self.client.delete("/v1/ultron/voice").status_code, 403)
            self.assertTrue(self.client.post(path, json=data, headers=auth).json()["saved"])
            self.assertEqual(self.client.get(path, headers=auth).json(), data)
            self.assertEqual(self.client.post(path, json={**data, "examples": "invalid"}, headers=auth).status_code, 422)
            self.assertEqual(self.client.get(path, headers=auth).json(), data)

    def test_library_approval_privacy_and_removal(self):
        local_skills.LIBRARY.mkdir()
        doc = local_skills.LIBRARY / "assembly.md"
        doc.write_text("The slider crank has a golden flywheel.", encoding="utf-8")
        (self.root / "outside.md").write_text("flywheel private", encoding="utf-8")
        with patch.object(brain, "_chat_stream", side_effect=AssertionError), \
                patch.object(vision_mode, "look", side_effect=AssertionError):
            request = "search my library for flywheel"
            self.assertIn("Local only", self.ask(request, image="frame"))
            self.assertIn("Local only", local_skills.handle(request, True, True))
            reply = self.ask(request, local_only=True, stream=True)
            self.assertIn("assembly.md", reply)
            self.assertNotIn("outside", reply)
            doc.unlink()
            self.assertNotIn("golden", self.ask(request, local_only=True))
            omni.kill("test")
            self.assertIn("Emergency", self.ask(request, local_only=True))

    def test_ocr_commands(self):
        with patch.object(local_skills, "screen", return_value="Build error") as read:
            self.assertIn("Local only", self.ask("read screen text"))
            read.assert_not_called()
            self.assertEqual(self.ask("find errors on my screen", local_only=True), "Build error")
            read.assert_called_once_with(True)

    def test_screen_read_combines_ocr_and_vision(self):
        from PIL import Image
        from ultron.server import assistant_tools

        seen = {}

        def fake_look(image, question, prompt="", local=True, prefer="", *, local_only=False):
            seen.update(question=question, local_only=local_only, prompt=prompt, image=image[:23])
            return "A terminal shows a failed build."

        async def fake_ocr(image):
            return ["error: build failed"]

        with patch.object(Image.Image, "copy", return_value=Image.new("RGB", (4, 4))), \
                patch("PIL.ImageGrab.grab", return_value=Image.new("RGB", (8, 8))) as grab, \
                patch.object(local_skills, "recognize", fake_ocr), \
                patch.object(vision_mode, "look", fake_look), \
                patch.object(omni, "offline", return_value=True):
            answer = assistant_tools.read_screen("what is wrong?")
        self.assertTrue(seen["local_only"])
        self.assertEqual(seen["image"], "data:image/jpeg;base64,")
        self.assertIn("what is wrong?", seen["prompt"])
        self.assertIn("failed build", answer)
        self.assertIn("error: build failed", answer)
        grab.assert_called_once_with(all_screens=True)
        # A HUD "Local only" turn must stay local even when the global setting is online.
        token = assistant_tools.LOCAL_TURN.set(True)
        try:
            with patch.object(Image.Image, "copy", return_value=Image.new("RGB", (4, 4))), \
                    patch("PIL.ImageGrab.grab", return_value=Image.new("RGB", (8, 8))), \
                    patch.object(local_skills, "recognize", fake_ocr), \
                    patch.object(vision_mode, "look", fake_look), \
                    patch.object(omni, "offline", return_value=False):
                assistant_tools.read_screen("what is wrong?")
        finally:
            assistant_tools.LOCAL_TURN.reset(token)
        self.assertTrue(seen["local_only"])
        omni.kill("test")
        self.assertIn("Emergency", assistant_tools.read_screen("screen"))

    def test_library_code_never_executes(self):
        local_skills.LIBRARY.mkdir()
        (local_skills.LIBRARY / "code.py").write_text("raise RuntimeError()\ndef f(a=[]): pass\n")
        (local_skills.LIBRARY / "broken.py").write_text("def broken(:\n")
        result = self.ask("check my library code", local_only=True)
        self.assertIn("line 2: mutable default", result)
        self.assertIn("broken.py:1:", result)

    def test_chat_omits_tools(self):
        self.assertTrue(brain._chat_only("say only ONLINE"))
        self.assertFalse(brain._chat_only("open my browser"))
        self.assertFalse(brain._chat_only("check my email"))

    def test_phone_qr_for_owner_only(self):
        with patch.object(owner_lock, "KEY", self.root / "owner.key"), \
                patch.object(phone_link, "KEY", self.root / "phone.key"), \
                patch.object(brain, "_tailnet_address", return_value="https://pc.test.ts.net"):
            auth = {"x-ultron-owner": owner_lock.enable()}
            path = "/v1/ultron/phone"
            self.assertEqual(self.client.post(path).status_code, 403)
            response = self.client.post(path, headers=auth).json()
            self.assertTrue(response["qr"].startswith("data:image/png;base64,"))
            self.assertTrue(phone_link.verify(response["key"]))
            self.assertEqual(self.client.delete(path).status_code, 403)
            self.assertFalse(self.client.delete(path, headers=auth).json()["paired"])

    def test_tracker_is_the_only_embeddable_document(self):
        from fastapi.responses import HTMLResponse
        from ultron.server.middleware import create_security_middleware

        app = FastAPI()
        app.add_middleware(create_security_middleware())

        @app.get("/{path:path}")
        def page(path: str):
            return HTMLResponse("", headers={"Access-Control-Allow-Origin": "*"})

        with TestClient(app) as client:
            self.assertEqual(client.get("/ultron").headers["x-frame-options"], "DENY")
            headers = client.get("/vision-tracker/index.html").headers
            self.assertEqual(headers["x-frame-options"], "SAMEORIGIN")
            self.assertIn("camera=()", headers["permissions-policy"])

    def test_device_scope_and_verification(self):
        local_skills.DEVICE_CONFIG.write_text(
            '{"url":"http://127.0.0.1:8123","entities":{"desk":"light.desk","rover":"vacuum.rover"}}')
        with patch.dict(os.environ, {"HOME_ASSISTANT_TOKEN": "fake"}), \
                patch.object(owner_lock, "allowed", return_value=True), \
                patch.object(local_skills.httpx, "Client") as client:
            omni.set_state(enabled=True)
            self.assertIn("approved", local_skills.handle("turn on light rover", True, False))
            client.assert_not_called()
            conn = client.return_value.__enter__.return_value
            state = conn.get.return_value.raise_for_status.return_value
            state.json.return_value = {"entity_id": "light.desk", "state": "off"}
            self.assertIn("could not be verified", local_skills.handle("turn on light desk", True, False))
            state.json.return_value["state"] = "on"
            self.assertEqual(local_skills.handle("turn on light desk", True, False), "desk: on")

    def test_diagnostic_plan_continues_after_error(self):
        with patch.object(brain.httpx, "get", side_effect=TimeoutError), \
                patch.object(brain, "_project_check", return_value="checked"):
            result = self.ask("run diagnostics", local_only=True)
            self.assertIn("TimeoutError", result)
            self.assertIn("Project: checked", result)

    def test_engine(self):
        _, script = omni._scene_parts("3D single cylinder engine")
        self.assertIn("rodLength", script)
        self.assertIn("resetMechanism", script)

    def auto_memory(self, message, **options):
        def fake_stream(*args, **kwargs):
            yield "Noted, sir."
            return {"content": "Noted, sir."}

        with patch.object(brain, "_chat_stream", fake_stream):
            return self.ask(message, **options)

    def test_auto_memory_skips_private_turns(self):
        self.auto_memory("I am from Chennai.", local_only=True)
        self.assertEqual(notes.memory_facts(), [])
        self.auto_memory("I am from Chennai.")
        self.assertEqual(notes.memory_facts(), ["User lives in Chennai."])


if __name__ == "__main__":
    unittest.main()
