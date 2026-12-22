"""Weighted draws without replacement. Inputs are owned prizes, not a draw log."""
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from itertools import accumulate


@dataclass(frozen=True)
class Prize:
    name: str
    first: int
    later: int


@dataclass(frozen=True)
class FinitePool:
    costs: tuple[int, ...]
    prizes: tuple[Prize, ...]

    def __post_init__(self):
        if len(self.costs) != len(self.prizes) or len({p.name for p in self.prizes}) != len(self.prizes):
            raise ValueError("每抽需对应一个独立奖品")
        if not any(p.first for p in self.prizes) or any(p.first < 0 or p.later <= 0 for p in self.prizes):
            raise ValueError("奖品权重无效")

    def _weights(self, owned):
        return {p.name: p.later if owned else p.first for p in self.prizes if p.name not in owned}

    def _state(self, acquired):
        items = tuple(acquired)
        owned = frozenset(items)
        if len(items) != len(owned) or owned.difference(p.name for p in self.prizes):
            raise ValueError("奖品重复或不属于本期奖池")
        if owned and not any(p.first and p.name in owned for p in self.prizes):
            raise ValueError("已获奖品中缺少可在首抽获得的奖品")
        return owned

    def progress(self, acquired=()):
        owned = self._state(acquired)
        weights = self._weights(owned)
        total = sum(weights.values())
        n = len(owned)
        return {
            "draws": n, "owned": owned, "remaining": tuple(weights),
            "spent": sum(self.costs[:n]), "to_clear": sum(self.costs[n:]),
            "next": {name: Fraction(w, total) for name, w in weights.items()},
        }

    def distribution(self, target, acquired=()):
        """Chance of obtaining target at each future draw, starting with the next."""
        if target not in {p.name for p in self.prizes}:
            raise ValueError("目标不属于本期奖池")
        start = self._state(acquired)
        # Merge paths with the same owned set. Stop each path when the target drops.
        states = {start: Fraction(1)} if target not in start else {}
        result = []
        for _ in self.costs[len(start):]:
            following = defaultdict(Fraction)
            hit = Fraction()
            for owned, chance in states.items():
                weights = self._weights(owned)
                unit = chance / sum(weights.values())
                for name, weight in weights.items():
                    if name == target:
                        hit += unit * weight
                    elif weight:
                        following[owned | {name}] += unit * weight
            result.append(hit)
            states = following
        return tuple(result)

    def forecast(self, target, draws, acquired=()):
        """Probability within draws, and expected cost until obtained (no draw cap)."""
        if draws < 0:
            raise ValueError("抽数不能为负")
        owned = self._state(acquired)
        chances = self.distribution(target, owned)
        costs = accumulate(self.costs[len(owned):])
        cost = sum((keys * p for keys, p in zip(costs, chances, strict=True)), Fraction())
        return sum(chances[:draws], Fraction()), cost


# 拾星入夜 · Costs are in 流光之钥, excluding any bonus rewards.
STARRY_NIGHT = FinitePool(
    costs=(0, 1, 2, 3, 5, 7, 9, 12, 15, 18),
    prizes=(
        Prize("夜驰", 0, 1), Prize("魔法一夜", 0, 3), Prize("审视弹×10", 5, 5),
        Prize("演绎弹×5", 10, 10), Prize("解谜弹×5", 10, 10),
        Prize("少女的心愿", 99, 99), Prize("新衣照旧影", 99, 99), Prize("难忘之夜", 99, 99),
        Prize("《万物研究》精通篇×10", 99, 99), Prize("溯源的晶石书签×10", 99, 99),
    ),
)
