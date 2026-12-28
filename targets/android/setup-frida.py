#!/usr/bin/env python3
"""Check Frida readiness or configure a user-provided server archive.

This helper never installs packages and never downloads anything. The user must
install Python frida and obtain frida-server first. After that the Agent may use
--configure to decompress/copy the user-provided ELF into the plugin cache.

  python -B targets/android/setup-frida.py --check --adb <adb> --serial <serial>
  python -B targets/android/setup-frida.py --configure --from <user-downloaded.xz> --adb <adb> --serial <serial>
"""
import argparse
import json
import lzma
import os
import shutil
import subprocess
import sys
from pathlib import Path

ABI_MAP = {"x86_64": "x86_64", "arm64-v8a": "arm64", "armeabi-v7a": "arm",
           "x86": "x86", "arm64": "arm64", "arm": "arm"}


def home_dir():
    # Match Node os.homedir() on Windows, where Python may prefer HOME instead.
    if os.name == "nt" and os.environ.get("USERPROFILE"):
        return Path(os.environ["USERPROFILE"])
    return Path.home()


def say(message):
    print(message, file=sys.stderr, flush=True)


def run(args, timeout=120):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        return subprocess.CompletedProcess(args, 1, "", str(error))


def host_frida(python):
    result = run([python, "-B", "-c", "import frida; print(frida.__version__)"], 30)
    version = result.stdout.strip() if result.returncode == 0 else None
    return version, (result.stderr or result.stdout).strip()


def server_candidates(args):
    home = home_dir()
    script_dir = Path(__file__).resolve().parent
    repo = script_dir.parent.parent
    values = [
        args.server, os.environ.get("DSH_ANDROID_FRIDA_SERVER"), os.environ.get("DSH_FRIDA_SERVER"),
        str(home / ".dsh" / "ui-testing" / "android" / "frida-server"),
        str(script_dir / "frida-server"),
        str(repo / "frida" / "frida-server"),
    ]
    found = []
    for value in values:
        if value and Path(value).is_file() and value not in found:
            found.append(str(Path(value).resolve()))
    return values, found


def find_adb(explicit):
    if explicit:
        return explicit
    if os.environ.get("DSH_UI_TESTING_ADB"):
        return os.environ["DSH_UI_TESTING_ADB"]
    return shutil.which("adb") or shutil.which("adb.exe")


def device_info(adb, serial):
    if not adb:
        return None, None, None
    if not serial:
        result = run([adb, "devices"], 15)
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                serial = parts[0]
                break
    if not serial:
        return serial, None, None
    abi_results = run([adb, "-s", serial, "shell", "getprop", "ro.product.cpu.abi"], 15)
    abi = ABI_MAP.get(abi_results.stdout.strip()) if abi_results.returncode == 0 else None
    uid_results = run([adb, "-s", serial, "shell", "id", "-u"], 15)
    uid = uid_results.stdout.strip() if uid_results.returncode == 0 else None
    return serial, abi, uid


def configure_server(source, destination):
    source = Path(source)
    destination = Path(destination)
    if not source.is_file():
        raise FileNotFoundError(f"user-provided server file not found: {source}")
    compressed = source.suffix.lower() == ".xz"
    data = lzma.decompress(source.read_bytes()) if compressed else source.read_bytes()
    if not data.startswith(b"\x7fELF"):
        raise ValueError("server must be an Android ELF binary (or .xz containing it)")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_suffix(destination.suffix + ".tmp")
    temp.write_bytes(data)
    os.replace(temp, destination)
    return {"source": str(source.resolve()), "destination": str(destination.resolve()),
            "bytes": len(data), "decompressedXz": compressed}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="only inspect (default)")
    parser.add_argument("--configure", action="store_true", help="copy/decompress a user-provided server ELF into cache")
    parser.add_argument("--from", dest="source", help="user-downloaded frida-server binary or .xz")
    parser.add_argument("--adb", help="adb executable; default DSH_UI_TESTING_ADB or PATH")
    parser.add_argument("--serial", help="device serial; default first online adb device")
    parser.add_argument("--abi", help="device ABI override: x86_64|arm64-v8a|armeabi-v7a|x86")
    parser.add_argument("--version", default=os.environ.get("DSH_ANDROID_FRIDA_VERSION", "17.27.4"))
    parser.add_argument("--server", help="destination server binary path")
    args = parser.parse_args()
    python = os.environ.get("DSH_ANDROID_PYTHON") or os.environ.get("DSH_PYTHON") or sys.executable
    adb = find_adb(args.adb)
    serial, abi, uid = device_info(adb, args.serial)
    abi = args.abi or abi
    host_version, host_error = host_frida(python)
    candidates, found = server_candidates(args)
    server = found[0] if found else None
    configured = None
    config_error = None
    if args.configure:
        if not args.source:
            config_error = "--configure 需要 --from <用户下载的 server 二进制或 .xz>"
        elif not host_version:
            config_error = "用户尚未安装 Host Python frida 包；Agent 不得代装，请用户安装后重试"
        elif not abi:
            config_error = "无法确定设备 ABI；请连接设备或传 --abi"
        else:
            destination = args.server or os.environ.get("DSH_ANDROID_FRIDA_SERVER") \
                or str(home_dir() / ".dsh" / "ui-testing" / "android" / "frida-server")
            try:
                configured = configure_server(args.source, destination)
                server = configured["destination"]
            except Exception as error:
                config_error = str(error)
    agent = Path(__file__).resolve().parent / "native-agent.bundle.js"
    missing = []
    if not host_version:
        missing.append("host-python-frida")
    if not server:
        missing.append("frida-server-binary")
    if not adb:
        missing.append("adb")
    ready = not missing
    user_actions = []
    if "host-python-frida" in missing:
        user_actions.append("由用户安装 Python frida（例如 python -m pip install --user frida==17.27.4）；Agent 不应代装")
    if "frida-server-binary" in missing:
        user_actions.append("由用户下载匹配 ABI/版本的 frida-server，或提供已下载文件后由 Agent 用 --configure --from 配置")
    result = {
        "ok": ready, "mode": "configure" if args.configure else "check", "supported": ready,
        "python": python, "hostFrida": host_version, "hostError": host_error if not host_version else None,
        "adb": adb, "serial": serial, "abi": abi, "deviceUid": uid,
        "server": server, "serverCandidates": candidates, "configured": configured, "configError": config_error,
        "agentBundle": str(agent), "agentBundlePresent": agent.is_file(),
        "version": args.version, "missing": missing, "userActions": user_actions,
        "unsupportedReason": None if ready else "Frida 未就绪：" + "、".join(missing) + "。native 7 项能力当前不支持；其余 Android 工具不受影响。",
        "next": "可用 native 工具；插件会自动 root、推送 server、启动并附着。" if ready
        else "向用户说明 native 能力因缺少 Frida 不支持并等待用户安装/提供；用户不安装时不得声称 native 已可用。",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if ready and not config_error else 1


if __name__ == "__main__":
    sys.exit(main())
