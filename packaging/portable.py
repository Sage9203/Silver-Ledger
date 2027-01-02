"""Build the Windows x64 release from an explicit resource list."""
import hashlib
import importlib.metadata as md
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from spe_gacha import __version__

NAME = "白银账簿"
FILES = ["web/" + f for f in ("app.js", "events.js", "shell.js", "style.css", "index.html",
                              "city.svg", "ledger.ico", "ledger.svg")]
FILES += ["spe_gacha/items.json", "spe_gacha/event_ocr.ps1"]
ART = {"wuning.ico": "06f2cca9d54604cd3258b724aad905f82b9a432ad18eeaa444f97098edb82708",
       "wuning.png": "07fc960b3e8cbe1cc1ab910b8d7b0acff0c7d3c3fcb888549f8726d4c3e47b75"}


def tls_data():
    # Some Python distributions load this distrust list in SSLContext.__new__.
    # Ordinary CPython has no such dependency. Never substitute a different CA list.
    ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    pem = Path(ssl.__file__).with_name("codex-rejected-cas.pem")
    return ["--add-data", f"{pem}{os.pathsep}."] if pem.is_file() else []


def verify_tls_bundle(archive):
    data = tls_data()
    if data:
        pem = Path(ssl.__file__).with_name("codex-rejected-cas.pem")
        with zipfile.ZipFile(archive) as z:
            if z.read(f"{NAME}/_internal/{pem.name}") != pem.read_bytes():
                raise ValueError("Packaged TLS distrust list differs from build runtime")


def freeze(out):
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed",
            "--noupx", "--distpath", str(out), "--workpath", str(out / "build"),
            "--specpath", str(out / "build"), "--name", NAME, "--log-level", "WARN",
            "--hidden-import", "webview.platforms.edgechromium",
            "--hidden-import", "webview.platforms.winforms", "--collect-data", "webview",
            "--exclude-module", "tkinter", "--exclude-module", "setuptools",
            "--exclude-module", "pytest", "--exclude-module", "IPython",
            "--icon", str(ROOT / "web/local-brand/wuning.ico"),
            "--version-file", str(ROOT / "packaging/version.txt")]
    args.extend(tls_data())
    resources = FILES.copy()
    for filename, expected in ART.items():
        path = ROOT / "web/local-brand" / filename
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Unexpected local artwork: {filename}")
        resources.append(path.relative_to(ROOT).as_posix())
    for f in resources:
        args.extend(["--add-data", f"{ROOT / f}{os.pathsep}{Path(f).parent}"])
    subprocess.run(args + ["desktop.py"], cwd=ROOT, check=True)
    folder = out / NAME
    # Both windowed entry points share _internal and the same per-user ledger.
    shutil.copyfile(folder / (NAME + ".exe"), folder / (NAME + "（浏览器版）.exe"))
    lib = folder / "_internal/webview/lib"
    for f in ("pywebview-android.jar", "WebBrowserInterop.x86.dll"):
        (lib / f).unlink(missing_ok=True)
    # pywebview 6.2.1 resolves all three loader directories even on x64.



def bundle(out):
    folder = out / NAME
    docs = ROOT / "packaging"
    shutil.copyfile(ROOT / "LICENSE", folder / "LICENSE.txt")
    for label in ("使用说明", "更新说明", "素材来源与权利"):
        f = label + ".txt"
        (folder / f).write_text((docs / f).read_text("utf8"), "utf-8-sig")
    notices = folder / "licenses"
    shutil.copytree(docs / "notices", notices)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", notices / "Python.txt")
    lines = [
        "白银账簿 · 第三方声明   " + __version__,
        "本项目基于 SilverPalaceGachaStats v0.2.0（049cc7c）。",
        "https://github.com/Wrhyija1379/SilverPalaceGachaStats",
        "物品字典致谢 SilverPalace-Toolkit 贡献者。项目 MIT 正文及版权声明见 LICENSE.txt。",
        "雾宁相关美术不适用 MIT，详见「素材来源与权利.txt」。",
        "", "组件与许可文本见 licenses 目录。", "CPython " + sys.version.split()[0] + " · PSF 及随附组件许可",
        "Microsoft WebView2 SDK 1.0.3856.49 · Microsoft Corporation，使用系统 WebView2 Runtime",
        "Microsoft Visual C++ Runtime / UCRT · Microsoft Corporation",
        "SQLite · public domain   https://sqlite.org/copyright.html",
        "OpenSSL · Apache-2.0   https://www.openssl.org/",
        "domJSON.js 0.1.2 · MIT · Copyright (c) 2013 Alex Zaslavsky",
        "PyInstaller 仅使用引导程序及运行时钩子，许可与例外见相应 COPYING.txt。",
        "proxy_tools 元数据标注 MIT，另附上游作者的 BSD 版权声明。",
        "https://github.com/jtushman/proxy_tools/blob/master/LICENSE.txt",
        "https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3856.49", ""]
    for name in ("requests", "urllib3", "idna", "charset-normalizer", "certifi", "cryptography",
                 "cffi", "pycparser", "pywebview", "bottle", "proxy_tools", "typing_extensions",
                 "pythonnet", "clr_loader", "PyInstaller"):
        package = md.distribution(name)
        lines.append(f"{name} {package.version}   https://pypi.org/project/{name}/{package.version}/")
        for file in package.files or ():
            if ".dist-info/" in str(file) and file.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")):
                shutil.copyfile(package.locate_file(file), notices / (name + "-" + file.name))
    (folder / "第三方声明.txt").write_text("\n".join(lines) + "\n", "utf-8-sig")
    archive = out / f"Silver-Ledger-{__version__}-windows-x64.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(out))
    verify_tls_bundle(archive)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n", "ascii")
    print(archive.name, archive.stat().st_size, digest)


if __name__ == "__main__":
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        raise SystemExit("Use Windows x64 Python")
    dest = Path(sys.argv[1]).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    if (dest / NAME).exists():
        raise SystemExit("Choose a fresh output directory")
    freeze(dest)
    bundle(dest)
