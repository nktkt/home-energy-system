# Home Energy Self-Sufficiency System

A Tesla-inspired off-grid energy management system built on Raspberry Pi. Combines rooftop/balcony solar panels with recycled lithium batteries, automated by a real-time control application. The goal: achieve complete energy independence within one year while collecting data to verify the practical limits of solar energy density.

![Python](https://img.shields.io/badge/python-3.11+-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Platform](https://img.shields.io/badge/platform-Raspberry%20Pi-red)

## Features

- **MPPT Charge Control** — Perturb & Observe algorithm for maximum power point tracking
- **Battery Management System** — SOC estimation, charge/discharge control, thermal protection for recycled Li-ion packs
- **Priority-Based Load Balancing** — 4-tier load shedding (critical → low) based on battery SOC
- **Surplus-Powered EV Charging** — Dynamically adjusts charging rate based on available solar excess
- **Weather-Aware Scheduling** — 24-hour energy strategy based on OpenWeatherMap forecast
- **Safety Monitoring** — Over-voltage, over-current, over-temperature detection with emergency shutdown
- **Energy Density Analysis** — Tracks kWh/m²/year vs. theoretical maximum, off-grid feasibility assessment
- **Real-Time Dashboard** — Dark-themed web UI with Chart.js graphs, energy flow diagram, and control panel
- **Simulation Mode** — Full system runs on any PC without hardware for development and testing

## Architecture

```
Solar Panels ──→ INA219 ──→ MPPT Controller
                                   │
                                   ▼
RPi ◄── I2C/SPI ◄── INA219 ◄── Li-ion Battery Pack
 │       BME280                    │
 │       MCP3008                   ▼
 │                            Inverter → Home 100V AC
 │                                │
 └── GPIO Relays ──────────→ EV Charger
```

```
src/
├── hardware/          # Sensor abstraction, panel/battery/inverter/EV control
├── control/           # Energy manager, load balancer, scheduler, safety monitor
├── data/              # SQLite storage, data collector, energy density analyzer
└── dashboard/         # FastAPI web app, REST API, real-time UI
```

## Quick Start

### Simulation Mode (no hardware required)

```bash
git clone https://github.com/<your-username>/home-energy-system.git
cd home-energy-system

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python src/main.py
```

Open **http://localhost:8080** — the dashboard runs with simulated solar/battery data that follows realistic daily patterns.

### Raspberry Pi Deployment

```bash
chmod +x scripts/setup_rpi.sh
./scripts/setup_rpi.sh
```

Edit `config/settings.yaml`:
```yaml
system:
  simulation_mode: false    # Enable real hardware
```

Set your weather API key (optional):
```bash
export WEATHER_API_KEY=your_openweathermap_key
python src/main.py
```

Auto-start on boot:
```bash
./scripts/install_service.sh
```

## Configuration

All settings are in `config/settings.yaml`:

| Section | Key Settings |
|---------|-------------|
| `solar.panels` | Panel specs (rated power, voltage, orientation) |
| `battery` | Cell configuration (14S4P), SOC limits, temp thresholds |
| `ev_charger` | Max power, schedule window, min battery SOC to start |
| `loads.priority_levels` | Device list per priority tier (critical/high/medium/low) |
| `safety` | Over-voltage/current/temperature thresholds |
| `dashboard` | Host, port, refresh interval |

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/status` | Real-time system status |
| GET | `/api/solar` | Solar panel data |
| GET | `/api/battery` | Battery SOC, voltage, temperature |
| GET | `/api/ev` | EV charger status |
| GET | `/api/schedule` | 24-hour energy schedule |
| GET | `/api/analysis/density` | Energy density report |
| GET | `/api/history/daily?days=30` | Daily summary data |
| GET | `/api/history/readings?hours=24` | Raw sensor readings |
| POST | `/api/control/inverter/start` | Start inverter |
| POST | `/api/control/inverter/stop` | Stop inverter |
| POST | `/api/control/ev/enable` | Enable EV charging |
| POST | `/api/control/ev/disable` | Disable EV charging |
| POST | `/api/control/safety/reset` | Reset emergency shutdown |

## Hardware Requirements

| Component | Specification |
|-----------|--------------|
| Raspberry Pi | 4 Model B (recommended) |
| Solar Panels | 400W + 200W (or any combination) |
| Li-ion Battery | 14S4P recycled cells (~2.2 kWh) |
| MPPT Controller | 100V input, 30A charge |
| Inverter | 2000W pure sine wave, 100V/50Hz |
| Current Sensors | INA219 × 2-3 (I2C) |
| Environment Sensor | BME280 (I2C) |
| ADC | MCP3008 (SPI) |
| Relay Module | 5V, 4+ channels |

## Testing

```bash
source .venv/bin/activate
python -m pytest tests/ -v
```

## Energy Density Verification

The system continuously measures actual energy output vs. theoretical limits:

- **Solar constant**: 1,361 W/m² (extraterrestrial)
- **Japan average irradiance**: 4.3 kWh/m²/day
- **Theoretical max** (20% module efficiency): ~314 kWh/m²/year
- **Capacity factor** tracking shows real-world performance ratio

The `/api/analysis/density` endpoint provides a full report including off-grid feasibility assessment and specific recommendations for system expansion.

## License

MIT
