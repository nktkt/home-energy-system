"""
インバーター制御モジュール
DC->AC変換、家庭用100V出力管理
"""

from dataclasses import dataclass, field
from datetime import datetime

from src.hardware.battery import BatteryManager


@dataclass
class InverterStatus:
    input_voltage_dc: float     # DC入力電圧 (V)
    input_current_dc: float     # DC入力電流 (A)
    input_power_dc: float       # DC入力電力 (W)
    output_voltage_ac: float    # AC出力電圧 (V)
    output_frequency: float     # AC出力周波数 (Hz)
    output_power_ac: float      # AC出力電力 (W)
    load_percentage: float      # 負荷率 (%)
    efficiency: float           # 変換効率 (%)
    temperature: float          # インバーター温度 (℃)
    is_running: bool
    status: str                 # "running", "standby", "overload", "fault"
    timestamp: datetime = field(default_factory=datetime.now)


class Inverter:
    """DC-ACインバーター"""

    def __init__(self, config: dict, battery: BatteryManager, simulation: bool = True):
        self.config = config
        self.battery = battery
        self.simulation = simulation

        self.rated_power_w = config.get("rated_power_w", 2000)
        self.max_power_w = config.get("max_power_w", 2500)
        self.output_voltage = config.get("output_voltage", 100)
        self.output_frequency = config.get("output_frequency", 50)
        self.base_efficiency = config.get("efficiency", 0.93)

        self._is_running = False
        self._current_load_w = 0.0
        self._temperature = 35.0

    async def get_status(self) -> InverterStatus:
        bat_status = await self.battery.read_status()

        if not self._is_running:
            return InverterStatus(
                input_voltage_dc=bat_status.voltage,
                input_current_dc=0, input_power_dc=0,
                output_voltage_ac=0, output_frequency=0,
                output_power_ac=0, load_percentage=0,
                efficiency=0, temperature=self._temperature,
                is_running=False, status="standby",
            )

        load_pct = (self._current_load_w / self.rated_power_w) * 100 if self.rated_power_w > 0 else 0

        # 効率は負荷率により変動 (低負荷・高負荷時に低下)
        efficiency = self._calculate_efficiency(load_pct)

        input_power_dc = self._current_load_w / efficiency if efficiency > 0 else 0
        input_current_dc = input_power_dc / bat_status.voltage if bat_status.voltage > 0 else 0

        # 温度モデル (熱慣性: 目標温度に指数的に接近)
        target_temp = 35 + (load_pct / 100) * 25
        alpha = 0.1  # 熱時定数 (小さいほど遅い追従)
        self._temperature += alpha * (target_temp - self._temperature)

        status = self._determine_status(load_pct)

        return InverterStatus(
            input_voltage_dc=round(bat_status.voltage, 2),
            input_current_dc=round(input_current_dc, 2),
            input_power_dc=round(input_power_dc, 1),
            output_voltage_ac=self.output_voltage,
            output_frequency=self.output_frequency,
            output_power_ac=round(self._current_load_w, 1),
            load_percentage=round(load_pct, 1),
            efficiency=round(efficiency * 100, 1),
            temperature=round(self._temperature, 1),
            is_running=self._is_running,
            status=status,
        )

    def _calculate_efficiency(self, load_pct: float) -> float:
        """負荷率に応じた効率計算"""
        if load_pct <= 0:
            return 0
        # ピーク効率は50-70%負荷付近
        base = self.base_efficiency
        if load_pct < 10:
            return base * 0.7
        elif load_pct < 30:
            return base * 0.85
        elif load_pct < 70:
            return base * 1.0
        elif load_pct < 90:
            return base * 0.95
        else:
            return base * 0.9

    def _determine_status(self, load_pct: float) -> str:
        if load_pct > 110:
            return "overload"
        if self._temperature > 70:
            return "fault"
        return "running"

    async def start(self):
        """インバーター起動"""
        if self.battery.can_discharge():
            self._is_running = True

    async def stop(self):
        """インバーター停止"""
        self._is_running = False
        self._current_load_w = 0.0

    def set_load(self, power_w: float):
        """現在の負荷を設定"""
        self._current_load_w = max(0, power_w)

    @property
    def available_power(self) -> float:
        """利用可能な残り電力 (W)"""
        if not self._is_running:
            return 0
        return max(0, self.rated_power_w - self._current_load_w)
