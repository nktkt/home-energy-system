"""
REST API エンドポイント
"""

import logging
from dataclasses import asdict
from datetime import datetime
from enum import Enum

from fastapi import APIRouter, HTTPException, Query

logger = logging.getLogger(__name__)


class InverterAction(str, Enum):
    start = "start"
    stop = "stop"


class EVAction(str, Enum):
    enable = "enable"
    disable = "disable"


def create_api_router(energy_manager, storage, analyzer, scheduler, load_balancer, safety):
    router = APIRouter()

    # --- リアルタイムステータス ---

    @router.get("/status")
    async def get_system_status():
        """システム全体のリアルタイムステータス"""
        try:
            status = energy_manager.last_status
            if status is None:
                status = await energy_manager.update()
            return asdict(status)
        except Exception as e:
            logger.error(f"ステータス取得エラー: {e}")
            raise HTTPException(status_code=503, detail="システムステータス取得不可")

    @router.get("/solar")
    async def get_solar_status():
        """太陽光パネルステータス (キャッシュ済みデータ使用)"""
        try:
            status = energy_manager.last_status
            if status is None:
                status = await energy_manager.update()
            return {
                "total_power_w": status.solar_power_w,
                "daily_energy_wh": status.solar_daily_wh,
            }
        except Exception as e:
            logger.error(f"太陽光ステータス取得エラー: {e}")
            raise HTTPException(status_code=503, detail="太陽光データ取得不可")

    @router.get("/battery")
    async def get_battery_status():
        """バッテリーステータス"""
        try:
            status = await energy_manager.battery.read_status()
            return asdict(status)
        except Exception as e:
            logger.error(f"バッテリーステータス取得エラー: {e}")
            raise HTTPException(status_code=503, detail="バッテリーデータ取得不可")

    @router.get("/inverter")
    async def get_inverter_status():
        """インバーターステータス"""
        try:
            status = await energy_manager.inverter.get_status()
            return asdict(status)
        except Exception as e:
            logger.error(f"インバーターステータス取得エラー: {e}")
            raise HTTPException(status_code=503, detail="インバーターデータ取得不可")

    @router.get("/ev")
    async def get_ev_status():
        """EV充電ステータス"""
        try:
            status = await energy_manager.ev_charger.update()
            return asdict(status)
        except Exception as e:
            logger.error(f"EVステータス取得エラー: {e}")
            raise HTTPException(status_code=503, detail="EVデータ取得不可")

    @router.get("/safety")
    async def get_safety_status():
        """安全状態"""
        status = safety.get_status()
        return {
            "is_safe": status.is_safe,
            "emergency_shutdown": status.emergency_shutdown,
            "alerts": [{"level": a.level.value, "message": a.message,
                        "action": a.action.name, "timestamp": a.timestamp.isoformat()}
                       for a in status.alerts],
        }

    # --- 負荷管理 ---

    @router.get("/loads")
    async def get_load_status():
        """負荷分散ステータス"""
        try:
            bat_status = await energy_manager.battery.read_status()
            inv = await energy_manager.inverter.get_status()
            result = load_balancer.balance(inv.input_power_dc, bat_status.soc)
            return asdict(result)
        except Exception as e:
            logger.error(f"負荷ステータス取得エラー: {e}")
            raise HTTPException(status_code=503, detail="負荷データ取得不可")

    # --- 履歴データ ---

    @router.get("/history/readings")
    async def get_readings(
        hours: int = Query(default=24, ge=1, le=168),
        limit: int = Query(default=500, ge=1, le=5000),
    ):
        """センサー読み取り履歴"""
        data = await storage.get_readings(hours=hours, limit=limit)
        return {"readings": data, "count": len(data)}

    @router.get("/history/hourly")
    async def get_hourly_data(date: str | None = None):
        """時間別集計データ"""
        if date is None:
            date = datetime.now().strftime("%Y-%m-%d")
        data = await storage.get_hourly_summary(date)
        return {"date": date, "hourly": data}

    @router.get("/history/daily")
    async def get_daily_data(days: int = Query(default=30, ge=1, le=365)):
        """日次集計データ"""
        data = await storage.get_daily_summaries(days)
        return {"days": days, "daily": data}

    @router.get("/history/alerts")
    async def get_alert_history(limit: int = Query(default=50, ge=1, le=500)):
        """アラート履歴"""
        data = await storage.get_alerts(limit)
        return {"alerts": data}

    # --- 分析 ---

    @router.get("/analysis/density")
    async def get_energy_density_report(days: int = Query(default=30, ge=1, le=365)):
        """エネルギー密度分析レポート"""
        report = await analyzer.generate_report(days)
        return asdict(report)

    @router.get("/analysis/hourly-pattern")
    async def get_hourly_pattern(days: int = Query(default=7, ge=1, le=90)):
        """時間帯別パターン分析"""
        data = await analyzer.get_hourly_pattern(days)
        return {"pattern": data}

    # --- スケジュール ---

    @router.get("/schedule")
    async def get_schedule():
        """24時間エネルギースケジュール"""
        try:
            bat_status = await energy_manager.battery.read_status()
            forecasts = await scheduler.fetch_weather_forecast()
            schedule = scheduler.generate_schedule(bat_status.soc, forecasts)
            current = scheduler.get_current_schedule()
            return {
                "schedule": [asdict(s) for s in schedule],
                "current": asdict(current) if current else None,
            }
        except Exception as e:
            logger.error(f"スケジュール取得エラー: {e}")
            raise HTTPException(status_code=503, detail="スケジュール取得不可")

    # --- 制御 (Enumでバリデーション) ---

    @router.post("/control/inverter/{action}")
    async def control_inverter(action: InverterAction):
        """インバーター制御 (start/stop)"""
        if action == InverterAction.start:
            await energy_manager.inverter.start()
        else:
            await energy_manager.inverter.stop()
        return {"status": "ok", "action": action.value}

    @router.post("/control/ev/{action}")
    async def control_ev(action: EVAction):
        """EV充電制御 (enable/disable)"""
        if action == EVAction.enable:
            energy_manager.ev_charger.enabled = True
        else:
            energy_manager.ev_charger.enabled = False
        return {"status": "ok", "action": action.value}

    @router.post("/control/safety/reset")
    async def reset_emergency():
        """緊急停止リセット"""
        safety.reset_emergency()
        return {"status": "ok", "message": "緊急停止リセット完了"}

    return router
