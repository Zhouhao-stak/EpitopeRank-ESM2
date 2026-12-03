"""High-performance native desktop launcher for EpitopeRank (ESM-2 Edition).

Key responsiveness guarantees:
1. **Process isolation**: The FastAPI/Uvicorn backend runs in a dedicated child
   process (bound to a Windows Job Object with ``KILL_ON_JOB_CLOSE``), so SQLite
   queries, rMATS parsing, and matplotlib chart generation NEVER contend for the
   Python GIL with the WinForms / Edge WebView2 UI thread.
2. **Zero HTTP marshalling**: Unhooks ``pywebview``'s ``WebResourceRequested``
   wildcard filter once WebView2 is ready, so network requests flow natively
   between Edge WebView2 (C++) and Uvicorn over loopback TCP without crossing
   Python/.NET on the UI thread.
3. **Windowed / No Console**: Runs cleanly under PyInstaller ``console=False``
   with live Windows 10/11 DWM title-bar theme synchronization.
"""

from __future__ import annotations

import ctypes
import io
import json
import multiprocessing
import os
import socket
import sys
import threading
import time
import urllib.request
from ctypes import wintypes
from pathlib import Path

if sys.stdout is None:
    try:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    except OSError:
        sys.stdout = io.StringIO()
if sys.stderr is None:
    try:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    except OSError:
        sys.stderr = io.StringIO()

WINDOW_TITLE = "EpitopeRank · 剪接新抗原与 ESM-2 分析平台"

# 启动过渡页：窗口先出来，后端（import + uvicorn）就绪后再跳到真实界面。
# 之前是"等后端 200 才建窗"，用户双击后要盯着空白十几秒，体感像是卡死。
_SPLASH_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
 html,body{height:100%;margin:0}
 body{display:flex;align-items:center;justify-content:center;background:#fafbfb;color:#1f2d33;
  font-family:"Segoe UI","Microsoft YaHei UI","Microsoft YaHei",system-ui,sans-serif;
  -webkit-font-smoothing:antialiased}
 .wrap{text-align:center;max-width:460px;padding:0 24px}
 .mark{width:60px;height:60px;border-radius:16px;background:#145c54;margin:0 auto 22px;
  display:grid;place-items:center}
 .mark svg{width:30px;height:30px;fill:none;stroke:#fff;stroke-width:1.8;stroke-linecap:round}
 h1{font-size:19px;font-weight:600;margin:0 0 8px;letter-spacing:-.01em}
 p{font-size:13px;line-height:1.7;color:#4e5f66;margin:0}
 .bar{width:220px;height:3px;border-radius:2px;background:#e4e8ea;margin:24px auto 0;overflow:hidden}
 .bar span{display:block;height:100%;width:42%;background:#145c54;
  animation:sweep 1.15s cubic-bezier(.4,0,.2,1) infinite}
 @keyframes sweep{0%{transform:translateX(-110%)}100%{transform:translateX(260%)}}
 .err{color:#a6473f;font-weight:500}
</style></head><body><div class="wrap" id="wrap">
 <div class="mark"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3v18M17 3v18M7 8h10M7 16h10M7 12h10"/></svg></div>
 <h1 id="splash-title">正在启动分析引擎</h1>
 <p id="splash-note">正在加载本地服务和历史项目，请稍候。</p>
 <div class="bar" id="splash-bar"><span></span></div>
</div></body></html>"""

# 单一浅色主题：窗口底色与 Web UI 的单色系保持一致（--bg / --text / --border）。
# 历史 dark 主题已移除；set_theme 仍保留签名，供旧前端调用时静默回到浅色。
_THEMES = {
    "light": {
        "dark_mode": 0,
        "bg": "#fafbfb",
        "fg": "#1f2d33",
        "border": "#e4e8ea",
    },
}

_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_BORDER_COLOR = 34
_DWMWA_CAPTION_COLOR = 35
_DWMWA_TEXT_COLOR = 36

_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_FRAMECHANGED = 0x0020
_SWP_ASYNCWINDOWPOS = 0x4000

_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JobObjectExtendedLimitInformation = 9
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_TERMINATE = 0x0001


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]
# 中文维护说明：_bind_child_to_kill_on_close_job；输入参数：child_pid；具体约束见函数体及原有文档。
def _bind_child_to_kill_on_close_job(child_pid: int) -> int:
    """Attach ``child_pid`` to a Win32 Job Object so it dies if the UI exits."""
    if sys.platform != "win32" or not child_pid:
        return 0
    try:
        k32 = ctypes.windll.kernel32
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return 0
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = k32.SetInformationJobObject(
            job,
            _JobObjectExtendedLimitInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            k32.CloseHandle(job)
            return 0
        proc_handle = k32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, int(child_pid))
        if proc_handle:
            k32.AssignProcessToJobObject(job, proc_handle)
            k32.CloseHandle(proc_handle)
        return int(job)
    except Exception:
        return 0


_SINGLE_INSTANCE_MUTEX = "Local\\EpitopeRank-ESM2-Desktop"


def _acquire_single_instance() -> object | None:
    """抢占单实例互斥体；已有实例在跑时返回 False。

    桌面上反复双击会开出多个进程，各自再起一个后端、抢 8800 起始端口，
    表现就是"越点越卡、最后进不去"。这里只允许一个实例，其余直接唤醒已有窗口。
    """
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    handle = kernel32.CreateMutexW(None, False, _SINGLE_INSTANCE_MUTEX)
    if not handle:
        return None
    # 互斥体已存在说明另一个实例正在运行（183 = ERROR_ALREADY_EXISTS）。
    if ctypes.get_last_error() == 183:
        kernel32.CloseHandle(handle)
        return False
    return handle


def _activate_existing_window() -> bool:
    """把已运行实例的窗口提到前台；找不到就返回 False。"""
    user32 = ctypes.windll.user32
    found: list[int] = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    # 中文维护说明：_callback；输入参数：hwnd、_lparam；具体约束见函数体及原有文档。
    def _callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if not length:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if buffer.value.startswith("EpitopeRank"):
            found.append(int(hwnd))
            return False
        return True

    user32.EnumWindows(WNDENUMPROC(_callback), 0)
    if not found:
        return False
    hwnd = found[0]
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    return True


def _pick_free_port(start: int = 8800, attempts: int = 40) -> int:
    """从 start 起找一个可绑定的本地端口（SO_REUSEADDR，避开 TIME_WAIT 干扰）。"""
    for offset in range(attempts):
        port = start + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _serve_backend_process(port: int) -> None:
    """子进程版后端入口（保留给需要进程隔离的部署方式）。"""
    if not getattr(sys, "frozen", False):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    from serve_ui import _load_local_env, _write_env_templates
    import uvicorn
    _load_local_env()
    _write_env_templates()
    from epitoperank.api.app import app
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=port,
        log_level="error",
        log_config=None,
        access_log=False,
    )
# 中文维护说明：_colorref；输入参数：hex_color；具体约束见函数体及原有文档。
def _colorref(hex_color: str) -> int:
    value = hex_color.lstrip("#")
    r, g, b = (int(value[i : i + 2], 16) for i in (0, 2, 4))
    return r | (g << 8) | (b << 16)
# 中文维护说明：_dwm_set；输入参数：hwnd、attribute、value；具体约束见函数体及原有文档。
def _dwm_set(hwnd: int, attribute: int, value: int) -> bool:
    try:
        setter = ctypes.windll.dwmapi.DwmSetWindowAttribute
    except (AttributeError, OSError):
        return False
    setter.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    setter.restype = ctypes.c_long
    packed = ctypes.c_int(value)
    try:
        return setter(wintypes.HWND(hwnd), attribute, ctypes.byref(packed), ctypes.sizeof(packed)) == 0
    except OSError:
        return False
# 中文维护说明：_apply_window_chrome；输入参数：hwnd、theme；具体约束见函数体及原有文档。
def _apply_window_chrome(hwnd: int, theme: str = "light") -> bool:
    if not hwnd or sys.platform != "win32":
        return False
    spec = _THEMES.get(theme, _THEMES["light"])
    ok_mode = _dwm_set(hwnd, _DWMWA_USE_IMMERSIVE_DARK_MODE, spec["dark_mode"])
    ok_cap = _dwm_set(hwnd, _DWMWA_CAPTION_COLOR, _colorref(spec["bg"]))
    _dwm_set(hwnd, _DWMWA_TEXT_COLOR, _colorref(spec["fg"]))
    _dwm_set(hwnd, _DWMWA_BORDER_COLOR, _colorref(spec["border"]))
    try:
        ctypes.windll.user32.SetWindowPos(
            wintypes.HWND(hwnd),
            None,
            0,
            0,
            0,
            0,
            _SWP_NOSIZE
            | _SWP_NOMOVE
            | _SWP_NOZORDER
            | _SWP_NOACTIVATE
            | _SWP_FRAMECHANGED
            | _SWP_ASYNCWINDOWPOS,
        )
    except OSError:
        pass
    return ok_mode or ok_cap
# 中文维护说明：_window_handle；输入参数：window；具体约束见函数体及原有文档。
def _window_handle(window: object | None) -> int:
    if window is not None:
        native = getattr(window, "native", None)
        if native is not None:
            try:
                handle = int(native.Handle.ToInt64())
                if handle:
                    return handle
            except Exception:
                pass
    return 0


class DesktopBridge:
    """JS-callable bridge exposed as ``window.pywebview.api``."""
    # 中文维护说明：__init__；输入参数：无显式参数；具体约束见函数体及原有文档。
    def __init__(self) -> None:
        # pywebview recursively inspects every public attribute of js_api.
        # Exposing the window here makes it walk the entire native object graph
        # during navigation, holding the GIL and freezing the UI.
        self._window: object | None = None
        self._theme: str = "light"
    # 中文维护说明：set_theme；输入参数：theme；具体约束见函数体及原有文档。
    def set_theme(self, theme: str) -> bool:
        # 深色主题已停用：任何入参都落到唯一浅色主题，避免旧前端把窗口切回暗色。
        normalized = "light"
        hwnd = _window_handle(self._window)
        if normalized == self._theme and hwnd:
            return True
        self._theme = normalized
        if hwnd:
            threading.Thread(
                target=_apply_window_chrome,
                args=(hwnd, normalized),
                daemon=True,
            ).start()
        return True


_UNHOOK_LOCK = threading.Lock()
_UNHOOKED_WINDOW_KEYS: set[str] = set()
# 中文维护说明：_unhook_pywebview_network_filter；输入参数：window；具体约束见函数体及原有文档。
def _unhook_pywebview_network_filter(window: object) -> bool:
    """Detach pywebview's wildcard WebResourceRequested filter on the UI thread.

    pywebview registers ``AddWebResourceRequestedFilter('*', All)`` by default,
    which pauses every HTTP/image fetch in Edge WebView2 to marshal headers into
    Python on the WinForms UI thread. Removing it lets WebView2 communicate
    directly over C++ loopback TCP with zero UI-thread overhead.

    Idempotent: once ``CoreWebView2`` is unhooked for a window, subsequent calls
    return immediately.
    """
    window_key = str(getattr(window, "uid", None) or id(window))
    with _UNHOOK_LOCK:
        if window_key in _UNHOOKED_WINDOW_KEYS:
            return True
    try:
        from System import Action
        from Microsoft.Web.WebView2.Core import CoreWebView2WebResourceContext
        from webview.platforms.winforms import BrowserView

        form = getattr(window, "native", None)
        browser = BrowserView.instances.get(getattr(window, "uid", None), None)
        if form is None or browser is None:
            return False
        edge = getattr(browser, "browser", None)
        if edge is None or getattr(edge, "webview", None) is None:
            return False
        # 中文维护说明：_strip；输入参数：无显式参数；具体约束见函数体及原有文档。
        def _strip() -> None:
            with _UNHOOK_LOCK:
                if window_key in _UNHOOKED_WINDOW_KEYS:
                    return
            try:
                core = edge.webview.CoreWebView2
                if core is None:
                    return
                core.RemoveWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All)
                core.WebResourceRequested -= edge.on_web_resource_request
                core.WebResourceResponseReceived -= edge.on_web_resource_response
                with _UNHOOK_LOCK:
                    _UNHOOKED_WINDOW_KEYS.add(window_key)
            except Exception:
                pass

        form.BeginInvoke(Action(_strip))
        return True
    except Exception:
        return False
# 中文维护说明：_webview_storage_dir；输入参数：无显式参数；具体约束见函数体及原有文档。
def _webview_storage_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    target = Path(base) / "EpitopeRank" / "webview2"
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError:
        return ""
    return str(target)


def _boot_log(message: str) -> None:
    """Write lightweight startup diagnostics so console=False failures are never silent."""
    try:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        log_dir = Path(base) / "EpitopeRank" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with (log_dir / "desktop_boot.log").open("a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] [pid={os.getpid()}] {message}\n")
    except Exception:
        pass


def _close_pyinstaller_splash() -> None:
    """关闭 onefile 解压阶段的启动图；源码运行时该模块不存在，直接跳过。"""
    try:
        import pyi_splash  # type: ignore

        pyi_splash.close()
    except Exception:  # noqa: BLE001 - splash 只在打包版存在
        pass


def _splash_error(window: object, message: str) -> None:
    """把启动失败原因显示在过渡页上，避免只剩一片白屏。"""
    try:
        safe = json.dumps(message, ensure_ascii=False)
        window.evaluate_js(
            "(function(){var t=document.getElementById('splash-title');"
            "var n=document.getElementById('splash-note');"
            "var b=document.getElementById('splash-bar');"
            "if(t){t.textContent='启动失败';t.className='err';}"
            f"if(n){{n.textContent={safe};}}"
            "if(b){b.style.display='none';}})();"
        )
    except Exception:  # noqa: BLE001 - 窗口已关闭时忽略
        pass
def main() -> int:
    guard = _acquire_single_instance()
    if guard is False:
        # 已有实例：唤醒它的窗口并立即退出，不再起第二个后端。
        _boot_log("single-instance mutex already held; activating existing window")
        _activate_existing_window()
        return 0

    port = _pick_free_port(8800)
    url = f"http://127.0.0.1:{port}/"
    _boot_log(f"main start frozen={getattr(sys, 'frozen', False)} port={port}")

    backend_proc = multiprocessing.Process(
        target=_serve_backend_process,
        args=(port,),
        name="epitoperank-backend",
        daemon=True,
    )
    backend_proc.start()
    _boot_log(f"backend_proc started pid={backend_proc.pid} alive={backend_proc.is_alive()}")
    _job_handle = _bind_child_to_kill_on_close_job(backend_proc.pid or 0)

    # 先建窗口再等后端：窗口立刻出现（过渡页），后端就绪后 load_url 换页。
    # 原来的写法是"health 200 才建窗"，用户在这十几秒里看到的是桌面，很像卡死。
    import webview

    bridge = DesktopBridge()
    storage_path = _webview_storage_dir()
    window = webview.create_window(
        WINDOW_TITLE,
        html=_SPLASH_HTML,
        js_api=bridge,
        width=1440,
        height=900,
        min_size=(1060, 680),
        background_color=_THEMES["light"]["bg"],
        text_select=True,
    )
    bridge._window = window
    # 中文维护说明：_on_shown；输入参数：无显式参数；具体约束见函数体及原有文档。
    def _on_shown() -> None:
        _boot_log("event shown")
        # 原生启动图此时已由窗口接棒，关掉它避免两层叠在一起。
        _close_pyinstaller_splash()
        # 解除 pywebview 通配符网络拦截（B3），避免每次请求切回 WinForms UI 线程导致卡顿。
        try:
            _unhook_pywebview_network_filter(window)
        except Exception:
            pass
        # 中文维护说明：_chrome_init；输入参数：无显式参数；具体约束见函数体及原有文档。
        def _chrome_init() -> None:
            for _ in range(25):
                hwnd = _window_handle(window)
                if hwnd and _apply_window_chrome(hwnd, bridge._theme):
                    break
                time.sleep(0.1)

        threading.Thread(target=_chrome_init, daemon=True).start()
    # 中文维护说明：_on_loaded；输入参数：无显式参数；具体约束见函数体及原有文档。
    def _on_loaded() -> None:
        _boot_log(f"event loaded url={getattr(window, 'get_current_url', lambda: '')()}")
        # 若 shown 阶段 CoreWebView2 尚未就绪，在 loaded 阶段幂等补执行一次摘除。
        try:
            _unhook_pywebview_network_filter(window)
        except Exception:
            pass

    window.events.shown += _on_shown
    window.events.loaded += _on_loaded

    def _boot() -> None:
        """等后端健康检查通过后切到真实界面；失败时在过渡页上说明原因。"""
        _boot_log("_boot entered")
        try:
            # 显式绕过系统代理/VPN，防止本地 127.0.0.1 健康检查被代理拖慢或卡死（B4）。
            direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            deadline = time.monotonic() + 90
            last_err = ""
            while time.monotonic() < deadline:
                if not backend_proc.is_alive():
                    _boot_log(f"_boot backend died exitcode={backend_proc.exitcode}")
                    _splash_error(window, "本地分析服务未能启动，请检查端口占用或查看日志。")
                    return
                try:
                    with direct_opener.open(url + "api/health", timeout=0.6) as response:
                        if response.status == 200:
                            _boot_log(f"_boot health=200; calling load_url({url})")
                            try:
                                window.load_url(url)
                                _boot_log("_boot load_url returned")
                            except Exception as exc:  # noqa: BLE001 - 用户可能已关窗
                                _boot_log(f"_boot load_url error: {exc!r}")
                            return
                except Exception as exc:
                    err_s = repr(exc)
                    if err_s != last_err:
                        _boot_log(f"_boot health poll error: {err_s}")
                        last_err = err_s
                    time.sleep(0.05)
            _boot_log("_boot timed out after 90s")
            _splash_error(window, "本地分析服务启动超时（90 秒）。请重启应用，或查看 runtime/logs 下的日志。")
        except Exception as exc:
            _boot_log(f"_boot fatal exception: {exc!r}")
            _splash_error(window, f"启动器异常：{exc}")

    start_kwargs: dict[str, object] = {
        "gui": "edgechromium",
        "private_mode": False,
    }
    if storage_path:
        start_kwargs["storage_path"] = storage_path
    try:
        webview.start(_boot, **start_kwargs)
    finally:
        _close_pyinstaller_splash()
        if backend_proc.is_alive():
            backend_proc.terminate()
            backend_proc.join(timeout=3)
            if backend_proc.is_alive():
                backend_proc.kill()
        if _job_handle and sys.platform == "win32":
            ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(_job_handle))
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    try:
        raise SystemExit(main())
    except Exception as error:
        if sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(0, str(error), "EpitopeRank 启动失败", 0x10)
        raise
