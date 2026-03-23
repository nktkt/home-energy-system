"""
エネルギーマネージャ
システム全体のエネルギーフローを統括制御
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime

from src.hardware.solar_panel import SolarArray
from src.hardware.battery import BatteryManager, BatteryStatus
from src.hardware.charge_controller import MPPTChargeController
from src.hardware.inverter import Inverter
from src.hardware.ev_charger import EVCharger
from src.control.safety import SafetyMonitor, SafetyAction

logger = logging.getLogger(__name__)


@dataclass
class SystemStatus:
    """システム全体のステータス"""
    solar_power_w: float
    solar_daily_wh: float
    battery_soc: float
    battery_power_w: float
    battery_status: str
    inverter_power_w: float
    inverter_load_pct: float
    ev_charging: bool
    ev_power_w: float
    grid_independent: bool      # オフグリッド状態か
    total_consumption_w: float
    surplus_power_w: float      # 余剰電力
    self_sufficiency_pct: float # 自給率
    co2_saved_kg: float         # CO2削減量(推定)
    timestamp: datetime = field(default_factory=datetime.now)


class EnergyManager:
    """中央エネルギー管理システム"""

    def __init__(self, solar_array: SolarArray, battery: BatteryManager,
                 charge_controller: MPPTChargeController, inverter: Inverter,
                 ev_charger: EVCharger, safety: SafetyMonitor,
                 config: dict | None = None):
        self.solar = solar_array
        self.battery = battery
        self.charge_controller = charge_controller
        self.inverter = inverter
        self.ev_charger = ev_charger
        self.safety = safety
        self.config = config or {}

        self._running = False
        self._co2_factor = 0.457  # kg-CO2/kWh (日本の電力排出係数)

        # 日次エネルギー積算 (自給率計算用)
        self._daily_solar_wh = 0.0
        self._daily_consumed_wh = 0.0
        self._last_update_time: float | None = None
        self._last_update_date: str | None = None

        # 状態キャッシュ
        self._last_status: SystemStatus | None = None

    async def start(self):
        """システム起動"""
        logger.info("エネルギー管理システム起動")
        self._running = True
        await self.inverter.start()

    async def stop(self):
        """システム停止"""
        logger.info("エネルギー管理システム停止")
        self._running = False
        await self.inverter.stop()

    async def update(self) -> SystemStatus:
        """メインループ: 全コンポーネントの状態更新と制御判断"""
        if not self._running:
            return self._offline_status()

        now = time.monotonic()
        today = datetime.now().strftime("%Y-%m-%d")

        # 日付変更でリセット
        if self._last_update_date != today:
            self._daily_solar_wh = 0.0
            self._daily_consumed_wh = 0.0
            self._last_update_date = today

        # 1. 全コンポーネントの状態取得 (read_allの結果を再利用)
        solar_panels = await self.solar.read_all()
        solar_total_power = sum(p.power for p in solar_panels)
        solar_daily_energy = sum(p.daily_energy_wh for p in solar_panels)

        cc_status = await self.charge_controller.update()
        bat_status = await self.battery.read_status()
        inv_status = await self.inverter.get_status()
        ev_status = await self.ev_charger.update()

        # 2. 安全チェック
        safety_actions = await self.safety.check(bat_status, inv_status)
        await self._execute_safety_actions(safety_actions)

        # 3. エネルギーフロー最適化
        total_consumption = inv_status.output_power_ac + ev_status.power_w
        surplus = solar_total_power - total_consumption

        # 余剰電力でEV充電量を動的調整
        if surplus > 500 and ev_status.is_connected:
            self.ev_charger.set_power_limit(min(surplus * 0.8, self.ev_charger.max_power_w))
        elif surplus < 100 and ev_status.is_charging:
            self.ev_charger.set_power_limit(0)

        # 負荷制御: バッテリーSOC低下時は低優先負荷を切断
        # 修正: soc < 10 をまず判定 (厳しい条件が先)
        if bat_status.soc < 10:
            await self._shed_loads(priority_threshold="high")
        elif bat_status.soc < 20:
            await self._shed_loads(priority_threshold="medium")

        # 4. 日次エネルギー積算 (自給率はエネルギー量ベースで計算)
        if self._last_update_time is not None:
            dt_hours = (now - self._last_update_time) / 3600
            self._daily_solar_wh += solar_total_power * dt_hours
            self._daily_consumed_wh += total_consumption * dt_hours
        self._last_update_time = now

        # 自給率 = 当日太陽光発電量 / 当日消費量 (エネルギー量ベース)
        if self._daily_consumed_wh > 0:
            self_sufficiency = self._daily_solar_wh / self._daily_consumed_wh * 100
        else:
            self_sufficiency = 100.0

        # CO2削減量
        co2_saved = solar_daily_energy / 1000 * self._co2_factor

        status = SystemStatus(
            solar_power_w=round(solar_total_power, 1),
            solar_daily_wh=round(solar_daily_energy, 1),
            battery_soc=bat_status.soc,
            battery_power_w=bat_status.power,
            battery_status=bat_status.status,
            inverter_power_w=inv_status.output_power_ac,
            inverter_load_pct=inv_status.load_percentage,
            ev_charging=ev_status.is_charging,
            ev_power_w=ev_status.power_w,
            grid_independent=True,  # オフグリッドシステム
            total_consumption_w=round(total_consumption, 1),
            surplus_power_w=round(max(0, surplus), 1),
            self_sufficiency_pct=round(min(100, self_sufficiency), 1),
            co2_saved_kg=round(co2_saved, 3),
        )

        self._last_status = status
        return status

    async def _execute_safety_actions(self, actions: list[SafetyAction]):
        """安全アクションの実行"""
        for action in actions:
            if action == SafetyAction.DISCONNECT_SOLAR:
                self.charge_controller.disable()
                logger.warning("安全制御: 太陽光パネル切断")
            elif action == SafetyAction.DISCONNECT_BATTERY:
                await self.inverter.stop()
                logger.warning("安全制御: バッテリー切断")
            elif action == SafetyAction.STOP_EV_CHARGING:
                self.ev_charger.set_power_limit(0)
                logger.warning("安全制御: EV充電停止")
            elif action == SafetyAction.EMERGENCY_SHUTDOWN:
                await self.stop()
                logger.critical("緊急停止実行")

    async def _shed_loads(self, priority_threshold: str):
        """負荷制限 (低優先負荷を段階的に切断)"""
        logger.warning(f"負荷制限実行: 閾値={priority_threshold}")
        if priority_threshold == "high":
            self.inverter.set_load(230)  # critical負荷のみ
        elif priority_threshold == "medium":
            self.inverter.set_load(530)  # critical + high負荷

    def _offline_status(self) -> SystemStatus:
        return SystemStatus(
            solar_power_w=0, solar_daily_wh=0, battery_soc=0, battery_power_w=0,
            battery_status="offline", inverter_power_w=0, inverter_load_pct=0,
            ev_charging=False, ev_power_w=0, grid_independent=False,
            total_consumption_w=0, surplus_power_w=0, self_sufficiency_pct=0,
            co2_saved_kg=0,
        )

    @property
    def last_status(self) -> SystemStatus | None:
        return self._last_status
