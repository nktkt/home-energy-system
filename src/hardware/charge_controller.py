"""
MPPT充電コントローラ制御モジュール
太陽光パネルの最大電力点追従制御
"""

from dataclasses import dataclass, field
from datetime import datetime

from src.hardware.battery import BatteryManager
from src.hardware.solar_panel import SolarArray


@dataclass
class ChargeControllerStatus:
    input_voltage: float      # 太陽光側電圧 (V)
    input_current: float      # 太陽光側電流 (A)
    input_power: float        # 太陽光側電力 (W)
    output_voltage: float     # バッテリー側電圧 (V)
    output_current: float     # バッテリー側電流 (A)
    output_power: float       # バッテリー側電力 (W)
    efficiency: float         # 変換効率 (%)
    mppt_voltage: float       # 追従中のMPPT電圧 (V)
    charge_stage: str         # "bulk", "absorption", "float", "off"
    timestamp: datetime = field(default_factory=datetime.now)


class MPPTChargeController:
    """MPPT充電コントローラ"""

    def __init__(self, config: dict, solar_array: SolarArray,
                 battery: BatteryManager, simulation: bool = True):
        self.config = config
        self.solar_array = solar_array
        self.battery = battery
        self.simulation = simulation

        self.max_input_voltage = config.get("max_input_voltage", 100.0)
        self.max_charge_current = config.get("max_charge_current", 30.0)
        self.efficiency = config.get("efficiency", 0.97)

        self._enabled = True
        self._mppt_voltage = 0.0
        self._charge_stage = "off"

        # MPPT追従用 (Perturb & Observe)
        self._last_power = 0.0
        self._last_voltage = 0.0
        self._perturb_step = 0.5  # V

    async def update(self) -> ChargeControllerStatus:
        """充電コントローラの状態を更新"""
        if not self._enabled:
            return self._off_status()

        # 太陽光側読み取り
        panels = await self.solar_array.read_all()
        total_input_power = sum(p.power for p in panels)
        avg_input_voltage = sum(p.voltage for p in panels) / len(panels) if panels else 0

        # MPPT追従
        self._mppt_track(avg_input_voltage, total_input_power)

        # バッテリー状態確認
        bat_status = await self.battery.read_status()

        # 充電ステージ判定
        self._charge_stage = self._determine_charge_stage(bat_status.soc, bat_status.voltage)

        # 出力計算
        output_power = total_input_power * self.efficiency
        output_voltage = bat_status.voltage
        output_current = output_power / output_voltage if output_voltage > 0 else 0

        # 電流制限
        output_current = min(output_current, self.max_charge_current)
        if not self.battery.can_charge():
            output_current = 0
            output_power = 0
            self._charge_stage = "off"

        output_power = output_voltage * output_current

        actual_efficiency = (output_power / total_input_power * 100) if total_input_power > 0 else 0

        return ChargeControllerStatus(
            input_voltage=round(avg_input_voltage, 2),
            input_current=round(total_input_power / avg_input_voltage, 2) if avg_input_voltage > 0 else 0,
            input_power=round(total_input_power, 1),
            output_voltage=round(output_voltage, 2),
            output_current=round(output_current, 2),
            output_power=round(output_power, 1),
            efficiency=round(actual_efficiency, 1),
            mppt_voltage=round(self._mppt_voltage, 2),
            charge_stage=self._charge_stage,
            timestamp=datetime.now(),
        )

    def _mppt_track(self, voltage: float, power: float):
        """Perturb & Observe MPPT アルゴリズム"""
        if power <= 0:
            self._mppt_voltage = voltage
            self._last_power = power
            self._last_voltage = voltage
            return

        dp = power - self._last_power
        dv = voltage - self._last_voltage

        if dp > 0:
            if dv > 0:
                self._mppt_voltage = voltage + self._perturb_step
            else:
                self._mppt_voltage = voltage - self._perturb_step
        else:
            if dv > 0:
                self._mppt_voltage = voltage - self._perturb_step
            else:
                self._mppt_voltage = voltage + self._perturb_step

        self._mppt_voltage = max(0, min(self.max_input_voltage, self._mppt_voltage))
        self._last_power = power
        self._last_voltage = voltage

    def _determine_charge_stage(self, soc: float, voltage: float) -> str:
        """充電ステージ判定: bulk -> absorption -> float"""
        if soc < 80:
            return "bulk"        # 定電流充電
        elif soc < 95:
            return "absorption"  # 定電圧充電
        elif soc >= 95:
            return "float"       # フロート充電
        return "off"

    def _off_status(self) -> ChargeControllerStatus:
        return ChargeControllerStatus(
            input_voltage=0, input_current=0, input_power=0,
            output_voltage=0, output_current=0, output_power=0,
            efficiency=0, mppt_voltage=0, charge_stage="off",
        )

    def enable(self):
        self._enabled = True

    def disable(self):
        self._enabled = False
        self._charge_stage = "off"
