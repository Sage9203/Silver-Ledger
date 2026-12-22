"""Current treasure event. Positions are explicit, times may be unknown."""
from datetime import datetime
from functools import lru_cache
from itertools import accumulate

from .event_pool import STARRY_NIGHT as POOL
from .store import InputError

EVENT = ("starry-night", "2026-12")
NAMES = tuple(p.name for p in POOL.prizes)
LIMITED = tuple(p.name for p in POOL.prizes if not p.first)


def state(store, account):
    return dict(title="拾星入夜", end="2027-01-25T06:00:00+08:00", prizes=NAMES,
                limited=LIMITED, costs=POOL.costs, rows=store.event_rows(account, *EVENT))


def check_rows(rows):
    if not isinstance(rows, list) or len(rows) > len(NAMES):
        raise InputError("请核对活动抽数。")
    seen = set()
    last = ""
    for row in rows:
        if not isinstance(row, dict) or row.get("name") not in NAMES:
            raise InputError("请选择本期奖品。")
        name, stamp = row["name"], row.get("time")
        if name in seen or (not seen and name in LIMITED):
            raise InputError("奖品不能重复，首抽不能获得限定奖励。")
        seen.add(name)
        if stamp == "":
            continue
        try:
            if datetime.fromisoformat(stamp).strftime("%Y-%m-%d %H:%M:%S") != stamp:
                raise ValueError
        except (ValueError, TypeError):
            raise InputError("请核对抽取时间，未知可留空。") from None
        if stamp < last:
            raise InputError("请按从早到晚的顺序排列记录。")
        last = stamp


@lru_cache(maxsize=64)
def distribution(target, owned=()):
    return POOL.distribution(target, owned)


def analyze(owned, target):
    if not isinstance(owned, list) or not all(n in NAMES for n in owned) or target not in NAMES:
        raise InputError("请选择本期奖品。")
    try:
        progress = POOL.progress(owned)
    except ValueError as exc:
        raise InputError(str(exc)) from None
    n = len(owned)
    chances = distribution(target, tuple(sorted(owned))) if target not in owned else ()
    return dict(next={k: float(v) for k, v in progress["next"].items()},
                draws=n, spent=progress["spent"], clear=progress["to_clear"],
                expectedDraws=float(sum(i * p for i, p in enumerate(chances, 1))),
                expectedKeys=float(sum(c * p for c, p in zip(accumulate(POOL.costs[n:]), chances))),
                cumulative=list(map(float, accumulate(chances))),
                initial={name: list(map(float, accumulate(distribution(name)))) for name in LIMITED})
