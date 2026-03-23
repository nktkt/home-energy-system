"""
負荷分散モジュール
優先度ベースの負荷管理と電力配分最適化
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum

logger = logging.getLogger(__name__)


class LoadPriority(IntEnum):
    CRITICAL = 0   # 停電時も維持 (冷蔵庫, 通信)
    HIGH = 1       # 高優先 (照明, PC)
    MEDIUM = 2     # 中優先 (エアコン, 洗濯機)
    LOW = 3        # 低優先 (EV充電)


@dataclass
class Load:
    name: str
    power_w: float
    priority: LoadPriority
    is_active: bool = True
    is_controllable: bool = True  # リレーで制御可能か
    relay_name: str | None = None
    daily_energy_wh: float = 0.0


@dataclass
class LoadBalancerStatus:
    total_load_w: float
    active_loads: list[dict]
    shed_loads: list[dict]
    available_power_w: float
    headroom_w: float
    timestamp: datetime = field(default_factory=datetime.now)


class LoadBalancer:
    """優先度ベース負荷分散"""

    def __init__(self, loads_config: dict):
        self.loads: list[Load] = []
        self._parse_config(loads_config)

    def _parse_config(self, config: dict):
        """設定から負荷一覧を構築"""
        priority_map = {
            "critical": LoadPriority.CRITICAL,
            "high": LoadPriority.HIGH,
            "medium": LoadPriority.MEDIUM,
            "low": LoadPriority.LOW,
        }
        priority_levels = config.get("priority_levels", {})
        for level_name, devices in priority_levels.items():
            priority = priority_map.get(level_name, LoadPriority.MEDIUM)
            for device in devices:
                self.loads.append(Load(
                    name=device["name"],
                    power_w=device["power_w"],
                    priority=priority,
                    is_controllable=priority != LoadPriority.CRITICAL,
                ))

    def balance(self, available_power_w: float, battery_soc: float) -> LoadBalancerStatus:
        """利用可能電力に基づいて負荷を配分 (ローカル判定、元Loadオブジェクトを変異させない)"""
        # 優先度でソート (CRITICAL=0が先)
        sorted_loads = sorted(self.loads, key=lambda l: l.priority)

        active_loads = []
        shed_loads = []
        remaining_power = available_power_w

        for load in sorted_loads:
            # バッテリーSOCに応じた制限
            min_soc = self._min_soc_for_priority(load.priority)
            if battery_soc < min_soc:
                shed_loads.append({"name": load.name, "power_w": load.power_w,
                                   "priority": load.priority.name, "reason": "SOC不足"})
                continue

            if remaining_power >= load.power_w:
                remaining_power -= load.power_w
                active_loads.append({"name": load.name, "power_w": load.power_w,
                                     "priority": load.priority.name})
            else:
                shed_loads.append({"name": load.name, "power_w": load.power_w,
                                   "priority": load.priority.name, "reason": "電力不足"})

        total_active = sum(l["power_w"] for l in active_loads)

        return LoadBalancerStatus(
            total_load_w=round(total_active, 1),
            active_loads=active_loads,
            shed_loads=shed_loads,
            available_power_w=round(available_power_w, 1),
            headroom_w=round(remaining_power, 1),
        )

    def _min_soc_for_priority(self, priority: LoadPriority) -> float:
        """優先度に応じた最低SOC閾値"""
        thresholds = {
            LoadPriority.CRITICAL: 5,    # ほぼ常時ON
            LoadPriority.HIGH: 20,
            LoadPriority.MEDIUM: 40,
            LoadPriority.LOW: 60,
        }
        return thresholds.get(priority, 50)

    def get_total_load(self) -> float:
        return sum(l.power_w for l in self.loads if l.is_active)

    def get_critical_load(self) -> float:
        return sum(l.power_w for l in self.loads if l.priority == LoadPriority.CRITICAL)
