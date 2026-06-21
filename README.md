# KTTV Web Monitoring Dashboard

Dashboard giám sát khí tượng thủy văn cho khu vực Nghệ An.

The application displays station locations, cached rainfall observations,
hydrological water levels, alert thresholds, charts, tables, filters, and CSV
exports. It uses real upstream API data where an API is currently available.

## Current Status

- 72 stations imported from `intro/Stations_NA.xlsx`
- 11 hydrology stations with BĐ1, BĐ2, BĐ3, and historical maximum levels
- Automatic rainfall data fetched from the configured station API
- Hydrology water-level data fetched from the configured hydrology API
- Observations cached in SQLite before being displayed
- No mock storm track is displayed
- Temperature, wind, humidity, and pressure remain unavailable until their real
  APIs are provided
- Public access currently uses a temporary HTTPS tunnel

Run this command to see the current service state and public URL:

```bash
./deploy/status.sh
```

Do not save the current `*.lhr.life` URL as a permanent address. It can change
whenever the tunnel reconnects or restarts.

## Architecture

```text
Internet data APIs
        |
        v
FastAPI fetchers and REST API (127.0.0.1:8001)
        |
        v
SQLite database (data/kttv.db)
        |
        v
Streamlit dashboard (127.0.0.1:8501)
        |
        v
localhost.run HTTPS tunnel
        |
        v
Public browser
```

The browser does not contact the upstream station APIs directly. The backend
fetches observations, stores them in SQLite, and dashboard requests read the
cached database data through FastAPI.

Only the HTTPS tunnel is exposed publicly. Ports `8001` and `8501` are bound to
`127.0.0.1`, so they are not directly exposed on the laptop's network interface.

## Project Structure

```text
app/
  dashboard.py                 Streamlit dashboard and frontend logic
backend/
  main.py                      FastAPI routes and synchronization triggers
  database.py                  SQLAlchemy models and workbook import
  auto_station_fetcher.py      Automatic rainfall API client and cache
  hydrology_fetcher.py         Hydrology API client and cache
  import_stations.py           Manual station workbook import
  schemas.py                   API response models
  sample_data.py               Legacy station fallback definitions only
data/
  kttv.db                      SQLite database
intro/
  Stations_NA.xlsx             Station metadata and hydrology thresholds
deploy/
  install-user-services.sh     Install and enable user systemd services
  start-local.sh               Start backend and dashboard
  start-tunnel.sh              Start the public tunnel
  stop.sh                      Stop all deployed services
  status.sh                    Show service state and current public URL
  systemd/                     User systemd unit files
.runtime/
  tunnel.log                   Tunnel output and assigned public URL
requirements.txt               Python dependencies
.env.example                   Supported environment variables
```

`.runtime/`, Python cache files, and downloaded tunnel binaries are ignored by
Git.

## Data Sources

### Station Metadata

Station metadata comes from:

```text
intro/Stations_NA.xlsx
```

The `auto` worksheet contains station identifiers, names, types, coordinates,
river names, and API table metadata. The `cap_bao_dong` worksheet contains
hydrology alert thresholds.

Import or refresh station metadata with:

```bash
python3 -m backend.import_stations
```

The import is idempotent. It updates existing stations and removes database
stations that no longer exist in the workbook.

### Automatic Rainfall API

Default base URL:

```text
http://203.209.181.170:2018/API_TB/BTB/XUAT/solieu.php
```

The request is built per station using:

```text
matram=<station API ID>
ten_table=<station table>
sophut=60
tinhtong=1
thoigianbd=<start datetime>
thoigiankt=<end datetime>
```

The fetcher requests at most the latest 72 hours and saves hourly rainfall
observations in `auto_rain_observations`.

### Hydrology API

Default base URL:

```text
http://203.209.181.170:2018/data/ttb
```

Hydrology requests use this template:

```text
matram=<hydrology station ID>
ten_table=mucnuoc_dienbao
sophut=60
tinhtong=0
thoigianbd=YYYY-MM-DD HH:MM:SS
thoigiankt=YYYY-MM-DD HH:MM:SS
```

The parameter name is `thoigianbd`, not `thoigiandb`.

Fetched values are saved in `water_level_observations`. Alert thresholds are
read from `hydrology_levels`.

### Synchronization

Loading or rerunning the dashboard triggers:

```text
POST /sync-auto-stations?hours=72
POST /sync-hydrology-stations?hours=72
```

The backend performs each synchronization in a background thread. New sync
starts are limited to once every five minutes. A failed upstream request does
not delete existing SQLite observations, so previously cached data remains
available.

The time selector changes the range queried from SQLite. It does not make the
browser fetch historical values directly from the upstream API.

## Database

SQLite is used by default:

```text
data/kttv.db
```

Current tables:

```text
stations
hydrology_levels
auto_rain_observations
water_level_observations
```

The application initializes missing tables at backend startup. PostgreSQL is
also supported by setting `DATABASE_URL`.

### Backup

Stop writes briefly and copy the database:

```bash
systemctl --user stop kttv-backend.service
cp data/kttv.db "data/kttv-$(date +%Y%m%d-%H%M%S).db"
systemctl --user start kttv-backend.service
```

To restore, stop the backend, replace `data/kttv.db` with the selected backup,
and start the backend again.

An earlier source-code backup is available under:

```text
backups/20260610_134454/
```

## Dashboard Behavior

### Meteorology Tab

- Default selected range is the latest 72 hours
- The Apply button updates charts, station-list values, and map-marker values
- Sidebar and map filters remain synchronized
- Clicking a station in the sidebar centers the map on that station, highlights
  its marker, and opens its tooltip
- The map provides working zoom, show-all, refocus-selected, basemap-switch,
  and metric-scale controls
- Rain marker colors use the Vietnamese 24-hour reference classes: below
  16 mm, 16 to below 50 mm, 50 to below 100 mm, and at least 100 mm
- Map observation timestamps use the same source clock shown in the tables
- Station lists are sorted by descending rainfall
- Marker colors follow the displayed legend
- The overview explicitly represents the latest 24 hours
- The bottom table has:
  - rainfall for all stations
  - all available variables for meteorological stations
- CSV downloads use the applied time range

Only rainfall currently has a real upstream feed. Missing temperature, wind,
humidity, and pressure values are shown as unavailable rather than fabricated.

### Hydrology Tab

- The Apply button updates the chart and current station-list values
- Water levels are compared against BĐ1, BĐ2, and BĐ3
- The water-level chart uses a focused y-axis around observed values and alert
  thresholds instead of starting at zero
- The current-level card compares against the nearest alert threshold
- Differences include a sign, for example `-0.4 m` or `+1.2 m`
- A level above BĐ3 is reported relative to BĐ3
- Tables and statistics use one decimal place
- CSV downloads use the applied time range
- Table headers can be clicked to sort, columns can be resized, and numeric
  columns have consistent units and precision

### Alerts

Rain alerts are generated from cached real rainfall observations:

- 50 mm or more in 24 hours: large-rain warning
- 100 mm or more in 24 hours: exceptional-rain danger

No mock weather, water-level, or storm-track alert is generated.

## API Endpoints

The FastAPI service listens locally on `http://127.0.0.1:8001`.

```text
GET  /health
GET  /data-status
GET  /stations
GET  /hydrology-levels
GET  /weather
GET  /weather-series
GET  /water-levels
GET  /alerts
GET  /overview
GET  /storm-track
POST /sync-auto-stations
GET  /sync-auto-stations/status
POST /sync-hydrology-stations
GET  /sync-hydrology-stations/status
```

`GET /storm-track` currently returns an empty list because no approved real
storm-track source has been integrated.

Useful checks:

```bash
curl http://127.0.0.1:8001/health
curl http://127.0.0.1:8001/data-status
curl http://127.0.0.1:8001/sync-auto-stations/status
curl http://127.0.0.1:8001/sync-hydrology-stations/status
```

## Environment Variables

Supported variables:

```bash
KTTV_API_BASE_URL=http://127.0.0.1:8001
DATABASE_URL=sqlite:////absolute/path/to/kttv.db
KTTV_AUTO_STATION_API_URL=http://203.209.181.170:2018/API_TB/BTB/XUAT/solieu.php
KTTV_AUTO_STATION_SO_PHUT=60
KTTV_AUTO_STATION_TINH_TONG=1
KTTV_HYDROLOGY_API_URL=http://203.209.181.170:2018/data/ttb
```

If `DATABASE_URL` is omitted, the backend uses `data/kttv.db`.

The deployed systemd services currently set only:

```text
KTTV_API_BASE_URL=http://127.0.0.1:8001
PYTHONUNBUFFERED=1
```

Other values use application defaults. After changing a service file or
environment configuration, reload and restart:

```bash
systemctl --user daemon-reload
systemctl --user restart \
  kttv-backend.service \
  kttv-dashboard.service \
  kttv-tunnel.service
```

## Local Development

Requirements:

- Linux, macOS, or Windows with a suitable shell
- Python 3.12 recommended
- Internet access to the upstream APIs

Create a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Start FastAPI:

```bash
python3 -m uvicorn backend.main:app \
  --host 127.0.0.1 \
  --port 8001 \
  --reload
```

Start Streamlit in a second terminal:

```bash
KTTV_API_BASE_URL=http://127.0.0.1:8001 \
python3 -m streamlit run app/dashboard.py \
  --server.address 127.0.0.1 \
  --server.port 8501
```

Open:

```text
http://127.0.0.1:8501
```

## Laptop Deployment

The current laptop deployment uses user-level systemd services:

```text
kttv-backend.service
kttv-dashboard.service
kttv-tunnel.service
```

Install and start them:

```bash
chmod +x deploy/*.sh
./deploy/install-user-services.sh
```

The unit files currently contain laptop-specific paths:

```text
/home/pc5773/projects/kttv_web
/home/pc5773/miniforge3/bin/python3
```

Update `deploy/systemd/*.service` before using these files under another user,
Python installation, or project directory.

### Service Controls

Show status and the current public URL:

```bash
./deploy/status.sh
```

Start the backend and dashboard:

```bash
./deploy/start-local.sh
```

Start the public tunnel:

```bash
./deploy/start-tunnel.sh
```

Stop all services:

```bash
./deploy/stop.sh
```

Restart everything:

```bash
systemctl --user restart \
  kttv-backend.service \
  kttv-dashboard.service \
  kttv-tunnel.service
```

Restarting the tunnel normally creates a new public URL. Run
`./deploy/status.sh` after every restart.

### Logs

Follow backend logs:

```bash
journalctl --user -u kttv-backend.service -f
```

Follow dashboard logs:

```bash
journalctl --user -u kttv-dashboard.service -f
```

Follow tunnel logs:

```bash
journalctl --user -u kttv-tunnel.service -f
tail -f .runtime/tunnel.log
```

Show recent logs for all services:

```bash
journalctl --user \
  -u kttv-backend.service \
  -u kttv-dashboard.service \
  -u kttv-tunnel.service \
  --since "30 minutes ago"
```

### Startup After Reboot

The services are enabled and start when user `pc5773` logs in. The laptop must
remain powered on, logged in, and connected to the internet.

To allow user services to start at boot before login, an administrator must run:

```bash
sudo loginctl enable-linger pc5773
```

This requires the laptop's sudo password.

Disable boot-time lingering with:

```bash
sudo loginctl disable-linger pc5773
```

## Public Tunnel Limitations

The current tunnel is anonymous and uses `localhost.run`.

- The HTTPS URL is temporary
- The URL can change after reconnecting
- Availability depends on the third-party tunnel service
- The laptop and user service manager must remain running
- There is currently no application authentication

Anyone with the public URL can view the dashboard. Do not publish sensitive
data through this temporary deployment.

For a permanent production deployment, use a domain-controlled Cloudflare
Tunnel or deploy the application to a VPS behind Nginx/Caddy with TLS and
authentication.

## Troubleshooting

### Public URL Does Not Open

```bash
./deploy/status.sh
systemctl --user restart kttv-tunnel.service
sleep 8
./deploy/status.sh
```

Use the newly reported URL.

### Dashboard Is Running but Shows No Data

Check the API and cache:

```bash
curl http://127.0.0.1:8001/health
curl http://127.0.0.1:8001/data-status
curl http://127.0.0.1:8001/sync-auto-stations/status
curl http://127.0.0.1:8001/sync-hydrology-stations/status
```

Then inspect backend logs:

```bash
journalctl --user -u kttv-backend.service -n 100 --no-pager
```

### Port Already in Use

Check listeners:

```bash
ss -ltnp | grep -E ':8001|:8501'
```

Only the managed backend and dashboard should listen on these ports.

### Service File Changed but Behavior Did Not

```bash
systemctl --user daemon-reload
systemctl --user restart \
  kttv-backend.service \
  kttv-dashboard.service \
  kttv-tunnel.service
```

### Upstream API Is Unavailable

The app continues reading previously cached SQLite data. Check the displayed
freshness state and sync status before treating cached values as current.

## Verification

Basic local checks:

```bash
curl -f http://127.0.0.1:8001/health
curl -f http://127.0.0.1:8501
./deploy/status.sh
```

The expected deployment state is:

```text
backend    active
dashboard  active
tunnel     active
public URL https://<temporary-id>.lhr.life
```

## Next Production Improvements

1. Add authentication before sharing the dashboard broadly.
2. Replace the anonymous tunnel with a stable domain and managed tunnel.
3. Add a scheduled ingestion worker independent of dashboard page loads.
4. Add automated SQLite backups and retention.
5. Integrate approved real APIs for full meteorological variables.
6. Integrate an official real-time storm-track source.
7. Add automated backend and frontend regression tests.
