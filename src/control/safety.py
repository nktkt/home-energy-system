"""
安全監視モジュール
過電圧/過電流/過温度の検出と緊急停止制御
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum, auto

logger = logging.getLogger(__name__)


class SafetyAction(Enum):
    NONE = auto()
    DISCONNECT_SOLAR = auto()
    DISCONNECT_BATTERY = auto()
    STOP_EV_CHARGING = auto()
    REDUCE_LOAD = auto()
    EMERGENCY_SHUTDOWN = auto()


class AlertLevel(Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"
    EMERGENCY = "emergency"


@dataclass
class SafetyAlert:
    level: AlertLevel
    message: str
    action: SafetyAction
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass
class SafetyStatus:
    is_safe: bool
    alerts: list[SafetyAlert]
    emergency_shutdown: bool
    timestamp: datetime = field(default_factory=datetime.now)


class SafetyMonitor:
    """安全監視システム"""

    def __init__(self, config: dict):
        self.config = config
        self.over_voltage = config.get("over_voltage_threshold", 60.0)
        self.under_voltage = config.get("under_voltage_threshold", 40.0)
        self.over_current = config.get("over_current_threshold", 25.0)
        self.over_temperature = config.get("over_temperature_threshold", 50.0)
        self.emergency_soc = config.get("emergency_shutdown_soc", 5)

        self._alerts: list[SafetyAlert] = []
        self._emergency_shutdown = False
        self._alert_history: list[SafetyAlert] = []

    async def check(self, battery_status, inverter_status) -> list[SafetyAction]:
        """全安全チェックを実行"""
        self._alerts = []
        actions = []

        try:
            bat_voltage = getattr(battery_status, "voltage", 0)
            bat_current = getattr(battery_status, "current", 0)
            bat_soc = getattr(battery_status, "soc", 50)
            bat_temp = getattr(battery_status, "temperature", 25)
            inv_load = getattr(inverter_status, "load_percentage", 0)
            inv_temp = getattr(inverter_status, "temperature", 25)
        except Exception as e:
            logger.error(f"安全チェック: ステータス読み取りエラー: {e}")
            return [SafetyAction.EMERGENCY_SHUTDOWN]

        # 1. 過電圧チェック
        if bat_voltage > self.over_voltage:
            alert = SafetyAlert(
                level=AlertLevel.CRITICAL,
                message=f"過電圧検出: {bat_voltage}V > {self.over_voltage}V",
                action=SafetyAction.DISCONNECT_SOLAR,
            )
            self._alerts.append(alert)
            actions.append(SafetyAction.DISCONNECT_SOLAR)
            logger.critical(alert.message)

        # 2. 低電圧チェック
        if bat_voltage < self.under_voltage:
            alert = SafetyAlert(
                level=AlertLevel.CRITICAL,
                message=f"低電圧検出: {bat_voltage}V < {self.under_voltage}V",
                action=SafetyAction.DISCONNECT_BATTERY,
            )
            self._alerts.append(alert)
            actions.append(SafetyAction.DISCONNECT_BATTERY)
            logger.critical(alert.message)

        # 3. 過電流チェック
        if abs(bat_current) > self.over_current:
            alert = SafetyAlert(
                level=AlertLevel.CRITICAL,
                message=f"過電流検出: {abs(bat_current)}A > {self.over_current}A",
                action=SafetyAction.EMERGENCY_SHUTDOWN,
            )
            self._alerts.append(alert)
            actions.append(SafetyAction.EMERGENCY_SHUTDOWN)
            logger.critical(alert.message)

        # 4. 過温度チェック
        if bat_temp > self.over_temperature:
            alert = SafetyAlert(
                level=AlertLevel.EMERGENCY,
                message=f"過温度検出: {bat_temp}℃ > {self.over_temperature}℃",
                action=SafetyAction.EMERGENCY_SHUTDOWN,
            )
            self._alerts.append(alert)
            actions.append(SafetyAction.EMERGENCY_SHUTDOWN)
            logger.critical(alert.message)

        # 5. インバーター過負荷チェック
        if inv_load > 100:
            alert = SafetyAlert(
                level=AlertLevel.WARNING,
                message=f"インバーター過負荷: {inv_load}%",
                action=SafetyAction.REDUCE_LOAD,
            )
            self._alerts.append(alert)
            actions.append(SafetyAction.REDUCE_LOAD)
            logger.warning(alert.message)

        # 6. インバーター温度チェック
        if inv_temp > 65:
            alert = SafetyAlert(
                level=AlertLevel.WARNING,
                message=f"インバーター高温: {inv_temp}℃",
                action=SafetyAction.REDUCE_LOAD,
            )
            self._alerts.append(alert)
            actions.append(SafetyAction.REDUCE_LOAD)

        # 7. 緊急SOCチェック
        if bat_soc <= self.emergency_soc:
            alert = SafetyAlert(
                level=AlertLevel.EMERGENCY,
                message=f"緊急SOC: {bat_soc}% <= {self.emergency_soc}%",
                action=SafetyAction.EMERGENCY_SHUTDOWN,
            )
            self._alerts.append(alert)
            actions.append(SafetyAction.EMERGENCY_SHUTDOWN)
            self._emergency_shutdown = True
            logger.critical(alert.message)

        # アラート履歴に追加
        self._alert_history.extend(self._alerts)
        # 履歴は直近1000件まで保持
        if len(self._alert_history) > 1000:
            self._alert_history = self._alert_history[-1000:]

        return actions

    def get_status(self) -> SafetyStatus:
        return SafetyStatus(
            is_safe=len(self._alerts) == 0,
            alerts=list(self._alerts),
            emergency_shutdown=self._emergency_shutdown,
        )

    def get_alert_history(self, limit: int = 50) -> list[SafetyAlert]:
        return self._alert_history[-limit:]

    def reset_emergency(self):
        """緊急停止をリセット (手動復帰)"""
        self._emergency_shutdown = False
        logger.info("緊急停止リセット")
