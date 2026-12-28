"""Host-side Frida bridge for the Android native process tools.

The Node adapter spawns one bridge per bound target tab/process and exchanges
one JSON object per line. Frida is optional at install time: if it is missing
the bridge reports a structured error and the Android tools remain usable.
"""
import json
import sys
import threading
import time
from pathlib import Path

import frida


def configure_stdio():
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


def emit(value):
    sys.stdout.write(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


class Bridge:
    def __init__(self, command):
        self.device = frida.get_device(command["deviceId"], timeout=int(command.get("timeout", 15)))
        self.session = self.device.attach(int(command["pid"]))
        source = Path(command["agent"]).read_text(encoding="utf-8")
        self.agent = self.session.create_script(source, name="dsh-native-agent")
        self.agent.on("message", self._agent_message)
        self.agent_errors = []
        self.agent.load()
        self.exports = self.agent.exports_sync
        self.injected = {}
        self.next_script = 1
        self.lock = threading.Lock()

    def _agent_message(self, message, _data):
        if message.get("type") == "error":
            self.agent_errors.append(str(message.get("stack") or message.get("description") or "agent error"))
            del self.agent_errors[:-8]

    def info(self):
        return {"pid": self.session.pid, "frida": frida.__version__}

    def _injected_summary(self, record, limit=8):
        with self.lock:
            messages = record["messages"][-limit:]
            count = len(record["messages"])
        return {"scriptId": record["id"], "name": record["name"], "loaded": record["loaded"],
                "messageCount": count, "messages": messages, "errors": record["errors"][-4:]}

    def _inject_load(self, args):
        source = args.get("script")
        name = args.get("name") or "injected"
        if not isinstance(source, str) or not source or len(source) > 65536:
            raise ValueError("script 需要 1–65536 个字符")
        if not isinstance(name, str) or len(name) > 80:
            raise ValueError("name 过长")
        record = {"id": None, "name": name, "loaded": False, "messages": [], "errors": []}
        script = self.session.create_script(source, name=name)
        record["script"] = script

        def on_message(message, _data):
            with self.lock:
                record["messages"].append(message)
                del record["messages"][:-64]
                if message.get("type") == "error":
                    record["errors"].append(str(message.get("stack") or message.get("description") or "script error"))
                    del record["errors"][:-8]

        script.on("message", on_message)
        script.load()
        record["loaded"] = True
        self.next_script += 1
        record["id"] = f"inject-{self.next_script}"
        self.injected[record["id"]] = record
        return self._injected_summary(record)

    def invoke(self, method, args):
        if method == "inject.load":
            return self._inject_load(args)
        if method == "inject.list":
            limit = max(1, min(32, int(args.get("limit", 8))))
            return {"scripts": [self._injected_summary(record, limit) for record in self.injected.values()]}
        if method == "inject.unload":
            script_id = args.get("scriptId")
            record = self.injected.pop(script_id, None)
            if not record:
                raise ValueError("未找到注入脚本：" + str(script_id))
            try:
                record["script"].unload()
            except Exception:
                pass
            record["loaded"] = False
            return self._injected_summary(record)
        if method == "system.info":
            return self.info()
        return self.exports.invoke(method, args)

    def close(self):
        for record in list(self.injected.values()):
            try:
                record["script"].unload()
            except Exception:
                pass
        self.injected.clear()
        try:
            self.agent.unload()
        except Exception:
            pass
        try:
            self.session.detach()
        except Exception:
            pass


def main():
    configure_stdio()
    bridge = None
    for line in sys.stdin:
        request_id = None
        operation = None
        try:
            command = json.loads(line)
            request_id = command.get("id")
            operation = command.get("op")
            if operation == "init":
                if bridge is not None:
                    raise RuntimeError("bridge 已初始化")
                bridge = Bridge(command)
                emit({"id": request_id, "ok": True, "data": bridge.info()})
            elif operation == "invoke":
                if bridge is None:
                    raise RuntimeError("bridge 尚未初始化")
                data = bridge.invoke(command.get("method"), command.get("args") or {})
                emit({"id": request_id, "ok": True, "data": data})
            elif operation == "shutdown":
                if bridge is not None:
                    bridge.close()
                    bridge = None
                emit({"id": request_id, "ok": True, "data": {"closed": True}})
                return
            else:
                raise ValueError("未知的 bridge 操作")
        except Exception as error:
            emit({"id": request_id, "ok": False, "error": {
                "code": "ANDROID_NATIVE_ERROR" if operation == "invoke" else "ANDROID_NATIVE_BRIDGE",
                "message": str(error)[:1200],
            }})
    if bridge is not None:
        try:
            bridge.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
