"""Compatibility probes must never read a real user's conversation or create any records."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE/"tests"), str(BASE)]
import test_v01 as fixture
import manage
from check_context import VERSION, checked_action, Refused
from server import handler, TOOLS
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class VersionTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        self.root, self.home = self.temp/"library", self.temp/"home"

    def test_version_declarations_and_tools(self):
        self.assertEqual(VERSION, "1.5.0")
        self.assertEqual(manage.VERSION, VERSION)
        self.assertEqual(set(TOOLS), manage.REQUIRED_TOOLS)
        for name in ("find-discussion","save-discussion"):
            instructions = (fixture.SCRIPTS.parents[1]/name/"SKILL.md").read_text("utf8")
            self.assertIn(f'skill_version="{VERSION}"', instructions)
            self.assertIn("discussion_archive.check_version", instructions)
            self.assertIn("重新启动 Codex", instructions)
            self.assertIn('--mcp-version "<服务返回版本>"', instructions)

    def test_check_never_grants_or_creates_access(self):
        for version in (VERSION, "1.4.0", "1.3.0", "1.5.0", "", None):
            request = {"skill_version":version}
            result = handler("check_version", request, self.root, self.home)
            body = result.structuredContent
            self.assertIs(body["compatible"], version == VERSION)
            self.assertNotIn("activation", body)
            if version != VERSION:
                self.assertIn("重新启动 Codex",str(body))
        self.assertTrue(handler("check_version", {"skill_version":VERSION, "activation":"a"},
                                self.root, self.home).isError)
        self.assertFalse(list(self.temp.iterdir()))

    def test_cli_rejects_stale_instructions_before_transcript_check(self):
        for args in ([], ["--find"], ["--mcp-version","1.4.0"],
                     ["--find","--mcp-version","1.3.0"]):
            proc = subprocess.run([*fixture.PY,str(fixture.SCRIPTS/"check_context.py"),*args],
                                  env={**os.environ,"CODEX_HOME":str(self.home),"CODEX_THREAD_ID":""},
                                  capture_output=True,timeout=15)
            self.assertEqual(proc.returncode,2)
            self.assertIn("重新启动 Codex", json.loads(proc.stdout)["refused"])
        self.assertFalse(list(self.temp.iterdir()))
        self.assertEqual(checked_action(["--find","--mcp-version",VERSION]),"find")
        self.assertEqual(checked_action(["--mcp-version",VERSION]),"save")
        with self.assertRaises(Refused):
            checked_action(["unknown","--mcp-version",VERSION])

    def test_stale_host_toolsets_and_mismatched_handshake(self):
        all_names = set(TOOLS)
        result = handler("check_version",{"skill_version":VERSION},self.root,self.home).structuredContent
        manage.check_protocol(VERSION, all_names, result)
        v141 = all_names - {"locate_skill"}
        v14 = v141 - {"check_version"}
        v13 = v14 - {"read_sections","save_patch","read_topic"}
        self.assertEqual((len(v13),len(v14)),(6,9))
        for names in [v13, v14, v141, all_names-{"read_topic"}, all_names-{"save_patch"}]:
            with self.assertRaisesRegex(SystemExit, "缺少工具"):
                manage.check_protocol(VERSION,names,result)
        for bad in (None, dict(result,compatible=False), dict(result,tools=sorted(v14))):
            with self.assertRaisesRegex(SystemExit, "不一致"):
                manage.check_protocol(VERSION,all_names,bad)
        with self.assertRaisesRegex(SystemExit, "不一致"):
            manage.check_protocol("1.4.0",all_names,result)

    def test_fresh_isolated_diagnostic(self):
        with patch.object(manage, "PYTHON", Path(sys.executable)), \
                patch.object(manage,"TARGET", fixture.SCRIPTS.parent):
            self.assertEqual(asyncio.run(manage.probe_service()),11)

    def test_stdio_actual_version_then_manual_activation(self):
        f = fixture.Session()
        f.setUp()
        self.addCleanup(f.doCleanups)
        async def run():
            params = StdioServerParameters(command=sys.executable,args=[*fixture.PY[1:],
                str(fixture.SCRIPTS/"server.py"),"--home",str(f.home),"--root",str(f.root)])
            async with stdio_client(params) as (r,w):
                async with ClientSession(r,w) as client:
                    info = await client.initialize()
                    tools = (await client.list_tools()).tools
                    self.assertTrue(next(t for t in tools if t.name=="check_version").annotations.readOnlyHint)
                    for version in ("1.4.0",VERSION):
                        result = await client.call_tool("check_version",{"skill_version":version})
                        self.assertFalse(result.isError)
                        self.assertIs(result.structuredContent["compatible"], version==VERSION)
                    status = result.structuredContent
                    manage.check_protocol(info.serverInfo.version,[t.name for t in tools],status)
                    self.assertFalse(f.root.exists())
                    empty = await client.call_tool("save_note",{})
                    self.assertTrue(empty.isError)
                    self.assertFalse(f.root.exists())
                    proc = subprocess.run([*fixture.PY,str(fixture.SCRIPTS/"check_context.py"),
                                           "--mcp-version",status["server_version"]],
                                          env={**os.environ,"CODEX_HOME":str(f.home),
                                               "CODEX_THREAD_ID":f.thread},capture_output=True,timeout=15,check=True)
                    args = fixture.data(json.loads(proc.stdout)["activation"])
                    saved = await client.call_tool("save_note",args)
                    self.assertFalse(saved.isError)
                    self.assertTrue(saved.structuredContent["verified"])
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
