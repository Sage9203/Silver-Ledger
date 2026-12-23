"""Adapters for community exports. Internal timestamps are Beijing wall time."""
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .store import BEIJING, InputError, import_payload, official_rows, parse_time

POOLS = {"limited_drama": "2001", "standard_drama": "1001", "limited_monologue": "3001",
         "standard_monologue": "1002", "debut_drama": "4001"}
TYPES = {"character": "角色", "motive": "动机", "unknown": "未知"}
ITEMS = json.loads(Path(__file__).with_name("items.json").read_text("utf8"))
BY_NAME = {name: (code, stars, "角色" if code.startswith("char_") else "动机")
           for name, code, stars in ITEMS}
BY_CODE = {code: name for name, code, stars in ITEMS}


def spgf_rows(block):
    groups = defaultdict(list)
    for item in block["list"]:
        pid = POOLS[item["pool_type"]]
        date = item["pulled_at"]
        if datetime.fromisoformat(date).tzinfo is None:
            zone = block.get("region_time_zone", block.get("server_timezone", "Etc/GMT-8"))
            if zone in ("UTC", "Etc/UTC"):
                date += "Z"
            elif zone not in ("Etc/GMT-8", "Asia/Shanghai", "Asia/Hong_Kong", "Asia/Taipei"):
                raise InputError("无法换算该时区，请使用带 UTC 偏移的时间")
        groups[pid, parse_time(date)].append(item)

    for (pid, date), batch in groups.items():
        def position(item):
            order = item.get("source_order")
            seq = item.get("seq_in_batch")
            if order is not None and type(order) is not int:
                raise InputError("来源顺序无效")
            if seq is not None and (type(seq) is not int or seq < 0):
                raise InputError("同秒序号无效")
            return (2147483647 if order is None else order, seq or 0)

        keys = [position(item) for item in batch]
        uncertain = len(set(keys)) != len(keys) or (
            len({k[0] for k in keys}) < len(keys) and any(i.get("seq_in_batch") is None for i in batch))
        for index, item in enumerate(sorted(batch, key=position)):
            code = item.get("item_id")
            name = item.get("item_name") or BY_CODE.get(code)
            if not isinstance(name, str) or not 1 <= len(name.strip()) <= 128:
                raise InputError("缺少有效物品名称，请核对原文件")
            known = BY_NAME.get(name.strip())
            kind = TYPES[item.get("item_type", "unknown")]
            stars = item.get("rarity")
            if known and (not code or code == known[0]):
                if stars is None:
                    stars = known[1]
                if kind == "未知":
                    kind = known[2]
            up = item.get("is_rate_up")
            meta = {k: item[k] for k in ("remote_id", "banner_id", "raw_item_id", "item_id")
                    if item.get(k) is not None}
            if not all(isinstance(v, str) for v in meta.values()):
                raise InputError("SPGF 标识应为文本")
            for field in ("seq_in_batch", "source_order"):
                if item.get(field) is not None:
                    meta[field] = item[field]
            if item.get("is_manual_override") is True:
                meta["is_manual_override"] = True
            flags = item.get("silver_ledger", {})
            if not isinstance(flags, dict) or any(type(flags.get(k, False)) is not bool
                                                  for k in ("order_unknown", "gap_before")):
                raise InputError("白银账簿的顺序或缺口标记无效，请改用原生 JSON")
            yield dict(pool_id=pid, item_name=name, item_type=kind, rarity=stars, is_up=up,
                       up_unknown=up is None and pid in ("2001", "3001") and str(stars) in ("4", "5"),
                       pulled_at=date, seen_order=len(batch)-1-index,
                       order_unknown=uncertain or flags.get("order_unknown", False),
                       gap_before=flags.get("gap_before", False),
                       exchange=json.dumps(meta, ensure_ascii=False) if meta else "")


def decode(payload, selection=None):
    """Return records, account binding and preview text. Never flatten multiple UIDs."""
    try:
        if not isinstance(payload, dict):
            return import_payload(payload), None, ""
        info = payload.get("info", {})
        if "accounts" in payload or "spgf_version" in info:
            if info.get("spgf_version") != "1.0":
                raise InputError("仅支持 SPGF 1.0，请检查文件版本")
            blocks = payload["accounts"]
            if not isinstance(blocks, list) or not blocks:
                raise InputError("未找到 SPGF 账号")
            if selection is None and len(blocks) == 1:
                selection = 0
            if type(selection) is not int or not 0 <= selection < len(blocks):
                raise InputError("请先选择一个账号")
            block = blocks[selection]
            if block.get("region", "cn") != "cn":
                raise InputError("目前只支持国服 SPGF，请选择国服账号")
            uid, server = block["uid"], "cn"
            rows = list(spgf_rows(block))
            label = "SPGF 1.0 国服（不区分具体服务器，其他工具转存可能丢失缺口和顺序争议）"
            if any(r["gap_before"] for r in rows):
                label += " 部分历史未衔接。"
            if any(r["order_unknown"] for r in rows):
                label += " 部分同秒顺序待核对。"
            if any(r["up_unknown"] for r in rows):
                label += " 部分 UP 状态未知。"
        elif "silverpalace" in payload:
            block, = payload["silverpalace"]
            if info.get("export_app") != "NekoGame" or info.get("version") != "v4.0" or block["timezone"] != 8:
                raise InputError("仅支持 NekoGame v4.0 东八区导出")
            uid, server = block["uid"], "cn"
            if any(str(r.get("uid", uid)) != uid or str(r.get("count", 1)) != "1" for r in block["list"]):
                raise InputError("单条记录的账号或数量异常，请核对原文件")
            rows = [dict(pool_id=r["gacha_type"], item_name=r["name"], item_type=r["item_type"],
                         level=r["level"], is_up=r["is_up"], rarity=r["rank_type"],
                         pulled_at=r["time"], seen_order=r["seen_order"]) for r in block["list"]]
            label = "NekoGame（请确认来自国服）"
        elif payload.get("game") == "silver-palace":
            version = payload["schema_version"]
            if version not in ("1.0", "1.1") or payload["date_timezone"] != "server":
                raise InputError("仅支持 AixLnyt 1.0 / 1.1 服务器时间")
            uid, server = payload["uid"], "unspecified"
            pools = [payload] if version == "1.0" else payload["pools"]
            if len({str(pool["pool_id"]) for pool in pools}) != len(pools):
                raise InputError("同一卡池出现多次，请分别导入")
            rows = [row for pool in pools for row in official_rows(str(pool["pool_id"]), pool["records"])]
            label = "AixLnyt（无区服，按原服时间保存，请使用独立档案）"
        else:
            acct = payload.get("account")
            binding = None
            if isinstance(acct, dict) and acct.get("role_id"):
                binding = (str(acct.get("server_id") or ""), str(acct["role_id"]))
            return import_payload(payload), binding, ""
        if not isinstance(uid, str) or not 1 <= len(uid.strip()) <= 64 or uid.lower() == "unknown":
            raise InputError("账号标识无效，请检查导出文件")
        return rows, (server, uid.strip()), label + " · 尾号 " + uid.strip()[-4:]
    except InputError:
        raise
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
        raise InputError("交换文件字段不全或卡池、时间格式不支持，请检查原文件") from None


def export_spgf(payload, manual_uid=""):
    acct = payload["account"]
    uid = acct["role_id"] or manual_uid
    if not isinstance(uid, str) or not 1 <= len(uid.strip()) <= 64 or acct["server_id"] == "unspecified":
        raise InputError("请核对国服 UID 和区服，未知区服请使用账簿 JSON")
    pools = {v: k for k, v in POOLS.items()}
    types = {v: k for k, v in TYPES.items()}
    groups = defaultdict(list)
    rows = []
    for r in payload["records"]:
        if len(r["item_name"]) > 128:
            raise InputError("名称超过 SPGF 的 128 字限制，请使用账簿 JSON")
        date = datetime.fromisoformat(r["pulled_at"]).replace(tzinfo=BEIJING)
        key = r["pool_id"], date
        meta = json.loads(r.get("exchange") or "{}")
        known = BY_NAME.get(r["item_name"])
        if known and known[1:] == (r["rarity"], r["item_type"]):
            meta.setdefault("item_id", known[0])
        flags = {k: True for k in ("order_unknown", "gap_before") if r.get(k)}
        if flags:
            meta["silver_ledger"] = flags
        groups[key].append(dict(
            meta, pool_type=pools[key[0]], item_name=r["item_name"],
            item_type=types.get(r["item_type"], "unknown"), rarity=r["rarity"],
            is_rate_up=None if r.get("up_unknown") or key[0] not in ("2001", "3001") else r["is_up"],
            pulled_at=date.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")))
    for group in groups.values():
        # Keep non-contiguous sequence numbers used by peer fingerprints when possible.
        keys = [(r.get("source_order", 2147483647), r.get("seq_in_batch", -1)) for r in group]
        if keys != sorted(keys) or len({k[1] for k in keys}) != len(keys) or any(k[1] < 0 for k in keys):
            for seq, row in enumerate(group):
                row.pop("source_order", None)
                row["seq_in_batch"] = seq
        rows.extend(group)
    return {"info": {"spgf_version": "1.0", "export_app": "Silver Ledger",
                     "export_app_version": __version__, "export_timestamp": int(datetime.now().timestamp())},
            "accounts": [{"uid": uid.strip(), "region": "cn", "region_time_zone": "Etc/GMT-8", "list": rows}]}
