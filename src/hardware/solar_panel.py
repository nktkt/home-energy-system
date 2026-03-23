"""
太陽光パネル監視モジュール
パネルごとの発電量を測定・管理
"""

import asyncio
import math
from dataclasses import dataclass, field
from datetime import datetime

from src.hardware.sensors import INA219Sensor, MCP3008ADC


@dataclass
class SolarPanelStatus:
    panel_id: str
    name: str
    voltage: float          # V
    current: float          # A
    power: float            # W
    irradiance: float       # W/m² (推定)
    efficiency: float       # %
    daily_energy_wh: float  # Wh (当日累計)
    status: str             # "generating", "idle", "fault"
    timestamp: datetime = field(default_factory=datetime.now)


class SolarPanel:
    """太陽光パネル1枚分の監視"""

    def __init__(self, panel_id: str, name: str, rated_power_w: float,
                 voltage_max: float, current_max: float,
                 sensor: INA219Sensor, adc: MCP3008ADC | None = None,
                 irradiance_channel: int = 2):
        self.panel_id = panel_id
        self.name = name
        self.rated_power_w = rated_power_w
        self.voltage_max = voltage_max
        self.current_max = current_max
        self.sensor = sensor
        self.adc = adc
        self.irradiance_channel = irradiance_channel

        self._daily_energy_wh = 0.0
        self._last_reading_time: datetime | None = None
        self._last_power = 0.0

    async def read_status(self) -> SolarPanelStatus:
        reading = await self.sensor.read()

        irradiance = 0.0
        if self.adc:
            adc_reading = await self.adc.read_channel(self.irradiance_channel)
            irradiance = adc_reading.voltage / 3.3 * 1200  # 簡易変換: 0-3.3V -> 0-1200 W/m²

        # 当日エネルギー積算
        now = datetime.now()
        if self._last_reading_time and self._last_reading_time.date() == now.date():
            dt_hours = (now - self._last_reading_time).total_seconds() / 3600
            avg_power = (self._last_power + reading.power) / 2
            self._daily_energy_wh += avg_power * dt_hours
        elif self._last_reading_time and self._last_reading_time.date() != now.date():
            self._daily_energy_wh = 0.0  # 日付変更でリセット

        self._last_reading_time = now
        self._last_power = reading.power

        # 効率計算
        efficiency = 0.0
        if irradiance > 0 and self.rated_power_w > 0:
            efficiency = min(100, (reading.power / self.rated_power_w) * 100)

        # ステータス判定
        if reading.power > 5:
            status = "generating"
        elif reading.voltage > 10:
            status = "idle"
        else:
            status = "fault"

        return SolarPanelStatus(
            panel_id=self.panel_id,
            name=self.name,
            voltage=reading.voltage,
            current=reading.current,
            power=reading.power,
            irradiance=round(irradiance, 1),
            efficiency=round(efficiency, 1),
            daily_energy_wh=round(self._daily_energy_wh, 1),
            status=status,
            timestamp=now,
        )

    def reset_daily_energy(self):
        self._daily_energy_wh = 0.0


class SolarArray:
    """太陽光パネルアレイ（複数パネル統合管理）"""

    def __init__(self):
        self.panels: list[SolarPanel] = []
        self._cached_statuses: list[SolarPanelStatus] = []

    def add_panel(self, panel: SolarPanel):
        self.panels.append(panel)

    async def read_all(self) -> list[SolarPanelStatus]:
        """全パネルを並列読み取り"""
        if not self.panels:
            return []
        self._cached_statuses = await asyncio.gather(
            *[panel.read_status() for panel in self.panels]
        )
        return list(self._cached_statuses)

    async def get_total_power(self) -> float:
        """キャッシュがあればそれを使い、なければ再読み取り"""
        if not self._cached_statuses:
            await self.read_all()
        return round(sum(s.power for s in self._cached_statuses), 1)

    async def get_total_daily_energy(self) -> float:
        if not self._cached_statuses:
            await self.read_all()
        return round(sum(s.daily_energy_wh for s in self._cached_statuses), 1)

    @property
    def total_rated_power(self) -> float:
        return sum(p.rated_power_w for p in self.panels)
