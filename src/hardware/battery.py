"""
バッテリー管理モジュール (BMS)
中古リチウムイオン電池パックの充放電制御・SOC推定・安全管理
"""

import math
import time
from dataclasses import dataclass, field
from datetime import datetime

from src.hardware.sensors import INA219Sensor, MCP3008ADC


@dataclass
class BatteryStatus:
    voltage: float           # V
    current: float           # A (正=充電, 負=放電)
    power: float             # W
    soc: float               # State of Charge (%)
    soh: float               # State of Health (%)
    temperature: float       # ℃
    is_charging: bool
    is_discharging: bool
    cycles: int
    remaining_capacity_wh: float
    total_capacity_wh: float
    charge_energy_today_wh: float
    discharge_energy_today_wh: float
    status: str              # "charging", "discharging", "idle", "fault", "protection"
    timestamp: datetime = field(default_factory=datetime.now)


class BatteryManager:
    """バッテリー管理システム"""

    def __init__(self, config: dict, sensor: INA219Sensor,
                 adc: MCP3008ADC | None = None, temp_channel: int = 0,
                 simulation: bool = True):
        self.config = config
        self.sensor = sensor
        self.adc = adc
        self.temp_channel = temp_channel
        self.simulation = simulation

        # バッテリーパラメータ
        self.voltage_nominal = config.get("voltage_nominal", 51.8)
        self.voltage_min = config.get("voltage_min", 42.0)
        self.voltage_max = config.get("voltage_max", 58.8)
        self.total_capacity_wh = config.get("total_capacity_kwh", 2.22) * 1000
        self.soc_min = config.get("soc_min", 10)
        self.soc_max = config.get("soc_max", 95)
        self.charge_current_max = config.get("charge_current_max", 10.0)
        self.discharge_current_max = config.get("discharge_current_max", 20.0)
        self.temp_min = config.get("temperature_min", 0)
        self.temp_max = config.get("temperature_max", 45)

        # 内部状態
        self._soc = 50.0
        self._soh = 95.0
        self._cycles = 0
        self._temperature = 25.0
        self._charge_energy_today = 0.0
        self._discharge_energy_today = 0.0
        self._last_reading_time: datetime | None = None
        self._last_power = 0.0
        self._coulomb_count_ah = 0.0
        self._is_charging = False
        self._is_discharging = False

        # シミュレーション用
        self._sim_soc = 50.0

    async def read_status(self) -> BatteryStatus:
        reading = await self.sensor.read()

        # 温度読み取り
        temperature = self._temperature
        if self.adc:
            adc_reading = await self.adc.read_channel(self.temp_channel)
            # サーミスタ変換 (簡易): 電圧 -> 温度
            temperature = (adc_reading.voltage / 3.3) * 80 - 10
        elif self.simulation:
            temperature = 25 + (self._sim_soc - 50) * 0.1  # SOCに応じた発熱模擬

        self._temperature = round(temperature, 1)

        # 充放電判定・SOC更新
        current = reading.current
        power = reading.power
        now = datetime.now()

        if self.simulation:
            self._update_simulation(now)
            voltage = self.voltage_min + (self.voltage_max - self.voltage_min) * (self._sim_soc / 100)
            soc = self._sim_soc
            is_charging = self._is_charging
            is_discharging = self._is_discharging
            current = self._sim_current()
            power = voltage * abs(current)
        else:
            voltage = reading.voltage
            is_charging = current > 0.1
            is_discharging = current < -0.1
            soc = self._estimate_soc(voltage, current)
            self._is_charging = is_charging
            self._is_discharging = is_discharging

        # エネルギー積算
        if self._last_reading_time and self._last_reading_time.date() == now.date():
            dt_hours = (now - self._last_reading_time).total_seconds() / 3600
            avg_power = (self._last_power + power) / 2
            if is_charging:
                self._charge_energy_today += avg_power * dt_hours
            elif is_discharging:
                self._discharge_energy_today += avg_power * dt_hours
        elif self._last_reading_time and self._last_reading_time.date() != now.date():
            self._charge_energy_today = 0.0
            self._discharge_energy_today = 0.0

        self._last_reading_time = now
        self._last_power = power

        # ステータス判定
        status = self._determine_status(soc, temperature, is_charging, is_discharging)

        return BatteryStatus(
            voltage=round(voltage, 2),
            current=round(current, 3),
            power=round(power, 1),
            soc=round(soc, 1),
            soh=self._soh,
            temperature=self._temperature,
            is_charging=is_charging,
            is_discharging=is_discharging,
            cycles=self._cycles,
            remaining_capacity_wh=round(self.total_capacity_wh * soc / 100, 1),
            total_capacity_wh=round(self.total_capacity_wh * self._soh / 100, 1),
            charge_energy_today_wh=round(self._charge_energy_today, 1),
            discharge_energy_today_wh=round(self._discharge_energy_today, 1),
            status=status,
            timestamp=now,
        )

    def _estimate_soc(self, voltage: float, current: float) -> float:
        """電圧ベースSOC推定 (OCV-SOCカーブ近似)"""
        v_range = self.voltage_max - self.voltage_min
        if v_range <= 0:
            return 50.0
        # 非線形補正 (リチウムイオンOCV特性の簡易近似)
        v_normalized = (voltage - self.voltage_min) / v_range
        v_normalized = max(0, min(1, v_normalized))
        soc = 100 * (0.1 + 0.8 * v_normalized + 0.1 * v_normalized ** 3)
        return max(0, min(100, soc))

    def _update_simulation(self, now: datetime):
        """シミュレーション用SOC更新"""
        hour = now.hour
        # 昼間は充電、夜間は放電
        if 6 <= hour <= 18:
            solar_factor = math.sin(math.pi * (hour - 6) / 12)
            charge_rate = solar_factor * 0.05  # SOC%/tick
            self._sim_soc = min(self.soc_max, self._sim_soc + charge_rate)
            self._is_charging = True
            self._is_discharging = False
        else:
            discharge_rate = 0.02  # SOC%/tick
            self._sim_soc = max(self.soc_min, self._sim_soc - discharge_rate)
            self._is_charging = False
            self._is_discharging = True

    def _sim_current(self) -> float:
        if self._is_charging:
            return round(self.charge_current_max * 0.3, 2)
        elif self._is_discharging:
            return round(-self.discharge_current_max * 0.15, 2)
        return 0.0

    def _determine_status(self, soc: float, temp: float,
                          charging: bool, discharging: bool) -> str:
        if temp > self.temp_max or temp < self.temp_min:
            return "protection"
        if soc <= self.soc_min and not charging:
            return "protection"
        if soc >= self.soc_max and charging:
            return "protection"
        if charging:
            return "charging"
        if discharging:
            return "discharging"
        return "idle"

    def can_charge(self) -> bool:
        return (self._sim_soc if self.simulation else self._soc) < self.soc_max \
            and self._temperature < self.temp_max \
            and self._temperature > self.temp_min

    def can_discharge(self) -> bool:
        return (self._sim_soc if self.simulation else self._soc) > self.soc_min \
            and self._temperature < self.temp_max \
            and self._temperature > self.temp_min

    @property
    def current_soc(self) -> float:
        return self._sim_soc if self.simulation else self._soc
