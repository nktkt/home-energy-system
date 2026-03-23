"""
Home Energy Self-Sufficiency System — メインエントリポイント
全コンポーネントの初期化と起動
"""

import asyncio
import logging
import os
import sys
from pathlib import Path

import yaml
import uvicorn

# プロジェクトルートをパスに追加
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.hardware.sensors import INA219Sensor, BME280Sensor, MCP3008ADC, GPIOController
from src.hardware.solar_panel import SolarPanel, SolarArray
from src.hardware.battery import BatteryManager
from src.hardware.charge_controller import MPPTChargeController
from src.hardware.inverter import Inverter
from src.hardware.ev_charger import EVCharger
from src.control.energy_manager import EnergyManager
from src.control.load_balancer import LoadBalancer
from src.control.scheduler import EnergyScheduler
from src.control.safety import SafetyMonitor
from src.data.storage import DataStorage
from src.data.collector import DataCollector
from src.data.analyzer import EnergyAnalyzer
from src.dashboard.app import create_app


def load_config(config_path: str = None) -> dict:
    """設定ファイル読み込み"""
    if config_path is None:
        config_path = str(PROJECT_ROOT / "config" / "settings.yaml")

    # パス検証: config/ ディレクトリ内の .yaml ファイルのみ許可
    resolved = Path(config_path).resolve()
    if config_path != str(PROJECT_ROOT / "config" / "settings.yaml"):
        allowed_dir = (PROJECT_ROOT / "config").resolve()
        if not str(resolved).startswith(str(allowed_dir)):
            raise ValueError(f"設定ファイルは {allowed_dir} 内のみ許可されています")
        if resolved.suffix not in (".yaml", ".yml"):
            raise ValueError("設定ファイルは .yaml/.yml のみ対応")

    with open(resolved) as f:
        config = yaml.safe_load(f)

    # 環境変数からAPIキーを上書き
    env_api_key = os.environ.get("WEATHER_API_KEY", "")
    if env_api_key:
        config.setdefault("weather", {})["api_key"] = env_api_key

    return config


def setup_logging(level: str = "INFO"):
    """ログ設定"""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def build_system(config: dict):
    """全コンポーネントを構築"""
    simulation = config["system"].get("simulation_mode", True)
    gpio_config = config.get("gpio", {})

    # --- センサー ---
    solar_sensor = INA219Sensor(
        address=gpio_config.get("i2c", {}).get("ina219_solar_addr", 0x40),
        simulation=simulation,
    )
    solar_sensor.set_simulation_params(base_voltage=42.0, base_current=8.0)

    battery_sensor = INA219Sensor(
        address=gpio_config.get("i2c", {}).get("ina219_battery_addr", 0x41),
        simulation=simulation,
    )
    battery_sensor.set_simulation_params(base_voltage=51.8, base_current=5.0)

    adc = MCP3008ADC(
        spi_bus=gpio_config.get("adc", {}).get("spi_bus", 0),
        spi_device=gpio_config.get("adc", {}).get("spi_device", 0),
        simulation=simulation,
    )

    gpio = GPIOController(
        pin_config=gpio_config.get("relay_pins", {}),
        simulation=simulation,
    )

    # --- 太陽光パネル ---
    solar_array = SolarArray()
    for panel_cfg in config["solar"]["panels"]:
        panel_sensor = INA219Sensor(address=0x40, simulation=simulation)
        panel_sensor.set_simulation_params(
            base_voltage=panel_cfg["voltage_max"] * 0.8,
            base_current=panel_cfg["current_max"] * 0.6,
        )
        panel = SolarPanel(
            panel_id=panel_cfg["id"],
            name=panel_cfg["name"],
            rated_power_w=panel_cfg["rated_power_w"],
            voltage_max=panel_cfg["voltage_max"],
            current_max=panel_cfg["current_max"],
            sensor=panel_sensor,
            adc=adc,
        )
        solar_array.add_panel(panel)

    # --- バッテリー ---
    battery = BatteryManager(
        config=config["battery"],
        sensor=battery_sensor,
        adc=adc,
        simulation=simulation,
    )

    # --- 充電コントローラ ---
    charge_controller = MPPTChargeController(
        config=config["charge_controller"],
        solar_array=solar_array,
        battery=battery,
        simulation=simulation,
    )

    # --- インバーター ---
    inverter = Inverter(
        config=config["inverter"],
        battery=battery,
        simulation=simulation,
    )

    # --- EV充電 ---
    ev_charger = EVCharger(
        config=config["ev_charger"],
        battery=battery,
        gpio=gpio,
        simulation=simulation,
    )

    # --- 負荷分散 ---
    load_balancer = LoadBalancer(config["loads"])

    # --- スケジューラ ---
    scheduler = EnergyScheduler(config.get("weather", {}))

    # --- 安全監視 ---
    safety = SafetyMonitor(config["safety"])

    # --- エネルギーマネージャ ---
    energy_manager = EnergyManager(
        solar_array=solar_array,
        battery=battery,
        charge_controller=charge_controller,
        inverter=inverter,
        ev_charger=ev_charger,
        safety=safety,
        config=config,
    )

    return {
        "energy_manager": energy_manager,
        "load_balancer": load_balancer,
        "scheduler": scheduler,
        "safety": safety,
        "gpio": gpio,
        "storage": None,  # run_system で設定
    }


async def run_system(config: dict, components: dict, storage: DataStorage):
    """システム実行"""
    energy_manager = components["energy_manager"]
    scheduler = components["scheduler"]

    # データベース初期化
    await storage.initialize()

    try:
        # データ収集
        collector = DataCollector(
            energy_manager=energy_manager,
            storage=storage,
            read_interval=config["data_collection"]["interval_seconds"],
            store_interval=config["data_collection"]["storage_interval_seconds"],
        )

        # 分析エンジン
        analyzer = EnergyAnalyzer(
            storage=storage,
            rated_power_w=config["solar"]["total_capacity_w"],
        )

        # 天気予報取得 & スケジュール生成
        forecasts = await scheduler.fetch_weather_forecast()
        bat_status = await energy_manager.battery.read_status()
        scheduler.generate_schedule(bat_status.soc, forecasts)

        # エネルギーマネージャ起動
        await energy_manager.start()

        # Webダッシュボード
        app = create_app(
            energy_manager=energy_manager,
            storage=storage,
            analyzer=analyzer,
            scheduler=scheduler,
            load_balancer=components["load_balancer"],
            safety=components["safety"],
        )

        # サーバー設定
        dashboard_config = config.get("dashboard", {})
        server_config = uvicorn.Config(
            app=app,
            host=dashboard_config.get("host", "0.0.0.0"),
            port=dashboard_config.get("port", 8080),
            log_level="info",
        )
        server = uvicorn.Server(server_config)

        logging.info("=" * 60)
        logging.info("  Home Energy Self-Sufficiency System")
        logging.info(f"  Dashboard: http://localhost:{dashboard_config.get('port', 8080)}")
        logging.info(f"  Simulation Mode: {config['system']['simulation_mode']}")
        logging.info("=" * 60)

        # 並行実行: データ収集 + Webサーバー
        await asyncio.gather(
            collector.start(),
            server.serve(),
        )
    finally:
        await storage.close()
        logging.info("データベース接続を閉じました")


def main():
    """メイン関数"""
    config_path = sys.argv[1] if len(sys.argv) > 1 else None
    config = load_config(config_path)

    setup_logging(config["system"].get("log_level", "INFO"))

    # データディレクトリ作成
    data_dir = Path(config["system"].get("data_dir", "./data"))
    data_dir.mkdir(parents=True, exist_ok=True)

    # コンポーネント構築
    components = build_system(config)

    # ストレージ
    storage = DataStorage(db_path=config["system"].get("db_path", "./data/energy.db"))

    # 実行
    try:
        asyncio.run(run_system(config, components, storage))
    except KeyboardInterrupt:
        logging.info("システム停止 (Ctrl+C)")
    finally:
        components["gpio"].cleanup()


if __name__ == "__main__":
    main()
