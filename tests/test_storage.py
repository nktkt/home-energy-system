"""
データストレージのテスト
"""

import asyncio
import os
import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.data.models import EnergyReading, HourlySummary, DailySummary
from src.data.storage import DataStorage


@pytest.fixture
def storage(tmp_path):
    """テスト用ストレージ"""
    db_path = str(tmp_path / "test_energy.db")
    s = DataStorage(db_path=db_path)
    asyncio.get_event_loop().run_until_complete(s.initialize())
    yield s
    asyncio.get_event_loop().run_until_complete(s.close())


@pytest.mark.asyncio
async def test_insert_and_get_reading(storage):
    """読み取りデータの保存と取得"""
    reading = EnergyReading(
        timestamp="2026-03-23T12:00:00",
        solar_power_w=350.5,
        solar_voltage=42.0,
        solar_current=8.3,
        battery_voltage=52.1,
        battery_current=3.5,
        battery_power_w=182.3,
        battery_soc=65.0,
        battery_temperature=28.5,
        inverter_power_w=300.0,
        inverter_load_pct=15.0,
        ev_power_w=0,
        total_consumption_w=300.0,
        surplus_power_w=50.5,
    )

    await storage.insert_reading(reading)
    latest = await storage.get_latest_reading()
    assert latest is not None
    assert latest["solar_power_w"] == 350.5
    assert latest["battery_soc"] == 65.0


@pytest.mark.asyncio
async def test_hourly_summary(storage):
    """時間集計の保存"""
    summary = HourlySummary(
        date="2026-03-23", hour=12,
        solar_energy_wh=400.0, consumed_energy_wh=300.0,
        battery_charge_wh=100.0, battery_discharge_wh=0,
        ev_energy_wh=0, avg_battery_soc=70.0,
        avg_temperature=25.0, self_sufficiency_pct=100.0,
        peak_solar_w=500.0, peak_consumption_w=350.0,
    )

    await storage.upsert_hourly_summary(summary)
    data = await storage.get_hourly_summary("2026-03-23")
    assert len(data) == 1
    assert data[0]["solar_energy_wh"] == 400.0


@pytest.mark.asyncio
async def test_daily_summary(storage):
    """日次集計の保存"""
    summary = DailySummary(
        date="2026-03-23",
        solar_energy_wh=3200.0, consumed_energy_wh=2800.0,
        battery_cycles=0.8, ev_energy_wh=500.0,
        self_sufficiency_pct=95.0, co2_saved_kg=1.46,
        peak_solar_w=550.0, min_battery_soc=25.0,
        max_battery_soc=92.0, avg_temperature=22.0,
        sunshine_hours=8.5,
    )

    await storage.upsert_daily_summary(summary)
    data = await storage.get_daily_summaries(30)
    assert len(data) == 1
    assert data[0]["self_sufficiency_pct"] == 95.0


@pytest.mark.asyncio
async def test_alerts(storage):
    """アラート保存"""
    await storage.insert_alert("warning", "テストアラート", "REDUCE_LOAD")
    alerts = await storage.get_alerts(10)
    assert len(alerts) == 1
    assert alerts[0]["message"] == "テストアラート"
