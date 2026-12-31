import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
DEFAULT_RENDER_TIMEOUT = 1800


def configured_render_timeout():
    raw = os.getenv("LIBREOFFICE_TIMEOUT", "").strip()
    if raw:
        try:
            value = int(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    return DEFAULT_RENDER_TIMEOUT


class LibreOfficeError(RuntimeError):
    pass


class LibreOfficeUnavailableError(LibreOfficeError):
    pass


class LibreOfficeConversionError(LibreOfficeError):
    pass


def _normalize_candidate(raw):
    if not raw:
        return None
    path = Path(str(raw).strip().strip('"'))
    candidates = [path]
    if path.is_dir():
        candidates = []
        for exe in ("soffice.exe", "soffice"):
            candidates.append(path / exe)
            candidates.append(path / "program" / exe)
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return None


def _windows_candidates():
    if sys.platform != "win32":
        return []
    paths = []
    try:
        import winreg
        for root, subkey in (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\soffice.exe"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\soffice.exe"),
        ):
            try:
                with winreg.OpenKey(root, subkey) as key:
                    value, _ = winreg.QueryValueEx(key, None)
                    paths.append(value)
            except OSError:
                pass
        for subkey in (
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*",
            r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*",
        ):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey) as key:
                    for i in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            name = winreg.EnumKey(key, i)
                            with winreg.OpenKey(key, name) as sub:
                                display, _ = winreg.QueryValueEx(sub, "DisplayName")
                                if "LibreOffice" not in str(display):
                                    continue
                                location, _ = winreg.QueryValueEx(sub, "InstallLocation")
                                if location:
                                    paths.append(str(Path(location) / "program" / "soffice.exe"))
                        except OSError:
                            continue
            except OSError:
                pass
    except Exception:
        pass
    for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if not base:
            continue
        paths.append(str(Path(base) / "LibreOffice" / "program" / "soffice.exe"))
        if env == "LOCALAPPDATA":
            paths.append(str(Path(base) / "Programs" / "LibreOffice" / "program" / "soffice.exe"))
    return paths


def find_libreoffice():
    env_path = os.environ.get("LIBREOFFICE_PATH")
    if env_path:
        found = _normalize_candidate(env_path)
        if found:
            return found
    for command in ("soffice", "libreoffice"):
        found = shutil.which(command)
        if found:
            resolved = _normalize_candidate(found)
            if resolved:
                return resolved
    candidates = [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
        "/usr/bin/libreoffice",
        "/usr/bin/soffice",
        "/usr/lib/libreoffice/program/soffice",
    ]
    candidates.extend(_windows_candidates())
    for raw in candidates:
        found = _normalize_candidate(raw)
        if found:
            return found
    return None


def libreoffice_status():
    exe = find_libreoffice()
    if exe is None:
        message = (
            "未检测到 LibreOffice。请安装 LibreOffice，或设置环境变量 "
            "LIBREOFFICE_PATH 指向 soffice.exe（例如 D:\\LibreOffice\\program\\soffice.exe）。"
        )
        return {"available": False, "path": None, "message": message}
    return {"available": True, "path": str(exe), "message": "已检测到 LibreOffice"}


def _terminate_process(proc):
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                       capture_output=True, creationflags=CREATE_NO_WINDOW)
    else:
        proc.terminate()
    try:
        proc.communicate(timeout=5)
    except Exception:
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.communicate(timeout=5)
        except Exception:
            pass


def render_pdf(source_path, out_dir, timeout=None, cancel_check=None):
    if Path(source_path).suffix.lower() not in (".docx", ".xlsx"):
        raise ValueError("页面对照仅支持 DOCX 和 XLSX")
    if timeout is None:
        timeout = configured_render_timeout()
    extension = "pdf"
    exe = find_libreoffice()
    if exe is None:
        raise LibreOfficeUnavailableError(libreoffice_status()["message"])
    source = Path(source_path).resolve()
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    expected = out / f"{source.stem}.{extension}"
    if expected == source:
        raise ValueError("转换目录必须与原件目录分离")
    if expected.exists():
        expected.unlink()
    with tempfile.TemporaryDirectory(prefix="lo_profile_") as profile_dir:
        profile_uri = Path(profile_dir).resolve().as_uri()
        cmd = [
            str(exe),
            "--headless",
            "--nologo",
            "--nodefault",
            "--nofirststartwizard",
            "--norestore",
            f"-env:UserInstallation={profile_uri}",
            "--convert-to",
            extension,
            "--outdir",
            str(out),
            str(source),
        ]
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError as exc:
            raise LibreOfficeConversionError(f"无法启动 LibreOffice：{exc}") from exc
        started = time.monotonic()
        cancel_error = None
        stdout = stderr = ""
        try:
            while True:
                if cancel_check is not None:
                    try:
                        cancel_check()
                    except Exception as exc:
                        cancel_error = exc
                        _terminate_process(proc)
                        break
                remaining = timeout - (time.monotonic() - started)
                if remaining <= 0:
                    _terminate_process(proc)
                    raise LibreOfficeConversionError(
                        f"LibreOffice 转换超时（{timeout} 秒）；可设置环境变量 LIBREOFFICE_TIMEOUT 调整单份转换时限"
                    )
                try:
                    stdout, stderr = proc.communicate(timeout=min(0.5, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            _terminate_process(proc)
            raise
    if cancel_error is not None:
        raise cancel_error
    if proc.returncode != 0:
        detail = (stderr or stdout or "").strip()[-500:]
        raise LibreOfficeConversionError(f"LibreOffice 转换失败：{detail or f'退出码 {proc.returncode}'}")
    if not expected.is_file() or not expected.stat().st_size:
        detail = (stderr or stdout or "").strip()[-500:]
        raise LibreOfficeConversionError(f"LibreOffice 未生成 {extension.upper()} 文件：{detail or '无输出'}")
    return expected
