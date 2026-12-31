"""Exercise the installer with synthetic releases, isolated homes and a local CLI stub."""
from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
SAVE, FIND = "save-discussion", "find-discussion"
OTHER = b'# keep this comment\n[mcp_servers.other]\ncommand = "keep"\n'


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def populate(folder, names, release):
    digests = {}
    for name in names:
        path = folder/name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = f"{release} / {name}\n".encode()
        path.write_bytes(data.replace(b"\n", b"\r\n"))
        digests[name] = hashlib.sha256(data).hexdigest()
    return digests


class ManageTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.repo, self.home, self.root = base/"工程", base/"用户", base/"资料库"
        self.skills = self.home/"skills"
        self.skills.mkdir(parents=True)
        self.config = self.home/"config.toml"
        self.config.write_bytes(OTHER)
        self.enterContext(patch.dict(os.environ, CODEX_HOME=str(self.home)))
        self.enterContext(patch.object(Path, "home", return_value=base))
        spec = importlib.util.spec_from_file_location("manage", PROJECT/"manage.py")
        self.m = m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        m.REPO = self.repo
        m.PYTHON = self.repo/".venv/Scripts/python.exe"
        m.PYTHON.parent.mkdir(parents=True)
        m.PYTHON.touch()
        for name, files in m.SKILLS.items():
            populate(self.repo/"skills"/name, files, "0.3")
        self.command = self.enterContext(patch.object(m, "command", side_effect=self.cli))
        self.enterContext(patch.object(m.subprocess, "run", side_effect=self.imports))

    def imports(self, args, check):
        self.assertEqual(args, [str(self.m.PYTHON), "-I", "-B", "-c", "import mcp, pydantic"])
        self.assertTrue(check)

    def section(self):
        return (f"[mcp_servers.{self.m.NAME}]\ncommand = {json.dumps(str(self.m.PYTHON))}\n"
                f"args = {json.dumps(self.m.mcp_args(self.root))}\n").encode()

    def cli(self, staging, action, name, *args):
        self.assertEqual(staging.parent, self.home)
        self.assertEqual(name, self.m.NAME)
        file = staging/"config.toml"
        if action == "add":
            self.assertEqual(args, ("--", str(self.m.PYTHON), *self.m.mcp_args(self.root)))
            with file.open("ab") as stream:
                stream.write(self.section())
        else:
            self.assertEqual(action, "remove")
            file.write_bytes(file.read_bytes().removesuffix(self.section()))

    def run_action(self, action):
        output = io.StringIO()
        with patch.object(sys, "argv", ["manage.py", action, "--root", str(self.root)]), redirect_stdout(output):
            self.m.main()
        return output.getvalue()

    def legacy(self, version="0.2"):
        # Test release matching without embedding old scripts or needing a Git checkout.
        if version == "0.1":
            self.m.V01 = populate(self.skills/SAVE, self.m.V01, version)
        else:
            self.m.V02 = {name: populate(self.skills/name, files, version)
                          for name, files in self.m.V02.items()}
        self.config.write_bytes(OTHER + self.section())
        return snapshot(self.skills)

    def test_bundle_paths_match_exact_skill_manifests(self):
        paths = list(self.m.component_files())
        self.assertEqual(paths[:3], [Path("manage.py"), Path("skill_status.py"), Path("requirements.txt")])
        self.assertCountEqual(paths[3:], [Path("skills")/name/item
                                          for name, files in self.m.V166.items() for item in files])
        self.assertTrue(all((PROJECT/path).is_file() for path in paths))

    def test_historical_manifests(self):
        # Freeze the sorted LF-normalized manifest lines, including the original
        # 1.6.6 distribution and the first releases d08bda0 and d726baf.
        releases = (
            (self.m.V166, "ac04244f5e5354743d7b28ac29db60e428ff0ae22473db3bf0f31d3ae4d88cbd"),
            (self.m.V150, "2c183351cf36664e3ef1af5595665863f26ba758095169c8aa0c51bb63e269d3"),
            (self.m.V142, "a8ccd9b3fe6dbd3b19e19a9f6e007f74bf4cbc2f0ba8709827be83c028fc431e"),
            (self.m.V141, "97cc63bd7ff07373a36e87c9509152420c22e9d05b78a92ef3ed7d785bafb110"),
            ({SAVE: self.m.V01}, "693cbfdbba4cf2a811cc8f7528798bd5d8a47a16f88f612b41e0a23e4f6e623f"),
            (self.m.V02, "8d68862b2b69df5b01da797bfc74f06ea790e9e630cfa723539e68cfb1b67ff6"),
        )
        for release, expected in releases:
            lines = [f"{digest}  skills/{name}/{item}\n"
                     for name, files in release.items() for item, digest in files.items()]
            self.assertEqual(hashlib.sha256("".join(sorted(lines)).encode()).hexdigest(), expected)

    def test_fresh_install_status_repeat_and_remove(self):
        self.assertIn("Skill 一致 False", self.run_action("status"))
        self.run_action("install")
        self.assertTrue((self.skills/SAVE/"scripts/revisions.py").is_file())
        self.assertEqual(snapshot(self.repo/"skills"), snapshot(self.skills))
        self.assertIn("Skill 一致 True", self.run_action("status"))
        self.assertIn("MCP 配置一致 True", self.run_action("status"))
        self.run_action("install")
        self.command.assert_called_once()
        self.assertFalse(list(self.home.glob("discussion-*")))
        self.run_action("remove")
        self.assertEqual(self.config.read_bytes(), OTHER)
        self.assertEqual(list(self.skills.iterdir()), [])
        self.assertFalse(self.root.exists())

    def test_install_without_config(self):
        self.config.unlink()
        self.run_action("install")
        self.assertTrue(self.m.registered(self.root))

    def test_upgrade_v01_directly(self):
        original = self.legacy("0.1")
        self.run_action("install")
        backup, = self.home.glob("discussion-backup-v01-*")
        self.assertEqual({f"{SAVE}/{k}": v for k, v in snapshot(backup).items()}, original)
        self.assertTrue(self.m.identical())
        self.command.assert_not_called()

    def test_upgrade_v11_preserves_both_skills_and_existing_server(self):
        self.m.V11 = {name: populate(self.skills/name, files, "1.1")
                      for name, files in self.m.V11.items()}
        before = snapshot(self.skills)
        cfg = OTHER + self.section()
        self.config.write_bytes(cfg)
        self.run_action("install")
        backup, = self.home.glob("discussion-backup-v11-*")
        self.assertEqual(before, snapshot(backup))
        self.assertEqual(cfg, self.config.read_bytes())
        self.assertTrue(self.m.identical())
        self.command.assert_not_called()

    def test_upgrade_v12_preserves_originals_and_configuration(self):
        self.m.V12 = {name: populate(self.skills/name, files, "1.2")
                      for name, files in self.m.V12.items()}
        before = snapshot(self.skills)
        self.config.write_bytes(OTHER + self.section())
        self.run_action("install")
        backup, = self.home.glob("discussion-backup-v12-*")
        self.assertEqual(before, snapshot(backup))
        self.assertEqual(self.config.read_bytes(), OTHER + self.section())
        self.assertTrue(self.m.identical())
        self.assertTrue((self.skills/SAVE/"scripts/associations.py").is_file())
        self.command.assert_not_called()

    def test_upgrade_v13_preserves_pair_and_existing_server(self):
        self.m.V13 = {name: populate(self.skills/name, files, "1.3")
                      for name, files in self.m.V13.items()}
        before = snapshot(self.skills)
        self.config.write_bytes(OTHER + self.section())
        self.run_action("install")
        backup, = self.home.glob("discussion-backup-v13-*")
        self.assertEqual(before, snapshot(backup))
        self.assertEqual(self.config.read_bytes(), OTHER + self.section())
        self.assertTrue(self.m.identical())
        for script in ("topics.py", "sections.py"):
            self.assertTrue((self.skills/SAVE/"scripts"/script).is_file())
        self.command.assert_not_called()

    def test_upgrade_v14_only_replaces_known_pair(self):
        self.m.V14 = {name: populate(self.skills/name, files, "1.4")
                      for name, files in self.m.V14.items()}
        before = snapshot(self.skills)
        self.config.write_bytes(OTHER + self.section())
        self.assertIn("重新启动 Codex", self.run_action("install"))
        backup, = self.home.glob("discussion-backup-v14-*")
        self.assertEqual(before, snapshot(backup))
        self.assertEqual(self.config.read_bytes(), OTHER + self.section())
        self.assertTrue(self.m.identical())
        self.assertFalse(self.root.exists())
        self.command.assert_not_called()

    def test_upgrade_v141_keeps_data_and_registration(self):
        self.m.V141 = {name: populate(self.skills/name, files, "1.4.1")
                       for name, files in self.m.V141.items()}
        before = snapshot(self.skills)
        self.config.write_bytes(OTHER + self.section())
        self.run_action("install")
        backup, = self.home.glob("discussion-backup-v141-*")
        self.assertEqual(before, snapshot(backup))
        self.assertEqual(self.config.read_bytes(), OTHER + self.section())
        self.assertTrue(self.m.identical())
        self.assertFalse(self.root.exists())
        self.command.assert_not_called()

    def test_recent_upgrades_require_exact_pairs_and_preserve_originals(self):
        for version in ("V142", "V150", "V166"):
            with self.subTest(version=version):
                release = {name: populate(self.skills/name, files, version)
                           for name, files in getattr(self.m, version).items()}
                setattr(self.m, version, release)
                self.config.write_bytes(OTHER + self.section())
                original = snapshot(self.skills)
                file = self.skills/SAVE/"scripts/library.py"
                file.write_bytes(b"personal change")
                before = snapshot(self.home)
                with self.assertRaises(SystemExit):
                    self.run_action("install")
                self.assertEqual(before, snapshot(self.home))
                file.write_bytes(original[f"{SAVE}/scripts/library.py"])
                self.run_action("install")
                backup, = self.home.glob(f"discussion-backup-{version.lower()}-*")
                self.assertEqual(snapshot(backup), original)
                self.assertTrue(self.m.identical())
                self.assertEqual(self.config.read_bytes(), OTHER + self.section())
                self.assertFalse(self.root.exists())
                self.run_action("remove")
                self.assertEqual(snapshot(backup), original)

    def test_managed_subdirectories_share_the_registered_interpreter(self):
        managed = self.repo/"Codex-1.5.0"
        for directory in ("component-166", "component-167", "other"):
            path = managed/directory/"manage.py"
            path.parent.mkdir(parents=True)
            path.write_bytes((PROJECT/"manage.py").read_bytes())
            spec = importlib.util.spec_from_file_location("manage", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            expected = path.parent if directory == "other" else managed
            self.assertEqual(module.PYTHON, expected/".venv/Scripts/python.exe")

    def test_status_probe_skips_unverified_scripts_or_registration(self):
        for installed in (False, True):
            with self.subTest(installed=installed):
                if installed:
                    self.run_action("install")
                    self.config.write_bytes(OTHER)
                with patch.object(self.m, "probe_service") as probe, patch.object(
                        sys, "argv", ["manage.py", "status", "--probe", "--root", str(self.root)]):
                    with redirect_stdout(io.StringIO()), self.assertRaisesRegex(SystemExit, "未启动服务"):
                        self.m.main()
                    probe.assert_not_called()

    def test_prompt_upgrade_preserves_writer_and_server(self):
        self.run_action("install")
        writer = snapshot(self.skills/SAVE)
        config = self.config.read_bytes()
        self.m.V03_FIND = populate(self.skills/FIND, self.m.V03_FIND, "earlier prompts")
        previous = snapshot(self.skills/FIND)
        self.run_action("install")
        backup, = self.home.glob("discussion-backup-v03-*")
        self.assertEqual(previous,snapshot(backup/FIND))
        self.assertFalse((backup/SAVE).exists())
        self.assertEqual(writer,snapshot(self.skills/SAVE))
        self.assertEqual(self.config.read_bytes(),config)
        self.assertTrue(self.m.identical())
        self.command.assert_called_once()

    def test_upgrade_v02_keeps_both_originals_across_removal(self):
        original = self.legacy()
        config = self.config.read_bytes()
        guard = self.home/"save-discussion.guard"
        guard.write_bytes(b"synthetic")
        self.run_action("install")
        self.command.assert_not_called()
        self.assertEqual(config, self.config.read_bytes())
        self.assertTrue(self.m.identical())
        backup, = self.home.glob("discussion-backup-v02-*")
        self.run_action("remove")
        self.assertEqual(snapshot(backup), original)
        self.assertEqual(guard.read_bytes(), b"synthetic")
        self.assertEqual(self.config.read_bytes(), OTHER)

    def test_modified_or_incomplete_legacy_pair_stops_before_writing(self):
        self.legacy()
        for file in (self.skills/SAVE/"scripts/server.py", self.skills/FIND/"SKILL.md", self.skills/FIND/"extra"):
            with self.subTest(file=file):
                original = file.read_bytes() if file.exists() else None
                file.write_bytes(b"personal")
                before = snapshot(self.home)
                with self.assertRaises(SystemExit):
                    self.run_action("install")
                self.assertEqual(before, snapshot(self.home))
                file.unlink()
                if original:
                    with self.assertRaises(SystemExit):
                        self.run_action("install")
                    file.write_bytes(original)
        self.command.assert_not_called()

    def test_modified_current_files_and_custom_settings_survive(self):
        self.run_action("install")
        file = self.skills/SAVE/"scripts/revisions.py"
        original = file.read_bytes()
        file.write_bytes(b"changed")
        before = snapshot(self.home)
        for action in ("install", "remove"):
            with self.assertRaises(SystemExit):
                self.run_action(action)
            self.assertEqual(snapshot(self.home), before)
        file.write_bytes(original)
        self.config.write_bytes(OTHER + self.section() + b"startup_timeout_sec = 10\n")
        before = snapshot(self.home)
        with self.assertRaises(SystemExit):
            self.run_action("remove")
        self.assertEqual(snapshot(self.home), before)

    def test_hardlinks_are_not_owned(self):
        self.legacy()
        os.link(self.skills/FIND/"SKILL.md", self.home/"other")
        with self.assertRaises(SystemExit):
            self.run_action("install")
        self.assertTrue((self.skills/FIND/"SKILL.md").samefile(self.home/"other"))

    def test_another_skill_location_is_never_overwritten(self):
        self.legacy()
        other = Path.home()/".agents/skills"/FIND
        other.mkdir(parents=True)
        before = snapshot(self.home)
        with self.assertRaises(SystemExit):
            self.run_action("install")
        self.assertTrue(other.is_dir())
        self.assertEqual(snapshot(self.home), before)

    def test_mcp_name_conflict(self):
        self.legacy()
        self.config.write_bytes(OTHER + self.section().replace(b"python.exe", b"different.exe"))
        before = snapshot(self.home)
        with self.assertRaises(SystemExit):
            self.run_action("install")
        self.command.assert_not_called()
        self.assertEqual(before, snapshot(self.home))

    def test_cli_failure_or_collateral_config_edit(self):
        self.legacy()
        self.config.write_bytes(OTHER)
        before = snapshot(self.home)

        def bad_cli(staging, *args):
            self.cli(staging, *args)
            (staging/"config.toml").write_bytes(self.section())

        for failure in (bad_cli, TimeoutError("CLI")):
            self.command.side_effect = failure
            with self.assertRaises((SystemExit, TimeoutError)):
                self.run_action("install")
            self.assertEqual(before, snapshot(self.home))

    def test_second_skill_failure_restores_both_old_directories(self):
        self.legacy()
        before = snapshot(self.home)
        rename = Path.rename

        def fail_second(source, dest):
            if source.parent.name.startswith("discussion-setup-") and dest == self.skills/FIND:
                raise PermissionError("busy")
            return rename(source, dest)

        with patch.object(Path, "rename", fail_second), self.assertRaises(PermissionError):
            self.run_action("install")
        self.assertEqual(before, snapshot(self.home))
        self.assertFalse(list(self.home.glob("discussion-*")))

    def test_config_publish_error_rolls_back_install_and_remove(self):
        self.legacy()
        self.config.write_bytes(OTHER)
        for action in ("install", "remove"):
            if action == "remove":
                self.run_action("install")
            before = snapshot(self.home)
            with patch.object(Path, "replace", side_effect=PermissionError), self.assertRaises(PermissionError):
                self.run_action(action)
            self.assertEqual(before, snapshot(self.home))

    def test_edit_during_rollback_keeps_new_edit_and_old_backup(self):
        original = self.legacy()
        changed = self.skills/SAVE/"SKILL.md"

        def edit_before_readback():
            changed.write_bytes(b"personal change")
            return False

        with patch.object(self.m, "identical", side_effect=edit_before_readback), self.assertRaises(SystemExit):
            self.run_action("install")
        self.assertEqual(changed.read_bytes(), b"personal change")
        backup, = self.home.glob("discussion-backup-v02-*")
        self.assertEqual((backup/SAVE/"SKILL.md").read_bytes(), original[f"{SAVE}/SKILL.md"])
        self.assertEqual((self.skills/FIND/"SKILL.md").read_bytes(), original[f"{FIND}/SKILL.md"])

    def test_concurrent_config_edit_is_preserved(self):
        original = self.legacy()
        self.config.write_bytes(OTHER)

        def concurrent(staging, *args):
            self.cli(staging, *args)
            self.config.write_bytes(OTHER + b"# new edit\n")

        self.command.side_effect = concurrent
        with self.assertRaises(SystemExit):
            self.run_action("install")
        self.assertEqual(original, snapshot(self.skills))
        self.assertEqual(self.config.read_bytes(), OTHER + b"# new edit\n")


if __name__ == "__main__":
    unittest.main()
