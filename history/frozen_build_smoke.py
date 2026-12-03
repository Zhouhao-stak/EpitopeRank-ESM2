"""中文维护说明：用单文件程序的多进程入口验证内嵌后端，不打开桌面窗口。"""
from __future__ import annotations

import json
import multiprocessing
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request

# 子进程只允许从 EXE 的解压目录加载依赖，防止误用源码和构建环境。
if getattr(sys, "frozen", False):
    sys.path[:] = [sys._MEIPASS, str(Path(sys._MEIPASS) / "base_library.zip")]

import uvicorn

if getattr(sys, "frozen", False):
    assert Path(uvicorn.__file__).is_relative_to(Path(sys._MEIPASS))


def main() -> None:
    """启动冻结后端并检查健康、界面及肽能力接口，最后关闭测试进程。"""
    root = Path(__file__).resolve().parents[1]
    exe = root / "dist/EpitopeRank-Desktop-ESM2.exe"
    temporary = root / "packaging/frozen-smoke-runtime"
    os.environ.update({
        "EPITOPERANK_RUNTIME_ROOT": str(temporary),
        "EPITOPERANK_RESULTS_ROOT": str(temporary / "results"),
        "MPLCONFIGDIR": str(temporary / "mpl-cache"),
        "EPITOPERANK_OFFLINE_MODE": "1",
        "EPITOPERANK_ENABLE_PUBMED": "false",
        "EPITOPERANK_API_KEY": "build-smoke",
        "PYINSTALLER_SUPPRESS_SPLASH_SCREEN": "1",
        "MODEL_API_KEY": "",
    })
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    multiprocessing.set_executable(str(exe))
    child = multiprocessing.Process(target=uvicorn.run, args=("epitoperank.api.app:app",),
                                    kwargs={"host": "127.0.0.1", "port": port,
                                            "log_config": None, "log_level": "error"})
    # Windows 冻结入口需要 --multiprocessing-fork，而非解释器的 -c 参数。
    sys.frozen = True
    try:
        child.start()
    finally:
        del sys.frozen
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 90
        while True:
            if not child.is_alive():
                raise RuntimeError(f"冻结后端提前退出：{child.exitcode}")
            try:
                with opener.open(base + "/api/health", timeout=1) as response:
                    health = json.load(response)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("冻结后端启动超时")
                time.sleep(.25)
        checks = {"health": health}
        for path in ("/", "/assets/opencc-cn2t.js", "/assets/logo.png", "/api/peptide/capabilities"):
            request = urllib.request.Request(base + path, headers={"X-API-Key": "build-smoke"})
            with opener.open(request, timeout=30) as response:
                data = response.read()
                assert response.status == 200 and data, path
                checks[path] = {"status": response.status, "bytes": len(data)}
        (root / "history/frozen-build-smoke.json").write_text(
            json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(checks, ensure_ascii=False))
    finally:
        if child.is_alive():
            # onefile 的解压引导进程另有实际服务子进程，需一并关闭。
            subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            if child.is_alive():
                child.terminate()
        child.join(timeout=10)
        if child.is_alive():
            child.kill()
            child.join(timeout=5)


if __name__ == "__main__":
    main()
