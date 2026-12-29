"""Windows Codex integration with an isolated home, synthetic turns and a local response fixture.

No model service or personal transcripts. The native picker is represented by the
skills/list result and the exact structured skill input used by turn/start.
"""
from contextlib import ExitStack
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
from queue import Queue
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread, Timer

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import manage
from skill_status import _cli

SAVE, FIND = "save-discussion", "find-discussion"
TITLE = "纸面复习验证"
TEXT = "每天读书二十分钟，随后复述三个要点。"
QUESTION = "每天读书多长时间合适？"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def desktop(root, copy=False):
    sys.path[:0] = [str(BASE/"skills/save-discussion/scripts")]
    from PySide6.QtWidgets import QApplication
    from desk.window import Window, Preferences
    app = QApplication([])
    w = Window(root, Preferences())
    try:
        if copy:
            from unittest.mock import patch
            with patch.object(w,"copy") as clipboard:
                w.copy_save_command()
                clipboard.assert_called_once()
                print(json.dumps(clipboard.call_args.args[0]))
            return
        w.filter()
        app.processEvents()
        require(w.notes.count() == 1 and w.pane.doc.title == TITLE, "桌面未找到记录")
        require(TEXT in w.pane.view.toPlainText(), "桌面未显示已保存的结论")
        print("PASS Windows Qt opened the verified Markdown and rendered its conclusion")
    finally:
        w.close()


def local_responses(stack, seen, release):
    # This endpoint never stores a request. Only retain two presence flags.
    class Local(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"models":[],"data":[]}')

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            body = json.dumps(request["input"], ensure_ascii=False)
            seen.put(("保存需要" in body and "先核对本轮工具版本" in body, "本轮只读授权" in body))
            release.wait(35)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            events = [
                dict(type="response.created", response=dict(id="resp_local")),
                dict(type="response.output_item.done", item=dict(id="msg_local", type="message",
                     role="assistant", content=[dict(type="output_text", text=TEXT)])),
                dict(type="response.completed", response=dict(id="resp_local", status="completed", output=[]))]
            for event in events:
                self.wfile.write(("event: "+event["type"]+"\ndata: "+json.dumps(event)+"\n\n").encode())

    server = stack.enter_context(HTTPServer(("127.0.0.1", 0), Local))
    Thread(target=server.serve_forever, daemon=True).start()
    stack.callback(server.shutdown)
    stack.callback(release.set)
    return server.server_port


def run(installed, fallback):
    exe = _cli(BASE)
    require(exe, "未找到 Codex")
    if installed:
        require(manage.identical(), "本机技能与工程不一致")
    src = manage.HOME/"skills" if installed else BASE/"skills"
    with TemporaryDirectory(prefix="codex142-", dir=BASE/"build") as tmp, ExitStack() as stack:
        work = Path(tmp)
        home, cwd, library = work/".codex", work/"project", work/"notes"
        cwd.mkdir()
        for name in manage.SKILLS:
            require(manage.matches(src/name, manage.manifest(name)), "测试副本校验失败")
            shutil.copytree(src/name, home/"skills"/name)
        scripts = home/"skills"/SAVE/"scripts"
        env = {k:v for k,v in os.environ.items() if k.upper() in {
            "SYSTEMROOT","PATH","PATHEXT","WINDIR","SYSTEMDRIVE","COMSPEC"}}
        env.update(CODEX_HOME=str(home), USERPROFILE=tmp, HOME=tmp, TEMP=tmp, TMP=tmp,
                   LOCALAPPDATA=tmp, APPDATA=tmp, NO_PROXY="127.0.0.1,localhost", QT_QPA_PLATFORM="windows")
        release, seen = Event(), Queue()
        port = local_responses(stack, seen, release)
        flags = ["-I","-B","-X","utf8"]
        window = [str(BASE/"build/runtime/Scripts/python.exe"), *flags, str(Path(__file__).resolve()),
                  "--desktop", str(library)]
        args = [*flags, str(scripts/"server.py"), "--home", str(home), "--root", str(library)]
        (home/"config.toml").write_text(f"""model = "gpt-5.4"
model_provider = "local_fixture"
[model_providers.local_fixture]
name = "local_fixture"
base_url = "http://127.0.0.1:{port}/v1"
wire_api = "responses"
requires_openai_auth = false
supports_websockets = false
request_max_retries = 0
stream_max_retries = 0
[analytics]
enabled = false
[mcp_servers.discussion_archive]
command = {json.dumps(sys.executable, ensure_ascii=False)}
args = {json.dumps(args, ensure_ascii=False)}
""", encoding="utf8")
        proc = stack.enter_context(subprocess.Popen(
            [exe, "app-server", "--listen", "stdio://"], cwd=cwd, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)))
        timer = Timer(75, proc.kill)
        timer.start()
        stack.callback(timer.cancel)
        stack.callback(proc.kill)
        stack.callback(release.set)
        seq = 0

        def call(method, **params):
            nonlocal seq
            seq += 1
            msg = dict(method=method, params=params)
            if method != "initialized":
                msg.update(id=seq)
            proc.stdin.write((json.dumps(msg)+"\n").encode())
            proc.stdin.flush()
            if method == "initialized":
                return
            for line in proc.stdout:
                row = json.loads(line)
                if row.get("id") == seq:
                    require("error" not in row, method+" 调用失败 "+str(row.get("error",{}).get("message",""))[:150])
                    return row["result"]
            raise RuntimeError("Codex 未返回 "+method)

        init = call("initialize", clientInfo=dict(name="records_synthetic_test", version=manage.VERSION),
                    capabilities=dict(experimentalApi=True))
        call("initialized")
        require(Path(init["codexHome"]).resolve() == home, "临时环境未生效")
        entries = call("skills/list", cwds=[str(cwd)], forceReload=True)["data"][0]["skills"]
        skills = {x["name"]:x for x in entries if x["name"] in manage.SKILLS}
        for name in (SAVE, FIND):
            require(skills[name]["enabled"] and Path(skills[name]["path"]) == home/"skills"/name/"SKILL.md",
                    "技能未启用或路径不符")
        print("PASS skills/list found the two enabled temporary skills")

        def new_thread():
            result = call("thread/start", cwd=str(cwd), ephemeral=False, modelProvider="local_fixture",
                          model="gpt-5.4", sandbox="read-only", approvalPolicy="never")
            require(result["modelProvider"] == "local_fixture", "测试环境错误")
            return result["thread"]["id"]

        def start(thread, text, selected=None):
            release.clear()
            items = [dict(type="text",text=text)]
            if selected:
                items.append(dict(type="skill", name=selected, path=skills[selected]["path"]))
            turn = call("turn/start", threadId=thread, input=items)["turn"]["id"]
            return turn, seen.get(timeout=15)

        def end(turn):
            release.set()
            for line in proc.stdout:
                item = json.loads(line)
                if item.get("method") == "turn/completed" and item["params"]["turn"]["id"] == turn:
                    require(item["params"]["turn"]["status"] == "completed", "回合未完成")
                    return
            raise RuntimeError("回合未返回")

        def mcp(tool, **arguments):
            result = call("mcpServer/tool/call", threadId=thread, server=manage.NAME,
                          tool=tool, arguments=arguments)
            require(not result.get("isError"), tool+" 返回错误 "+str((result.get("structuredContent") or {}).get("error",""))[:140])
            return result["structuredContent"]

        def verify_entry(name):
            entry = mcp("locate_skill", name=name)
            require(entry["status"] == "ready" and Path(entry["skill_path"]) == Path(skills[name]["path"]),
                    "本机显式入口错误")
            v = mcp("check_version", skill_version=manage.VERSION)
            require(v["compatible"] and set(v["tools"]) == manage.REQUIRED_TOOLS, "工具版本错误")
            return v["server_version"]

        def activate(version, find=False):
            # Use only the actual disposable app-server thread. No persistent user's ID is accepted.
            params = ["--find"] if find else []
            r = subprocess.run([sys.executable, *flags, str(scripts/"check_context.py"),
                                *params, "--mcp-version", version], cwd=cwd, capture_output=True,
                               env=dict(env, CODEX_THREAD_ID=thread), timeout=10)
            result = json.loads(r.stdout)
            require(not r.returncode, result.get("refused", "会话核对失败"))
            return result["activation"]

        thread = new_thread()
        turn, loaded = start(thread, "$save-discussion 自检", SAVE)
        require(loaded == (True,False), "自检未加载正确说明")
        verify_entry(SAVE)
        end(turn)
        require(not library.exists() and not (home/"save-discussion.guard").exists(), "自检产生了归档或授权")
        print("PASS in-session discovery and version checks without data access")
        thread = new_thread()
        turn, loaded = start(thread, QUESTION)
        require(loaded == (False,False), "普通聊天误加载")
        end(turn)
        if fallback:
            text = json.loads(subprocess.check_output([*window, "--copy"], cwd=cwd, env=env, timeout=20))
            require(text.startswith("[$save-discussion]("+Path(skills[SAVE]["path"]).as_posix()+")"),
                    "桌面复制路径不符")
            turn, loaded = start(thread, text)
        else:
            turn, loaded = start(thread, "[$save-discussion]("+skills[SAVE]["path"]+")", SAVE)
        require(loaded == (True,False), "保存说明缺失")
        version = verify_entry(SAVE)
        require(not library.exists() and not (home/"save-discussion.guard").exists(), "入口检查越界")
        print("PASS desktop link" if fallback else "PASS explicit selection",
              "injected save instructions, ordinary chat did not")
        key = activate(version)
        mcp("prepare_revision", activation=key, outline=True)
        result = mcp("save_note", activation=key, title=TITLE, kind="讨论", scope="本次讨论",
                     summary=TEXT, tags=["复习"], history=[dict(stage="AI 建议", detail=TEXT)], materials=[], steps=[], pending=[],
                     coverage=dict(visible_questions=1,first_anchor="每天读书",last_anchor="每天读书"))
        require(result["verified"], "未得到写入回执")
        md, = library.rglob("*.md")
        require(md == Path(result["path"]) and sha256(md.read_bytes()).hexdigest() == result["sha256"],
                "原件与回执不符")
        end(turn)
        print("PASS actual Codex thread + MCP produced one Markdown with a matching receipt")
        thread = new_thread()
        turn, loaded = start(thread, "$find-discussion "+TITLE+" 仅结论", FIND)
        require(loaded == (False,True), "查找说明缺失")
        reply = mcp("read_topic", activation=activate(verify_entry(FIND), find=True))
        require(TEXT in reply["markdown"], "新对话未读回结论")
        end(turn)
        print("PASS second Codex thread retrieved the same conclusion")
        subprocess.run(window, cwd=cwd, env=env, check=True, timeout=25)
        require(sha256(md.read_bytes()).hexdigest() == result["sha256"], "阅读改变了原件")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--desktop"]:
        folder = Path(sys.argv[2]).resolve()
        require(folder.parent.parent == BASE/"build" and folder.parent.name.startswith("codex142-")
                and folder.name == "notes" and folder.parent == Path(os.environ["USERPROFILE"]),
                "仅限隔离测试目录")
        desktop(folder, "--copy" in sys.argv)
    elif set(sys.argv[1:]) <= {"--installed", "--fallback"}:
        run("--installed" in sys.argv, "--fallback" in sys.argv)
    else:
        raise SystemExit("verify_codex142.py [--installed] [--fallback]")
