// =============================================================================
// Energy Dashboard — Real-time Updates
// =============================================================================

const REFRESH_INTERVAL = 3000;
let powerChart = null;
let socChart = null;

// --- Initialization ---

document.addEventListener('DOMContentLoaded', () => {
    initCharts();
    updateAll();
    setInterval(updateAll, REFRESH_INTERVAL);
    setInterval(updateClock, 1000);
    updateClock();
});

function updateClock() {
    const now = new Date();
    document.getElementById('clock').textContent = now.toLocaleString('ja-JP');
}

// --- Data Fetching ---

async function fetchJSON(url) {
    try {
        const res = await fetch(url);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return await res.json();
    } catch (e) {
        console.error(`Fetch error: ${url}`, e);
        return null;
    }
}

async function updateAll() {
    const [status, analysis, schedule, alerts] = await Promise.all([
        fetchJSON('/api/status'),
        fetchJSON('/api/analysis/density'),
        fetchJSON('/api/schedule'),
        fetchJSON('/api/history/alerts?limit=10'),
    ]);

    if (status) updateOverview(status);
    if (analysis) updateAnalysis(analysis);
    if (schedule) updateSchedule(schedule);
    if (alerts) updateAlerts(alerts);
    await updateCharts();
}

// --- Overview Cards ---

function updateOverview(s) {
    setText('solar-power', `${s.solar_power_w} W`);
    setText('solar-daily', `Today: ${s.solar_daily_wh} Wh`);
    setText('battery-soc', `${s.battery_soc} %`);
    setText('battery-status', s.battery_status);
    setText('consumption', `${s.total_consumption_w} W`);
    setText('surplus', `Surplus: ${s.surplus_power_w} W`);
    setText('ev-power', `${s.ev_power_w} W`);
    setText('ev-status', s.ev_charging ? 'Charging' : 'Idle');
    setText('self-sufficiency', `${s.self_sufficiency_pct} %`);
    setText('co2-saved', `CO2 Saved: ${s.co2_saved_kg} kg`);

    // Battery bar
    const fill = document.getElementById('battery-fill');
    if (fill) {
        fill.style.width = `${s.battery_soc}%`;
        if (s.battery_soc < 20) fill.style.background = '#f85149';
        else if (s.battery_soc < 50) fill.style.background = '#d29922';
        else fill.style.background = '#58a6ff';
    }

    // Energy flow
    setText('flow-solar-val', `${s.solar_power_w}W`);
    setText('flow-battery-val', `${s.battery_soc}%`);
    setText('flow-inverter-val', `${s.inverter_power_w}W`);
    setText('flow-home-val', `${s.total_consumption_w}W`);
    setText('flow-ev-val', `${s.ev_power_w}W`);

    // Connection status
    const dot = document.getElementById('connection-status');
    if (dot) dot.className = 'status-dot green';
}

// --- Charts ---

function initCharts() {
    const chartDefaults = {
        responsive: true,
        animation: { duration: 500 },
        scales: {
            x: { ticks: { color: '#8b949e' }, grid: { color: '#30363d' } },
            y: { ticks: { color: '#8b949e' }, grid: { color: '#30363d' } },
        },
        plugins: { legend: { labels: { color: '#e6edf3' } } },
    };

    const powerCtx = document.getElementById('power-chart')?.getContext('2d');
    if (powerCtx) {
        powerChart = new Chart(powerCtx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [
                    { label: 'Solar (W)', data: [], borderColor: '#f0b429', backgroundColor: 'rgba(240,180,41,0.1)', fill: true, tension: 0.3 },
                    { label: 'Consumption (W)', data: [], borderColor: '#f78166', backgroundColor: 'rgba(247,129,102,0.1)', fill: true, tension: 0.3 },
                    { label: 'EV (W)', data: [], borderColor: '#3fb950', backgroundColor: 'rgba(63,185,80,0.1)', fill: true, tension: 0.3 },
                ],
            },
            options: { ...chartDefaults, plugins: { ...chartDefaults.plugins, title: { display: false } } },
        });
    }

    const socCtx = document.getElementById('soc-chart')?.getContext('2d');
    if (socCtx) {
        socChart = new Chart(socCtx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [
                    { label: 'Battery SOC (%)', data: [], borderColor: '#58a6ff', backgroundColor: 'rgba(88,166,255,0.15)', fill: true, tension: 0.3 },
                ],
            },
            options: {
                ...chartDefaults,
                scales: {
                    ...chartDefaults.scales,
                    y: { ...chartDefaults.scales.y, min: 0, max: 100 },
                },
            },
        });
    }
}

async function updateCharts() {
    const data = await fetchJSON('/api/history/readings?hours=24&limit=200');
    if (!data || !data.readings || data.readings.length === 0) return;

    const readings = data.readings.reverse();
    const labels = readings.map(r => {
        const d = new Date(r.timestamp);
        return `${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`;
    });

    if (powerChart) {
        powerChart.data.labels = labels;
        powerChart.data.datasets[0].data = readings.map(r => r.solar_power_w);
        powerChart.data.datasets[1].data = readings.map(r => r.total_consumption_w);
        powerChart.data.datasets[2].data = readings.map(r => r.ev_power_w);
        powerChart.update('none');
    }

    if (socChart) {
        socChart.data.labels = labels;
        socChart.data.datasets[0].data = readings.map(r => r.battery_soc);
        socChart.update('none');
    }
}

// --- Analysis ---

function updateAnalysis(a) {
    const container = document.getElementById('analysis-content');
    if (!container) return;

    const feasClass = a.off_grid_feasibility === 'achievable' ? 'good'
        : a.off_grid_feasibility === 'marginal' ? 'warning' : 'danger';

    container.innerHTML = `
        <div class="analysis-item">
            <div class="label">Period</div>
            <div class="val">${a.period_days} days</div>
        </div>
        <div class="analysis-item">
            <div class="label">Total Solar</div>
            <div class="val good">${a.total_solar_kwh} kWh</div>
        </div>
        <div class="analysis-item">
            <div class="label">Total Consumed</div>
            <div class="val">${a.total_consumed_kwh} kWh</div>
        </div>
        <div class="analysis-item">
            <div class="label">Capacity Factor</div>
            <div class="val">${a.capacity_factor_pct}%</div>
        </div>
        <div class="analysis-item">
            <div class="label">Energy Density</div>
            <div class="val">${a.energy_density_kwh_m2_year} kWh/m&sup2;/yr</div>
        </div>
        <div class="analysis-item">
            <div class="label">Theoretical Max</div>
            <div class="val">${a.theoretical_max_kwh_m2_year} kWh/m&sup2;/yr</div>
        </div>
        <div class="analysis-item">
            <div class="label">Density Ratio</div>
            <div class="val">${a.density_ratio_pct}%</div>
        </div>
        <div class="analysis-item">
            <div class="label">Off-Grid Feasibility</div>
            <div class="val ${feasClass}">${a.off_grid_feasibility.toUpperCase()}</div>
        </div>
        <div class="recommendations">
            <div class="label">Recommendations</div>
            <ul>${a.recommendations.map(r => `<li>${r}</li>`).join('')}</ul>
        </div>
    `;
}

// --- Schedule ---

function updateSchedule(data) {
    const container = document.getElementById('schedule-timeline');
    if (!container || !data.schedule) return;

    const currentHour = new Date().getHours();
    container.innerHTML = data.schedule.map(s => {
        const isCurrent = s.hour === currentHour ? ' current' : '';
        return `<div class="schedule-block ${s.strategy}${isCurrent}">
            <div class="hour">${String(s.hour).padStart(2, '0')}</div>
            <div class="strategy">${s.strategy}</div>
            ${s.ev_charge_allowed ? '<div style="color:#3fb950">EV</div>' : ''}
        </div>`;
    }).join('');
}

// --- Alerts ---

function updateAlerts(data) {
    const container = document.getElementById('alert-list');
    if (!container) return;

    if (!data.alerts || data.alerts.length === 0) {
        container.innerHTML = '<p class="no-alerts">No alerts</p>';
        return;
    }

    container.innerHTML = data.alerts.map(a => {
        const time = new Date(a.timestamp).toLocaleTimeString('ja-JP');
        return `<div class="alert-item ${a.level}">
            <span>${a.message}</span>
            <span style="color:var(--text-secondary)">${time}</span>
        </div>`;
    }).join('');
}

// --- Controls ---

async function controlInverter(action) {
    const res = await fetchJSON(`/api/control/inverter/${action}`);
    if (res) alert(`Inverter: ${action}`);
}

async function controlEV(action) {
    const res = await fetchJSON(`/api/control/ev/${action}`);
    if (res) alert(`EV Charger: ${action}`);
}

async function resetEmergency() {
    if (!confirm('Reset emergency shutdown?')) return;
    const res = await fetch('/api/control/safety/reset', { method: 'POST' });
    if (res.ok) alert('Emergency reset complete');
}

// --- Utility ---

function setText(id, text) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
}
