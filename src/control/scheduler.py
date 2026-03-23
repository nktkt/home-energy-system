"""
スケジューラモジュール
時間帯・天気予報に基づくエネルギー戦略スケジューリング
"""

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx

logger = logging.getLogger(__name__)


@dataclass
class WeatherForecast:
    hour: int
    cloud_cover: float      # 0-100%
    temperature: float      # ℃
    expected_irradiance: float  # W/m² (推定)
    rain_probability: float # %


@dataclass
class EnergySchedule:
    hour: int
    strategy: str           # "charge", "discharge", "balance", "conserve"
    ev_charge_allowed: bool
    target_soc: float       # 目標SOC (%)
    max_discharge_pct: float  # 最大放電率 (%)
    notes: str


class EnergyScheduler:
    """エネルギースケジューラ"""

    def __init__(self, weather_config: dict):
        self.weather_config = weather_config
        self.api_key = os.environ.get("WEATHER_API_KEY", "") or weather_config.get("api_key", "")
        self.lat = weather_config.get("latitude", 35.6762)
        self.lon = weather_config.get("longitude", 139.6503)
        self._forecasts: list[WeatherForecast] = []
        self._schedule: list[EnergySchedule] = []

    async def fetch_weather_forecast(self) -> list[WeatherForecast]:
        """天気予報を取得"""
        if not self.api_key:
            logger.info("天気予報APIキー未設定 — デフォルト予報を使用")
            return self._default_forecast()

        try:
            url = (
                f"https://api.openweathermap.org/data/2.5/forecast"
                f"?lat={self.lat}&lon={self.lon}&appid={self.api_key}"
                f"&units=metric&cnt=16"
            )
            async with httpx.AsyncClient() as client:
                resp = await client.get(url, timeout=10)
                resp.raise_for_status()
                data = resp.json()

            forecasts = []
            for item in data.get("list", []):
                dt = datetime.fromtimestamp(item["dt"])
                clouds = item.get("clouds", {}).get("all", 50)
                temp = item.get("main", {}).get("temp", 20)
                rain_prob = item.get("pop", 0) * 100
                # 日射量推定: 快晴1000W/m², 曇天は低下
                max_irradiance = 1000 * (1 - clouds / 100) * 0.9
                forecasts.append(WeatherForecast(
                    hour=dt.hour,
                    cloud_cover=clouds,
                    temperature=temp,
                    expected_irradiance=round(max_irradiance, 1),
                    rain_probability=round(rain_prob, 1),
                ))
            self._forecasts = forecasts
            return forecasts

        except Exception as e:
            logger.error(f"天気予報取得失敗: {e}")
            return self._default_forecast()

    def generate_schedule(self, current_soc: float,
                          forecasts: list[WeatherForecast] | None = None) -> list[EnergySchedule]:
        """24時間エネルギースケジュールを生成"""
        if forecasts is None:
            forecasts = self._forecasts or self._default_forecast()

        schedule = []
        for hour in range(24):
            forecast = next((f for f in forecasts if f.hour == hour), None)
            cloud_cover = forecast.cloud_cover if forecast else 50
            expected_solar = forecast.expected_irradiance if forecast else 0

            entry = self._plan_hour(hour, current_soc, cloud_cover, expected_solar)
            schedule.append(entry)

        self._schedule = schedule
        return schedule

    def _plan_hour(self, hour: int, soc: float, cloud_cover: float,
                   expected_irradiance: float) -> EnergySchedule:
        """1時間ごとの戦略を決定"""

        # 早朝 (0-6): 省エネモード
        if 0 <= hour < 6:
            return EnergySchedule(
                hour=hour, strategy="conserve", ev_charge_allowed=False,
                target_soc=max(30, soc), max_discharge_pct=20,
                notes="夜間省エネモード — 必要最小限の放電",
            )

        # 午前 (6-10): 充電開始
        elif 6 <= hour < 10:
            return EnergySchedule(
                hour=hour, strategy="charge", ev_charge_allowed=False,
                target_soc=80, max_discharge_pct=30,
                notes="朝の充電開始 — バッテリー蓄電優先",
            )

        # 日中ピーク (10-15): 最大活用
        elif 10 <= hour < 15:
            ev_ok = soc > 60 and cloud_cover < 70
            return EnergySchedule(
                hour=hour, strategy="balance", ev_charge_allowed=ev_ok,
                target_soc=95, max_discharge_pct=50,
                notes="太陽光ピーク — 余剰電力でEV充電可",
            )

        # 午後 (15-18): 蓄電重視
        elif 15 <= hour < 18:
            return EnergySchedule(
                hour=hour, strategy="charge", ev_charge_allowed=False,
                target_soc=90, max_discharge_pct=30,
                notes="夕方に向けた蓄電",
            )

        # 夜間 (18-24): 放電
        else:
            conserve = soc < 40 or cloud_cover > 80
            strategy = "conserve" if conserve else "discharge"
            return EnergySchedule(
                hour=hour, strategy=strategy, ev_charge_allowed=False,
                target_soc=30, max_discharge_pct=40 if not conserve else 20,
                notes="夜間放電 — 翌日の天気に応じて調整",
            )

    def get_current_schedule(self) -> EnergySchedule | None:
        """現在時刻のスケジュールを取得"""
        hour = datetime.now().hour
        for entry in self._schedule:
            if entry.hour == hour:
                return entry
        return None

    def _default_forecast(self) -> list[WeatherForecast]:
        """デフォルト天気予報 (晴れベース)"""
        import math
        forecasts = []
        for hour in range(24):
            if 6 <= hour <= 18:
                solar_factor = math.sin(math.pi * (hour - 6) / 12)
                irradiance = 800 * solar_factor
            else:
                irradiance = 0

            forecasts.append(WeatherForecast(
                hour=hour, cloud_cover=30,
                temperature=20 + 8 * math.sin(math.pi * (hour - 5) / 18),
                expected_irradiance=round(irradiance, 1),
                rain_probability=10,
            ))
        return forecasts
