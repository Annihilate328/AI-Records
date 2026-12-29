"""Synthetic app-server replies only. Never invoke an installed Codex."""
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import skill_status as status


def line(payload):
    return json.dumps(payload, ensure_ascii=False).encode("utf8") + b"\n"


class SkillStatusTest(unittest.TestCase):
    def setUp(self):
        scratch = BASE/"build/discovery142"
        scratch.mkdir(parents=True, exist_ok=True)
        tmp = Path(self.enterContext(TemporaryDirectory(dir=scratch)))
        self.home, self.cwd = tmp/"用户 目录", tmp/"工作目录"
        self.home.mkdir()
        self.cwd.mkdir()
        self.init = {"id": 1, "result": {"codexHome": str(self.home)}}
        self.save, self.find = [
            {"name": name, "path": str(self.home/"skills"/name/"SKILL.md"), "enabled": True}
            for name in ("save-discussion", "find-discussion")]
        self.row = {"cwd": str(self.cwd), "skills": [self.save, self.find], "errors": []}
        self.reply = {"id": 2, "result": {"data": [self.row]}}

    def check(self, save, find, raw=None):
        process = Mock(stdout=BytesIO(raw if raw is not None else line(self.init) + line(self.reply)),
                       stdin=BytesIO())
        with patch.object(status, "_cli", return_value="fake"), \
                patch.object(subprocess, "Popen", return_value=process):
            result = status.discover(self.cwd, self.home)
        self.assertEqual([item["name"] for item in result], ["save-discussion", "find-discussion"])
        self.assertEqual([item["state"] for item in result], [save, find])
        self.assertNotIn("PRIVATE", str(result))
        for item in result:
            self.assertTrue(item["message"])
            self.assertEqual(set(item), {"name", "state", "message", "path"})
        return result

    def test_exchange_requests_only_fresh_discovery(self):
        output = BytesIO()
        incoming = BytesIO(line(self.init) + line({"method": "notice"}) + line(self.reply))
        result = status._exchange(output, incoming, self.cwd, self.home)
        init, ready, query = map(json.loads, output.getvalue().splitlines())
        self.assertEqual((init["method"], init["id"]), ("initialize", 1))
        self.assertEqual(ready, {"method": "initialized"})
        self.assertEqual(query, {"id": 2, "method": "skills/list",
                                  "params": {"cwds": [str(self.cwd)], "forceReload": True}})
        self.assertEqual([r["state"] for r in result], ["ready", "ready"])
        self.assertEqual([r["path"] for r in result], [self.save["path"], self.find["path"]])

    def test_different_home_stops_before_query(self):
        self.init["result"]["codexHome"] = str(self.cwd)
        output = BytesIO()
        with self.assertRaises(ValueError):
            status._exchange(output, BytesIO(line(self.init)), self.cwd, self.home)
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        self.check("error", "error")

    def test_disabled_missing_and_unrelated(self):
        self.save["enabled"] = False
        self.row["skills"] = [self.save, dict(self.find, name="PRIVATE", path=str(self.cwd/"PRIVATE"))]
        self.row["errors"] = [{"path": str(self.cwd/"PRIVATE"), "message": "PRIVATE"}]
        save, find = self.check("disabled", "missing")
        self.assertEqual(save["path"], self.save["path"])
        self.assertEqual(find["path"], "")

    def test_duplicates_swapped_names_and_wrong_path(self):
        self.row["skills"].append(dict(self.save))
        self.check("conflict", "ready")
        self.row["skills"].pop()
        self.save["path"] = str(self.cwd/"PRIVATE/SKILL.md")
        self.check("conflict", "ready")
        self.save["path"] = self.find["path"]
        self.check("conflict", "conflict")
        self.row["skills"] = [dict(self.find, name="PRIVATE")]
        self.check("missing", "conflict")

    def test_skill_error_takes_precedence_and_never_echoes_diagnostics(self):
        self.row["errors"] = [{"path": self.save["path"], "message": "PRIVATE"}]
        self.check("error", "ready")
        self.row["skills"].remove(self.save)
        self.check("error", "ready")

    def test_requires_explicit_boolean(self):
        for value in ("true", 1, None):
            self.save["enabled"] = value
            self.check("error", "ready")
        del self.save["enabled"]
        self.check("error", "ready")

    def test_incomplete_wrong_or_ambiguous_response(self):
        for bad in (b"", b"PRIVATE\n", b"\xff\n", line({"id": 2, "error": "PRIVATE"}),
                    line(dict(self.reply, id=3)), line(dict(self.reply, error="PRIVATE")),
                    line({"id": 2, "result": {"data": []}}),
                    line({"id": 2, "result": {"data": [self.row, self.row]}})):
            self.check("error", "error", line(self.init) + bad)
        for fields in ({"cwd": str(self.home)}, {"errors": None}, {"skills": {}},
                       {"errors": [{}]}, {"skills": [dict(self.find, path="relative")]}):
            self.reply["result"]["data"] = [dict(self.row, **fields)]
            self.check("error", "error")

    def test_no_project_executable_even_if_on_path(self):
        binary = self.cwd/("codex.exe" if os.name == "nt" else "codex")
        binary.touch()
        binary.chmod(0o700)
        with patch.dict(os.environ, PATH=os.pathsep.join([".", str(self.cwd)])), \
                patch.object(subprocess, "Popen") as launch:
            self.assertEqual([s["state"] for s in status.discover(self.cwd, self.home)],
                             ["error", "error"])
            launch.assert_not_called()

    def test_launch_failure(self):
        with patch.object(status, "_cli", return_value="fake"), \
                patch.object(subprocess, "Popen", side_effect=OSError("PRIVATE")):
            result = status.discover(self.cwd, self.home)
        self.assertEqual([s["state"] for s in result], ["error", "error"])
        self.assertNotIn("PRIVATE", str(result))

    def test_timeout_kills_child_with_unfinished_line(self):
        popen = subprocess.Popen
        children = []

        def launch(args, **kwargs):
            self.assertEqual(args, ["fake", "app-server", "--listen", "stdio://"])
            self.assertEqual(kwargs["env"]["CODEX_HOME"], str(self.home))
            self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
            code = "import time; print('{', end='', flush=True); time.sleep(20)"
            children.append(popen([sys.executable, "-I", "-B", "-c", code], **kwargs))
            return children[-1]

        with patch.object(status, "_cli", return_value="fake"), \
                patch.object(subprocess, "Popen", side_effect=launch):
            start = time.monotonic()
            result = status.discover(self.cwd, self.home, timeout=0.2)
            self.assertLess(time.monotonic() - start, 5)
        self.assertIsNotNone(children[0].poll())
        self.assertEqual([s["state"] for s in result], ["error", "error"])
        self.assertIn("超时", result[0]["message"])


if __name__ == "__main__":
    unittest.main()
