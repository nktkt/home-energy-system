"""
センサー抽象化レイヤー
INA219 (電流/電圧), BME280 (温度/湿度/気圧), MCP3008 (ADC) を統合管理
シミュレーションモードでハードウェアなしでも動作可能
"""

import asyncio
import math
import random
import time
from dataclasses import dataclass
from datetime import datetime


@dataclass
class VoltageCurrentReading:
    voltage: float       # V
    current: float       # A
    power: float         # W
    timestamp: datetime


@dataclass
class EnvironmentReading:
    temperature: float   # ℃
    humidity: float      # %
    pressure: float      # hPa
    timestamp: datetime


@dataclass
class ADCReading:
    channel: int
    raw_value: int       # 0-1023
    voltage: float       # V
    timestamp: datetime


class INA219Sensor:
    """INA219 電流/電圧センサー (I2C)"""

    def __init__(self, address: int, bus: int = 1, simulation: bool = True):
        self.address = address
        self.bus = bus
        self.simulation = simulation
        self._sensor = None
        self._sim_base_voltage = 48.0
        self._sim_base_current = 5.0

        if not simulation:
            try:
                import board
                import adafruit_ina219
                i2c = board.I2C()
                self._sensor = adafruit_ina219.INA219(i2c, addr=address)
            except ImportError:
                raise RuntimeError("adafruit-circuitpython-ina219 が必要です")

    def set_simulation_params(self, base_voltage: float, base_current: float):
        self._sim_base_voltage = base_voltage
        self._sim_base_current = base_current

    async def read(self) -> VoltageCurrentReading:
        if self.simulation:
            return self._simulate_reading()

        voltage = self._sensor.bus_voltage + self._sensor.shunt_voltage / 1000
        current = self._sensor.current / 1000  # mA -> A
        return VoltageCurrentReading(
            voltage=round(voltage, 3),
            current=round(abs(current), 3),
            power=round(voltage * abs(current), 3),
            timestamp=datetime.now(),
        )

    def _simulate_reading(self) -> VoltageCurrentReading:
        hour = datetime.now().hour
        # 日照パターン: 6-18時に発電、ピークは12時
        solar_factor = max(0, math.sin(math.pi * (hour - 6) / 12)) if 6 <= hour <= 18 else 0
        noise = random.gauss(0, 0.02)

        voltage = self._sim_base_voltage * (0.8 + 0.2 * solar_factor) + noise * 5
        current = self._sim_base_current * solar_factor + noise
        current = max(0, current)

        return VoltageCurrentReading(
            voltage=round(voltage, 3),
            current=round(current, 3),
            power=round(voltage * current, 3),
            timestamp=datetime.now(),
        )


class BME280Sensor:
    """BME280 環境センサー (温度/湿度/気圧)"""

    def __init__(self, address: int = 0x76, bus: int = 1, simulation: bool = True):
        self.address = address
        self.simulation = simulation
        self._sensor = None

        if not simulation:
            try:
                import board
                import adafruit_bme280.advanced as adafruit_bme280
                i2c = board.I2C()
                self._sensor = adafruit_bme280.Adafruit_BME280_I2C(i2c, address=address)
            except ImportError:
                raise RuntimeError("adafruit-circuitpython-bme280 が必要です")

    async def read(self) -> EnvironmentReading:
        if self.simulation:
            return self._simulate_reading()

        return EnvironmentReading(
            temperature=round(self._sensor.temperature, 1),
            humidity=round(self._sensor.relative_humidity, 1),
            pressure=round(self._sensor.pressure, 1),
            timestamp=datetime.now(),
        )

    def _simulate_reading(self) -> EnvironmentReading:
        hour = datetime.now().hour
        # 気温パターン: 最低は5時、最高は14時
        base_temp = 20 + 8 * math.sin(math.pi * (hour - 5) / 18)
        return EnvironmentReading(
            temperature=round(base_temp + random.gauss(0, 0.5), 1),
            humidity=round(55 + random.gauss(0, 5), 1),
            pressure=round(1013 + random.gauss(0, 2), 1),
            timestamp=datetime.now(),
        )


class MCP3008ADC:
    """MCP3008 10ビットADCセンサー (SPI)"""

    def __init__(self, spi_bus: int = 0, spi_device: int = 0, simulation: bool = True):
        self.simulation = simulation
        self._adc = None
        self._channels = {}

        if not simulation:
            try:
                import busio
                import digitalio
                import board
                from adafruit_mcp3xxx.mcp3008 import MCP3008
                from adafruit_mcp3xxx.analog_in import AnalogIn
                spi = busio.SPI(clock=board.SCK, MISO=board.MISO, MOSI=board.MOSI)
                cs = digitalio.DigitalInOut(board.CE0 if spi_device == 0 else board.CE1)
                self._adc = MCP3008(spi, cs)
            except ImportError:
                raise RuntimeError("adafruit-circuitpython-mcp3xxx が必要です")

    async def read_channel(self, channel: int) -> ADCReading:
        if self.simulation:
            return self._simulate_reading(channel)

        from adafruit_mcp3xxx.analog_in import AnalogIn
        import adafruit_mcp3xxx.mcp3008 as MCP
        pin_map = [MCP.P0, MCP.P1, MCP.P2, MCP.P3, MCP.P4, MCP.P5, MCP.P6, MCP.P7]
        chan = AnalogIn(self._adc, pin_map[channel])
        return ADCReading(
            channel=channel,
            raw_value=chan.value >> 6,  # 16bit -> 10bit
            voltage=round(chan.voltage, 3),
            timestamp=datetime.now(),
        )

    def _simulate_reading(self, channel: int) -> ADCReading:
        hour = datetime.now().hour
        if channel == 0:  # battery temp
            raw = int(512 + random.gauss(0, 10))
        elif channel == 1:  # ambient temp
            raw = int(480 + 40 * math.sin(math.pi * (hour - 5) / 18) + random.gauss(0, 5))
        elif channel == 2:  # solar irradiance
            solar = max(0, math.sin(math.pi * (hour - 6) / 12)) if 6 <= hour <= 18 else 0
            raw = int(solar * 900 + random.gauss(0, 10))
        else:
            raw = int(random.uniform(0, 1023))
        raw = max(0, min(1023, raw))
        voltage = round(raw * 3.3 / 1023, 3)
        return ADCReading(
            channel=channel, raw_value=raw, voltage=voltage, timestamp=datetime.now()
        )


class GPIOController:
    """GPIO リレー制御"""

    def __init__(self, pin_config: dict, simulation: bool = True):
        self.pin_config = pin_config
        self.simulation = simulation
        self._states: dict[str, bool] = {name: False for name in pin_config}
        self._gpio = None

        if not simulation:
            try:
                import RPi.GPIO as GPIO
                self._gpio = GPIO
                GPIO.setmode(GPIO.BCM)
                for name, pin in pin_config.items():
                    GPIO.setup(pin, GPIO.OUT, initial=GPIO.LOW)
            except ImportError:
                raise RuntimeError("RPi.GPIO が必要です")

    async def set_relay(self, name: str, state: bool):
        if name not in self.pin_config:
            raise ValueError(f"不明なリレー: {name}")

        self._states[name] = state
        if not self.simulation:
            pin = self.pin_config[name]
            self._gpio.output(pin, self._gpio.HIGH if state else self._gpio.LOW)

    async def get_relay_state(self, name: str) -> bool:
        return self._states.get(name, False)

    async def get_all_states(self) -> dict[str, bool]:
        return dict(self._states)

    def cleanup(self):
        if not self.simulation and self._gpio:
            self._gpio.cleanup()
