"""Read a temporary in-memory table image with the installed Windows OCR engine."""
import base64
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess

from .events import NAMES
from .store import InputError


def parse(lines):
    rows = []
    for line in sorted(lines, key=lambda x: x["y"]):
        text = line["value"]
        if "奖品名称" in text or "抽取时间" in text:
            continue
        name = re.sub(r"[*xX×](?=\d+$)", "×", text)
        stamp = re.sub("[·.]", "-", text)
        is_time = line["x"] > .45 and name not in NAMES
        if is_time and not re.search(r"\d{2}", stamp):
            continue
        if not is_time and name not in NAMES and not re.search("[一-龥]", text):
            continue
        key = "time" if is_time else "name"
        if not rows or abs(line["y"] - rows[-1]["y"]) > line["h"] * .65 or key in rows[-1]:
            rows.append({"y": line["y"]})
        if is_time:
            try:
                if not re.fullmatch(r"\d{4}-\d\d-\d{4}:\d\d:\d\d", stamp):
                    raise ValueError
                value = datetime.strptime(stamp, "%Y-%m-%d%H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")
            except ValueError:
                value = ""
        else:
            value = name if name in NAMES else ""
        rows[-1][key] = value
    return [dict(name=r.get("name", ""), time=r.get("time", "")) for r in rows
            if r.get("name") or r.get("time")]


def recognize(image):
    try:
        raw = base64.b64decode(image, validate=True)
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError
        script = Path(__file__).with_suffix(".ps1").read_text(encoding="utf-8")
        proc = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                              input=raw, capture_output=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=18)
        if proc.returncode == 2:
            raise InputError("未安装 Windows 中文识别组件，可按顺序点选奖品。")
        if not proc.returncode:
            rows = parse(json.loads(proc.stdout.decode("utf-8-sig")))
            if 0 < len(rows) <= len(NAMES):
                return rows
    except InputError:
        raise
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
        pass
    raise InputError("无法识别，请裁剪到抽取记录表格后重试，或按顺序点选奖品。")
