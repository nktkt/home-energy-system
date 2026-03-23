"""
エネルギー管理システムのテスト
"""

import asyncio
import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.hardware.sensors import INA219Sensor, MCP3008ADC, GPIOController
from src.hardware.solar_panel import SolarPanel, SolarArray
from src.hardware.battery import BatteryManager
from src.hardware.charge_controller import MPPTChargeController
from src.hardware.inverter import Inverter
from src.hardware.ev_charger import EVCharger
from src.control.energy_manager import EnergyManager
from src.control.safety import SafetyMonitor
from src.control.load_balancer import LoadBalancer, LoadPriority


@pytest.fixture
def battery_config():
    return {
        "voltage_nominal": 51.8,
        "voltage_min": 42.0,
        "voltage_max": 58.8,
        "total_capacity_kwh": 2.22,
        "soc_min": 10,
        "soc_max": 95,
        "charge_current_max": 10.0,
        "discharge_current_max": 20.0,
        "temperature_min": 0,
        "temperature_max": 45,
    }


@pytest.fixture
def system_components(battery_config):
    """テスト用システムコンポーネントを構築"""
    # センサー (全シミュレーション)
    solar_sensor = INA219Sensor(address=0x40, simulation=True)
    solar_sensor.set_simulation_params(base_voltage=42.0, base_current=8.0)

    battery_sensor = INA219Sensor(address=0x41, simulation=True)
    battery_sensor.set_simulation_params(base_voltage=51.8, base_current=5.0)

    adc = MCP3008ADC(simulation=True)
    gpio = GPIOController(pin_config={"ev_charger_enable": 23}, simulation=True)

    # 太陽光パネル
    solar_array = SolarArray()
    panel = SolarPanel(
        panel_id="test_panel", name="Test Panel",
        rated_power_w=400, voltage_max=48.0, current_max=10.0,
        sensor=solar_sensor, adc=adc,
    )
    solar_array.add_panel(panel)

    # バッテリー
    battery = BatteryManager(config=battery_config, sensor=battery_sensor, simulation=True)

    # 充電コントローラ
    charge_controller = MPPTChargeController(
        config={"max_input_voltage": 100, "max_charge_current": 30, "efficiency": 0.97},
        solar_array=solar_array, battery=battery, simulation=True,
    )

    # インバーター
    inverter = Inverter(
        config={"rated_power_w": 2000, "max_power_w": 2500, "output_voltage": 100, "efficiency": 0.93},
        battery=battery, simulation=True,
    )

    # EV充電
    ev_charger = EVCharger(
        config={"enabled": True, "max_power_w": 3000, "min_battery_soc": 50,
                "schedule": {"start_hour": 0, "end_hour": 24}},
        battery=battery, gpio=gpio, simulation=True,
    )

    # 安全監視
    safety = SafetyMonitor({
        "over_voltage_threshold": 60.0,
        "under_voltage_threshold": 40.0,
        "over_current_threshold": 25.0,
        "over_temperature_threshold": 50.0,
        "emergency_shutdown_soc": 5,
    })

    # エネルギーマネージャ
    energy_manager = EnergyManager(
        solar_array=solar_array, battery=battery,
        charge_controller=charge_controller, inverter=inverter,
        ev_charger=ev_charger, safety=safety,
    )

    return energy_manager


# --- テスト ---

@pytest.mark.asyncio
async def test_solar_panel_reading():
    """太陽光パネルの読み取り"""
    sensor = INA219Sensor(address=0x40, simulation=True)
    sensor.set_simulation_params(base_voltage=42.0, base_current=8.0)
    adc = MCP3008ADC(simulation=True)

    panel = SolarPanel(
        panel_id="test", name="Test", rated_power_w=400,
        voltage_max=48.0, current_max=10.0, sensor=sensor, adc=adc,
    )

    status = await panel.read_status()
    assert status.voltage >= 0
    assert status.current >= 0
    assert status.power >= 0
    assert status.status in ("generating", "idle", "fault")


@pytest.mark.asyncio
async def test_battery_status(battery_config):
    """バッテリーステータス読み取り"""
    sensor = INA219Sensor(address=0x41, simulation=True)
    battery = BatteryManager(config=battery_config, sensor=sensor, simulation=True)

    status = await battery.read_status()
    assert 0 <= status.soc <= 100
    assert status.voltage > 0
    assert status.status in ("charging", "discharging", "idle", "protection")


@pytest.mark.asyncio
async def test_energy_manager_update(system_components):
    """エネルギーマネージャの更新"""
    em = system_components
    await em.start()
    status = await em.update()

    assert status.solar_power_w >= 0
    assert 0 <= status.battery_soc <= 100
    assert status.total_consumption_w >= 0
    assert status.grid_independent is True
    assert 0 <= status.self_sufficiency_pct <= 100

    await em.stop()


@pytest.mark.asyncio
async def test_safety_monitor():
    """安全監視の動作確認"""
    from dataclasses import dataclass

    @dataclass
    class MockBattery:
        voltage: float = 52.0
        current: float = 5.0
        soc: float = 50.0
        temperature: float = 25.0

    @dataclass
    class MockInverter:
        load_percentage: float = 50.0
        temperature: float = 40.0

    safety = SafetyMonitor({
        "over_voltage_threshold": 60.0,
        "under_voltage_threshold": 40.0,
        "over_current_threshold": 25.0,
        "over_temperature_threshold": 50.0,
        "emergency_shutdown_soc": 5,
    })

    # 正常状態
    actions = await safety.check(MockBattery(), MockInverter())
    assert len(actions) == 0

    # 過電圧
    actions = await safety.check(MockBattery(voltage=65.0), MockInverter())
    assert len(actions) > 0

    # 低SOC
    actions = await safety.check(MockBattery(soc=3.0), MockInverter())
    assert len(actions) > 0


@pytest.mark.asyncio
async def test_load_balancer():
    """負荷分散の動作確認"""
    config = {
        "priority_levels": {
            "critical": [{"name": "冷蔵庫", "power_w": 150}],
            "high": [{"name": "照明", "power_w": 100}],
            "medium": [{"name": "エアコン", "power_w": 800}],
            "low": [{"name": "EV充電", "power_w": 3000}],
        }
    }

    lb = LoadBalancer(config)

    # 十分な電力
    result = lb.balance(available_power_w=5000, battery_soc=80)
    assert result.total_load_w > 0
    assert len(result.shed_loads) == 0

    # 電力不足
    result = lb.balance(available_power_w=200, battery_soc=80)
    assert len(result.shed_loads) > 0

    # SOC低下時
    result = lb.balance(available_power_w=5000, battery_soc=15)
    assert any(l["reason"] == "SOC不足" for l in result.shed_loads)


@pytest.mark.asyncio
async def test_ev_charger():
    """EV充電制御のテスト"""
    sensor = INA219Sensor(address=0x41, simulation=True)
    battery = BatteryManager(
        config={"voltage_nominal": 51.8, "voltage_min": 42.0, "voltage_max": 58.8,
                "total_capacity_kwh": 2.22, "soc_min": 10, "soc_max": 95,
                "charge_current_max": 10, "discharge_current_max": 20,
                "temperature_min": 0, "temperature_max": 45},
        sensor=sensor, simulation=True,
    )
    gpio = GPIOController(pin_config={"ev_charger_enable": 23}, simulation=True)

    ev = EVCharger(
        config={"enabled": True, "max_power_w": 3000, "min_battery_soc": 50,
                "schedule": {"start_hour": 0, "end_hour": 24}},
        battery=battery, gpio=gpio, simulation=True,
    )

    status = await ev.update()
    assert status.is_connected is True
    assert status.status in ("charging", "waiting", "idle", "disabled")


@pytest.mark.asyncio
async def test_charge_controller():
    """MPPT充電コントローラのテスト"""
    sensor = INA219Sensor(address=0x40, simulation=True)
    sensor.set_simulation_params(base_voltage=42.0, base_current=8.0)
    adc = MCP3008ADC(simulation=True)

    solar_array = SolarArray()
    solar_array.add_panel(SolarPanel(
        panel_id="test", name="Test", rated_power_w=400,
        voltage_max=48.0, current_max=10.0, sensor=sensor, adc=adc,
    ))

    bat_sensor = INA219Sensor(address=0x41, simulation=True)
    battery = BatteryManager(
        config={"voltage_nominal": 51.8, "voltage_min": 42.0, "voltage_max": 58.8,
                "total_capacity_kwh": 2.22, "soc_min": 10, "soc_max": 95,
                "charge_current_max": 10, "discharge_current_max": 20,
                "temperature_min": 0, "temperature_max": 45},
        sensor=bat_sensor, simulation=True,
    )

    cc = MPPTChargeController(
        config={"max_input_voltage": 100, "max_charge_current": 30, "efficiency": 0.97},
        solar_array=solar_array, battery=battery, simulation=True,
    )

    status = await cc.update()
    assert status.charge_stage in ("bulk", "absorption", "float", "off")
    assert status.efficiency >= 0
