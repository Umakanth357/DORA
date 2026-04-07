"""
seed.py
============================================================
DORA Metrics Platform — Dummy Data Seeder

Generates 90 days of realistic data across:
  - scm_commits          (GitHub-shaped)
  - scm_pull_requests    (GitHub-shaped)
  - cicd_pipeline_runs   (GitHub Actions-shaped)
  - itsm_incidents       (ServiceNow-shaped schema, simulated data)
  - dora_metrics         (final calculated table Grafana reads)

EXTENSIBILITY:
  This script uses the same BaseConnector interface as real connectors.
  To switch to real GitHub data:
    1. Set USE_REAL_GITHUB=true in environment
    2. Set GITHUB_TOKEN and GITHUB_REPOS
    3. The DummyConnector is swapped for GitHubConnector
    4. Everything else (DB writes, DORA calc) stays identical.
============================================================
"""

import os
import sys
import random
import hashlib
import psycopg2
from datetime import datetime, timedelta, timezone
from faker import Faker
from prometheus_client import CollectorRegistry, Gauge, push_to_gateway

# ----------------------------------------------------------------
# CONFIG
# ----------------------------------------------------------------
DB_CONFIG = {
    "host":     os.environ.get("POSTGRES_HOST", "postgres"),
    "port":     int(os.environ.get("POSTGRES_PORT", 5432)),
    "dbname":   os.environ.get("POSTGRES_DB", "doradb"),
    "user":     os.environ.get("POSTGRES_USER", "dora"),
    "password": os.environ.get("POSTGRES_PASSWORD", "dorapassword"),
}

PUSHGATEWAY_URL     = os.environ.get("PUSHGATEWAY_URL", "http://pushgateway:9091")
DAYS_OF_HISTORY     = int(os.environ.get("DAYS_OF_HISTORY", 90))
SEED_RANDOM         = os.environ.get("SEED_RANDOM", "false").lower() == "true"
CFR_TARGET_PERCENT  = float(os.environ.get("CFR_TARGET_PERCENT", 10)) / 100
CYCLE_TIME_MIN_HRS  = float(os.environ.get("CYCLE_TIME_MIN_HRS", 4))
CYCLE_TIME_MAX_HRS  = float(os.environ.get("CYCLE_TIME_MAX_HRS", 120))
MTTR_MIN_MINS       = int(os.environ.get("MTTR_MIN_MINS", 30))
MTTR_MAX_MINS       = int(os.environ.get("MTTR_MAX_MINS", 1440))
DEPLOY_FREQ_MIN     = int(os.environ.get("DEPLOY_FREQ_MIN_PER_DAY", 1))
DEPLOY_FREQ_MAX     = int(os.environ.get("DEPLOY_FREQ_MAX_PER_DAY", 5))

if not SEED_RANDOM:
    random.seed(42)
    fake = Faker()
    Faker.seed(42)
else:
    fake = Faker()

# ----------------------------------------------------------------
# CONNECTOR INTERFACE
# This is the contract every connector (real or dummy) must follow.
# Swap DummyConnector for GitHubConnector and nothing else changes.
# ----------------------------------------------------------------

class BaseConnector:
    """All connectors implement this interface."""
    def authenticate(self, credentials: dict): raise NotImplementedError
    def fetch_commits(self, since: datetime, until: datetime) -> list: raise NotImplementedError
    def fetch_pull_requests(self, since: datetime, until: datetime) -> list: raise NotImplementedError
    def fetch_pipeline_runs(self, since: datetime, until: datetime) -> list: raise NotImplementedError
    def fetch_incidents(self, since: datetime, until: datetime) -> list: raise NotImplementedError


class DummyConnector(BaseConnector):
    """
    Generates fake data that mirrors real tool API shapes.
    Output schema is identical to GitHubConnector, GitLabConnector etc.
    """

    REPOS = [
        {"id": "repo-payment",      "name": "payment-service"},
        {"id": "repo-auth",         "name": "auth-service"},
        {"id": "repo-order",        "name": "order-service"},
        {"id": "repo-notification", "name": "notification-service"},
    ]
    SERVICES = [r["name"] for r in REPOS]
    ENVS = ["production"]  # We only track prod deploys for DORA

    def authenticate(self, credentials: dict):
        print("[DummyConnector] No auth needed for dummy data.")

    def _sha(self, seed: str) -> str:
        return hashlib.sha1(seed.encode()).hexdigest()

    def fetch_commits(self, since: datetime, until: datetime) -> list:
        commits = []
        current = since
        while current <= until:
            # 2-8 commits per day per repo
            for repo in self.REPOS:
                for i in range(random.randint(2, 8)):
                    offset_mins = random.randint(0, 1380)
                    committed_at = current + timedelta(minutes=offset_mins)
                    commits.append({
                        "commit_sha":    self._sha(f"{repo['id']}-{committed_at}-{i}"),
                        "repo_id":       repo["id"],
                        "repo_name":     repo["name"],
                        "author_name":   fake.name(),
                        "author_email":  fake.email(),
                        "commit_message": fake.sentence(nb_words=6),
                        "committed_at":  committed_at.replace(tzinfo=timezone.utc),
                        "source_tool":   "dummy_github",
                    })
            current += timedelta(days=1)
        return commits

    def fetch_pull_requests(self, since: datetime, until: datetime) -> list:
        prs = []
        current = since
        pr_counter = 1000
        while current <= until:
            for repo in self.REPOS:
                # 1-3 PRs per day per repo
                for i in range(random.randint(1, 3)):
                    pr_created = current + timedelta(minutes=random.randint(60, 480))
                    review_hours = random.uniform(1, 24)
                    pr_merged = pr_created + timedelta(hours=review_hours)
                    if pr_merged > until:
                        pr_merged = None
                        status = "open"
                    else:
                        status = "merged"
                    pr_counter += 1
                    prs.append({
                        "pr_id":        f"PR-{pr_counter}",
                        "repo_id":      repo["id"],
                        "repo_name":    repo["name"],
                        "title":        f"feat: {fake.bs()}",
                        "author_name":  fake.name(),
                        "base_branch":  "main",
                        "head_branch":  f"feature/{fake.slug()}",
                        "pr_created_at": pr_created.replace(tzinfo=timezone.utc),
                        "pr_merged_at":  pr_merged.replace(tzinfo=timezone.utc) if pr_merged else None,
                        "pr_closed_at":  pr_merged.replace(tzinfo=timezone.utc) if pr_merged else None,
                        "status":        status,
                        "source_tool":   "dummy_github",
                    })
            current += timedelta(days=1)
        return prs

    def fetch_pipeline_runs(self, since: datetime, until: datetime) -> list:
        pipelines = []
        current = since
        run_counter = 5000
        while current <= until:
            for repo in self.REPOS:
                n_deploys = random.randint(DEPLOY_FREQ_MIN, DEPLOY_FREQ_MAX)
                for i in range(n_deploys):
                    triggered = current + timedelta(
                        hours=random.uniform(8, 20),
                        minutes=random.randint(0, 59)
                    )
                    duration_secs = random.randint(120, 900)
                    finished = triggered + timedelta(seconds=duration_secs)
                    # ~90% success rate
                    status = "success" if random.random() > 0.10 else "failure"
                    run_counter += 1
                    pipelines.append({
                        "pipeline_run_id": f"run-{run_counter}",
                        "repo_id":         repo["id"],
                        "repo_name":       repo["name"],
                        "branch":          "main",
                        "commit_sha":      self._sha(f"deploy-{run_counter}"),
                        "pipeline_name":   f"{repo['name']}-deploy",
                        "environment":     "production",
                        "status":          status,
                        "triggered_at":    triggered.replace(tzinfo=timezone.utc),
                        "finished_at":     finished.replace(tzinfo=timezone.utc),
                        "duration_seconds": duration_secs,
                        "is_deploy":       True,
                        "source_tool":     "dummy_github_actions",
                    })
            current += timedelta(days=1)
        return pipelines

    def fetch_incidents(self, since: datetime, until: datetime) -> list:
        """
        Incidents are generated AFTER pipelines so we can link
        deploy-caused incidents to actual pipeline run IDs.
        """
        return []  # Incidents are generated in seed.py after pipelines are inserted


# ----------------------------------------------------------------
# DATABASE WRITER
# ----------------------------------------------------------------

class DoraDBWriter:
    def __init__(self, config: dict):
        self.conn = psycopg2.connect(**config)
        self.conn.autocommit = False

    def write_commits(self, commits: list):
        with self.conn.cursor() as cur:
            for c in commits:
                cur.execute("""
                    INSERT INTO scm_commits
                        (commit_sha, repo_id, repo_name, author_name, author_email,
                         commit_message, committed_at, source_tool)
                    VALUES (%(commit_sha)s, %(repo_id)s, %(repo_name)s, %(author_name)s,
                            %(author_email)s, %(commit_message)s, %(committed_at)s, %(source_tool)s)
                    ON CONFLICT (commit_sha) DO NOTHING
                """, c)
        self.conn.commit()
        print(f"  ✓ Wrote {len(commits)} commits")

    def write_pull_requests(self, prs: list):
        with self.conn.cursor() as cur:
            for pr in prs:
                cur.execute("""
                    INSERT INTO scm_pull_requests
                        (pr_id, repo_id, repo_name, title, author_name, base_branch,
                         head_branch, pr_created_at, pr_merged_at, pr_closed_at,
                         status, source_tool)
                    VALUES (%(pr_id)s, %(repo_id)s, %(repo_name)s, %(title)s, %(author_name)s,
                            %(base_branch)s, %(head_branch)s, %(pr_created_at)s,
                            %(pr_merged_at)s, %(pr_closed_at)s, %(status)s, %(source_tool)s)
                    ON CONFLICT DO NOTHING
                """, pr)
        self.conn.commit()
        print(f"  ✓ Wrote {len(prs)} pull requests")

    def write_pipeline_runs(self, runs: list):
        with self.conn.cursor() as cur:
            for r in runs:
                cur.execute("""
                    INSERT INTO cicd_pipeline_runs
                        (pipeline_run_id, repo_id, repo_name, branch, commit_sha,
                         pipeline_name, environment, status, triggered_at,
                         finished_at, duration_seconds, is_deploy, source_tool)
                    VALUES (%(pipeline_run_id)s, %(repo_id)s, %(repo_name)s, %(branch)s,
                            %(commit_sha)s, %(pipeline_name)s, %(environment)s, %(status)s,
                            %(triggered_at)s, %(finished_at)s, %(duration_seconds)s,
                            %(is_deploy)s, %(source_tool)s)
                    ON CONFLICT (pipeline_run_id) DO NOTHING
                """, r)
        self.conn.commit()
        print(f"  ✓ Wrote {len(runs)} pipeline runs")

    def write_incidents(self, incidents: list):
        with self.conn.cursor() as cur:
            for inc in incidents:
                cur.execute("""
                    INSERT INTO itsm_incidents
                        (incident_id, title, severity, service_name, app_id,
                         linked_pipeline_run, linked_commit_sha, is_deploy_caused,
                         opened_at, resolved_at, mttr_minutes, source_tool)
                    VALUES (%(incident_id)s, %(title)s, %(severity)s, %(service_name)s,
                            %(app_id)s, %(linked_pipeline_run)s, %(linked_commit_sha)s,
                            %(is_deploy_caused)s, %(opened_at)s, %(resolved_at)s,
                            %(mttr_minutes)s, %(source_tool)s)
                    ON CONFLICT (incident_id) DO NOTHING
                """, inc)
        self.conn.commit()
        print(f"  ✓ Wrote {len(incidents)} incidents")

    def write_dora_metrics(self, metrics: list):
        with self.conn.cursor() as cur:
            for m in metrics:
                cur.execute("""
                    INSERT INTO dora_metrics
                        (deployment_id, repo_id, repo_name, environment,
                         first_commit_at, deployed_at, lead_time_hours,
                         deploy_success, incident_id, incident_opened_at,
                         incident_resolved_at, mttr_minutes, caused_incident,
                         source_scm, source_cicd, source_itsm)
                    VALUES (%(deployment_id)s, %(repo_id)s, %(repo_name)s, %(environment)s,
                            %(first_commit_at)s, %(deployed_at)s, %(lead_time_hours)s,
                            %(deploy_success)s, %(incident_id)s, %(incident_opened_at)s,
                            %(incident_resolved_at)s, %(mttr_minutes)s, %(caused_incident)s,
                            %(source_scm)s, %(source_cicd)s, %(source_itsm)s)
                    ON CONFLICT (deployment_id) DO NOTHING
                """, m)
        self.conn.commit()
        print(f"  ✓ Wrote {len(metrics)} DORA metric rows")

    def get_pipeline_runs(self) -> list:
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT pipeline_run_id, repo_id, repo_name, commit_sha,
                       triggered_at, finished_at, status, environment
                FROM cicd_pipeline_runs
                WHERE is_deploy = TRUE AND status = 'success'
                ORDER BY triggered_at
            """)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def get_first_commit_time(self, repo_id: str, before: datetime) -> datetime:
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT MIN(committed_at)
                FROM scm_commits
                WHERE repo_id = %s AND committed_at <= %s
            """, (repo_id, before))
            result = cur.fetchone()[0]
            return result


# ----------------------------------------------------------------
# DORA CALCULATOR
# Computes all 4 metrics and builds the dora_metrics rows
# ----------------------------------------------------------------

def calculate_dora_metrics(writer: DoraDBWriter, connector: DummyConnector) -> list:
    """
    For each successful deployment:
    1. Lead Time = deployed_at - first commit before this deploy
    2. Deploy Frequency = just count rows (Grafana aggregates)
    3. CFR = mark ~CFR_TARGET_PERCENT of deploys as incident-causing
    4. MTTR = generate incident for those flagged deploys
    """
    print("\n[DORA Calculator] Building DORA metrics table...")
    pipeline_runs = writer.get_pipeline_runs()
    dora_rows = []
    incidents_to_write = []
    inc_counter = 2000

    for run in pipeline_runs:
        deployed_at = run["finished_at"]
        if deployed_at.tzinfo is None:
            deployed_at = deployed_at.replace(tzinfo=timezone.utc)

        first_commit = writer.get_first_commit_time(run["repo_id"], deployed_at)
        if first_commit:
            if first_commit.tzinfo is None:
                first_commit = first_commit.replace(tzinfo=timezone.utc)
            lead_time_hours = (deployed_at - first_commit).total_seconds() / 3600
            # Cap at cycle time max to keep realistic
            lead_time_hours = min(lead_time_hours, CYCLE_TIME_MAX_HRS)
            lead_time_hours = max(lead_time_hours, CYCLE_TIME_MIN_HRS / 4)
        else:
            lead_time_hours = random.uniform(CYCLE_TIME_MIN_HRS, CYCLE_TIME_MAX_HRS)
            first_commit = deployed_at - timedelta(hours=lead_time_hours)

        # CFR: randomly flag some deploys as failure-causing
        caused_incident = random.random() < CFR_TARGET_PERCENT
        incident_id = None
        incident_opened_at = None
        incident_resolved_at = None
        mttr_minutes = None

        if caused_incident:
            inc_counter += 1
            # Incident opens shortly after deploy (detection lag)
            detection_lag_mins = random.randint(5, 60)
            incident_opened_at = deployed_at + timedelta(minutes=detection_lag_mins)
            mttr_minutes = random.randint(MTTR_MIN_MINS, MTTR_MAX_MINS)
            incident_resolved_at = incident_opened_at + timedelta(minutes=mttr_minutes)
            incident_id = f"INC-{inc_counter}"
            severity = random.choice(["P1", "P2", "P2", "P3"])  # weighted toward P2

            incidents_to_write.append({
                "incident_id":         incident_id,
                "title":               f"Service degradation after deploy {run['pipeline_run_id']}",
                "severity":            severity,
                "service_name":        run["repo_name"],
                "app_id":              run["repo_id"],
                "linked_pipeline_run": run["pipeline_run_id"],
                "linked_commit_sha":   run["commit_sha"],
                "is_deploy_caused":    True,
                "opened_at":           incident_opened_at,
                "resolved_at":         incident_resolved_at,
                "mttr_minutes":        mttr_minutes,
                "source_tool":         "simulated",  # V2: change to 'servicenow'
            })

        dora_rows.append({
            "deployment_id":        run["pipeline_run_id"],
            "repo_id":              run["repo_id"],
            "repo_name":            run["repo_name"],
            "environment":          run["environment"],
            "first_commit_at":      first_commit,
            "deployed_at":          deployed_at,
            "lead_time_hours":      round(lead_time_hours, 2),
            "deploy_success":       True,
            "incident_id":          incident_id,
            "incident_opened_at":   incident_opened_at,
            "incident_resolved_at": incident_resolved_at,
            "mttr_minutes":         mttr_minutes,
            "caused_incident":      caused_incident,
            "source_scm":           "dummy_github",
            "source_cicd":          "dummy_github_actions",
            "source_itsm":          "simulated",
        })

    writer.write_incidents(incidents_to_write)
    writer.write_dora_metrics(dora_rows)
    return dora_rows


# ----------------------------------------------------------------
# PROMETHEUS HISTORICAL PUSH
# Pushes 90 days of APM history to Pushgateway for Grafana APM panels
# ----------------------------------------------------------------

def push_historical_apm(dora_rows: list):
    print("\n[APM Pusher] Pushing historical APM metrics to Pushgateway...")
    registry = CollectorRegistry()
    incident_count = Gauge(
        "app_historical_incident_count",
        "Total incidents over history",
        ["service"],
        registry=registry
    )
    avg_mttr = Gauge(
        "app_historical_avg_mttr_minutes",
        "Average MTTR over history",
        ["service"],
        registry=registry
    )
    total_deploys = Gauge(
        "app_historical_total_deploys",
        "Total deployments over history",
        ["service"],
        registry=registry
    )
    cfr_gauge = Gauge(
        "app_historical_cfr_percent",
        "Change Failure Rate % over history",
        ["service"],
        registry=registry
    )

    # Aggregate by service
    services = {}
    for row in dora_rows:
        svc = row["repo_name"]
        if svc not in services:
            services[svc] = {"deploys": 0, "failures": 0, "mttrs": []}
        services[svc]["deploys"] += 1
        if row["caused_incident"]:
            services[svc]["failures"] += 1
            if row["mttr_minutes"]:
                services[svc]["mttrs"].append(row["mttr_minutes"])

    for svc, stats in services.items():
        incident_count.labels(service=svc).set(stats["failures"])
        total_deploys.labels(service=svc).set(stats["deploys"])
        avg_mttr_val = sum(stats["mttrs"]) / len(stats["mttrs"]) if stats["mttrs"] else 0
        avg_mttr.labels(service=svc).set(avg_mttr_val)
        cfr_val = 100.0 * stats["failures"] / stats["deploys"] if stats["deploys"] else 0
        cfr_gauge.labels(service=svc).set(round(cfr_val, 2))

    try:
        push_to_gateway(PUSHGATEWAY_URL, job="dora-historical-apm", registry=registry)
        print("  ✓ Historical APM metrics pushed to Pushgateway")
    except Exception as e:
        print(f"  ✗ Pushgateway push failed: {e} (APM metrics skipped)")


# ----------------------------------------------------------------
# MAIN
# ----------------------------------------------------------------

def main():
    print("=" * 60)
    print("DORA Metrics Platform — Dummy Data Seeder")
    print(f"  Days of history : {DAYS_OF_HISTORY}")
    print(f"  CFR target      : {CFR_TARGET_PERCENT * 100:.0f}%")
    print(f"  Deterministic   : {not SEED_RANDOM}")
    print("=" * 60)

    until = datetime.now(tz=timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    since = until - timedelta(days=DAYS_OF_HISTORY)

    print(f"\n[Range] {since.date()} → {until.date()}")

    # Step 1: Init connector (swap this for GitHubConnector in V2)
    connector = DummyConnector()
    connector.authenticate({})

    # Step 2: Connect to DB
    print("\n[DB] Connecting to Postgres...")
    writer = DoraDBWriter(DB_CONFIG)
    print("  ✓ Connected")

    # Step 3: Generate and write source data
    print("\n[SCM] Generating commits...")
    commits = connector.fetch_commits(since, until)
    writer.write_commits(commits)

    print("\n[SCM] Generating pull requests...")
    prs = connector.fetch_pull_requests(since, until)
    writer.write_pull_requests(prs)

    print("\n[CI/CD] Generating pipeline runs...")
    runs = connector.fetch_pipeline_runs(since, until)
    writer.write_pipeline_runs(runs)

    # Step 4: Calculate DORA metrics (also generates incidents)
    dora_rows = calculate_dora_metrics(writer, connector)

    # Step 5: Push APM summary to Prometheus
    push_historical_apm(dora_rows)

    print("\n" + "=" * 60)
    print("✅ Seeding complete.")
    print(f"   Commits      : {len(commits)}")
    print(f"   PRs          : {len(prs)}")
    print(f"   Pipelines    : {len(runs)}")
    print(f"   DORA rows    : {len(dora_rows)}")
    print(f"   Incidents    : {len([r for r in dora_rows if r['caused_incident']])}")
    print("=" * 60)


if __name__ == "__main__":
    import time
    time.sleep(15)  # Wait for Postgres to be fully ready
    main()
