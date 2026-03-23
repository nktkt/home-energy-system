"""
EV充電コントローラモジュール
余剰電力を使ったEV充電制御
"""

from dataclasses import dataclass, field
from datetime import datetime

from src.hardware.battery import BatteryManager
from src.hardware.sensors import GPIOController


@dataclass
class EVChargerStatus:
    is_connected: bool       # EVが接続されているか
    is_charging: bool        # 充電中か
    power_w: float           # 現在の充電電力 (W)
    energy_delivered_wh: float  # 当日供給エネルギー (Wh)
    session_energy_wh: float    # セッション供給エネルギー (Wh)
    battery_soc_ok: bool     # 家庭バッテリーSOC十分か
    in_schedule: bool        # スケジュール時間内か
    status: str              # "charging", "waiting", "idle", "disabled"
    timestamp: datetime = field(default_factory=datetime.now)


class EVCharger:
    """EV充電コントローラ"""

    def __init__(self, config: dict, battery: BatteryManager,
                 gpio: GPIOController, relay_name: str = "ev_charger_enable",
                 simulation: bool = True):
        self.config = config
        self.battery = battery
        self.gpio = gpio
        self.relay_name = relay_name
        self.simulation = simulation

        self.enabled = config.get("enabled", True)
        self.max_power_w = config.get("max_power_w", 3000)
        self.min_battery_soc = config.get("min_battery_soc", 50)
        self.schedule_start = config.get("schedule", {}).get("start_hour", 11)
        self.schedule_end = config.get("schedule", {}).get("end_hour", 15)

        self._is_connected = False  # シミュレーションでは常にtrue
        self._is_charging = False
        self._current_power = 0.0
        self._energy_delivered_today = 0.0
        self._session_energy = 0.0
        self._last_update: datetime | None = None

        if simulation:
            self._is_connected = True

    async def update(self) -> EVChargerStatus:
        """充電状態を更新"""
        now = datetime.now()
        in_schedule = self.schedule_start <= now.hour < self.schedule_end
        battery_soc_ok = self.battery.current_soc >= self.min_battery_soc

        should_charge = (
            self.enabled
            and self._is_connected
            and in_schedule
            and battery_soc_ok
            and self.battery.can_discharge()
        )

        if should_charge and not self._is_charging:
            await self._start_charging()
        elif not should_charge and self._is_charging:
            await self._stop_charging()

        # エネルギー積算
        if self._is_charging and self._last_update:
            if self._last_update.date() == now.date():
                dt_hours = (now - self._last_update).total_seconds() / 3600
                self._energy_delivered_today += self._current_power * dt_hours
                self._session_energy += self._current_power * dt_hours
            else:
                self._energy_delivered_today = 0.0

        self._last_update = now

        if self._is_charging:
            status = "charging"
        elif self._is_connected and not should_charge:
            status = "waiting"
        elif not self.enabled:
            status = "disabled"
        else:
            status = "idle"

        return EVChargerStatus(
            is_connected=self._is_connected,
            is_charging=self._is_charging,
            power_w=round(self._current_power, 1),
            energy_delivered_wh=round(self._energy_delivered_today, 1),
            session_energy_wh=round(self._session_energy, 1),
            battery_soc_ok=battery_soc_ok,
            in_schedule=in_schedule,
            status=status,
            timestamp=now,
        )

    async def _start_charging(self):
        self._is_charging = True
        self._current_power = self.max_power_w
        await self.gpio.set_relay(self.relay_name, True)

    async def _stop_charging(self):
        self._is_charging = False
        self._current_power = 0.0
        self._session_energy = 0.0
        await self.gpio.set_relay(self.relay_name, False)

    def set_power_limit(self, power_w: float):
        """充電電力制限 (余剰電力に応じて動的調整)"""
        self._current_power = min(power_w, self.max_power_w)

    def connect_ev(self):
        self._is_connected = True
        self._session_energy = 0.0

    def disconnect_ev(self):
        self._is_connected = False
        self._is_charging = False
        self._current_power = 0.0
