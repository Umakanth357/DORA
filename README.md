# DORA Metrics Platform

A reusable, open-source DORA metrics platform. Runs on AWS T3.medium with one command.

## Stack
| Layer | Tool |
|---|---|
| Connector Orchestrator | Apache DevLake |
| SCM / CI/CD (V1) | GitHub + GitHub Actions |
| APM | Prometheus + Node Exporter |
| ITSM (V1) | PostgreSQL table (ServiceNow in V2) |
| Database | PostgreSQL 15 |
| Dashboard | Grafana |
| Dummy Data | Python + Faker |
| Orchestration | Docker Compose |

---

## AWS Setup

1. Launch **T3.medium** (4GB RAM), Ubuntu 22.04
2. Open Security Group ports: 22, 3000, 4000, 8080, 9090, 9091
3. SSH in and install Docker:

```bash
sudo apt update && sudo apt install -y docker.io docker-compose-plugin
sudo usermod -aG docker $USER
newgrp docker
```

---

## Start the Platform

```bash
# 1. Clone / upload this folder to your EC2
# 2. Copy env file
cp .env.example .env

# 3. Edit passwords (optional for demo)
nano .env

# 4. Start everything
docker compose up -d

# 5. Watch seeder run (takes ~60 seconds)
docker logs -f dora-dummy-seeder
```

---

## Access URLs

| Service | URL | Credentials |
|---|---|---|
| Grafana Dashboard | http://YOUR_EC2_IP:3000 | admin / admin123 |
| DevLake Config UI | http://YOUR_EC2_IP:4000 | (no auth) |
| DevLake API | http://YOUR_EC2_IP:8080 | (no auth) |
| Prometheus | http://YOUR_EC2_IP:9090 | (no auth) |
| Pushgateway | http://YOUR_EC2_IP:9091 | (no auth) |

---

## Grafana DORA Dashboard Setup

1. Open Grafana → http://YOUR_EC2_IP:3000
2. Go to Dashboards → Import
3. Import DevLake's official DORA dashboard:
   - Dashboard ID: **19047** (DevLake DORA on Grafana.com)
   - Select datasource: **DORA-Postgres**
4. Done — all 4 metrics populated from dummy data

---

## Connecting Real GitHub (V2)

1. Open DevLake UI → http://YOUR_EC2_IP:4000
2. Connections → Add Connection → GitHub
3. Paste your Personal Access Token
4. Select repos
5. Set sync schedule
6. Stop the dummy seeder: `docker compose stop dummy-data-seeder`

**Zero changes** to Postgres schema, Grafana, or Prometheus.

---

## Adding More Tools (V2+)

| Tool | How |
|---|---|
| GitLab | DevLake UI → Add Connection → GitLab |
| Bitbucket | DevLake UI → Add Connection → Bitbucket |
| Jenkins | DevLake UI → Add Connection → Jenkins |
| ServiceNow | Edit `connectors/github_connector.py` → implement ServiceNowConnector |
| PagerDuty | DevLake UI → Add Connection → PagerDuty |

---

## File Structure

```
.
├── docker-compose.yml          # Main orchestration
├── .env.example                # Environment variables template
├── prometheus/
│   └── prometheus.yml          # Scrape config
├── grafana/
│   └── provisioning/
│       ├── datasources/        # Auto-wired Postgres + Prometheus
│       └── dashboards/         # Auto-loaded dashboards
├── init-db/
│   └── 01_schema.sql          # All tables + views + indexes
├── fake-apm/
│   ├── Dockerfile
│   ├── fake_apm.py            # Simulates error rate, latency, uptime
│   └── requirements.txt
└── dummy-data/
    ├── Dockerfile
    ├── seed.py                # Generates 90 days of DORA data
    ├── requirements.txt
    └── connectors/
        └── github_connector.py  # V2 real GitHub + stubs for GitLab, ServiceNow
```

---

## Stop / Start

```bash
# Stop (preserves all data in volumes)
docker compose stop

# Start again
docker compose start

# Full reset (deletes all data)
docker compose down -v
docker compose up -d
```
