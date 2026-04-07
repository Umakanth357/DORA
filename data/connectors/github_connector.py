"""
connectors/github_connector.py
============================================================
V2 Real GitHub Connector
Implements the same BaseConnector interface as DummyConnector.
To activate: set USE_REAL_GITHUB=true in docker-compose env
and set GITHUB_TOKEN + GITHUB_REPOS.

Zero changes needed to seed.py, DB schema, or Grafana dashboards.
============================================================
"""

import os
import requests
from datetime import datetime, timezone
from seed import BaseConnector   # Same interface


class GitHubConnector(BaseConnector):
    """
    Pulls real data from GitHub REST API v3.
    Auth: Personal Access Token (classic) or Fine-grained token.
    Scopes needed: repo (read), workflow (read)
    """

    BASE_URL = "https://api.github.com"

    def authenticate(self, credentials: dict):
        self.token = credentials.get("token") or os.environ.get("GITHUB_TOKEN")
        self.repos = credentials.get("repos") or os.environ.get("GITHUB_REPOS", "").split(",")
        self.headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28"
        }
        print(f"[GitHubConnector] Authenticated. Watching repos: {self.repos}")

    def _get(self, path: str, params: dict = None) -> list:
        results = []
        url = f"{self.BASE_URL}{path}"
        while url:
            resp = requests.get(url, headers=self.headers, params=params)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, list):
                results.extend(data)
            else:
                return data
            # Handle pagination
            url = resp.links.get("next", {}).get("url")
            params = None  # Only use params on first request
        return results

    def fetch_commits(self, since: datetime, until: datetime) -> list:
        commits = []
        for repo in self.repos:
            owner, repo_name = repo.strip().split("/")
            raw = self._get(f"/repos/{owner}/{repo_name}/commits", params={
                "since": since.isoformat(),
                "until": until.isoformat(),
                "per_page": 100
            })
            for c in raw:
                commits.append({
                    "commit_sha":     c["sha"],
                    "repo_id":        f"github-{owner}-{repo_name}",
                    "repo_name":      repo_name,
                    "author_name":    c["commit"]["author"]["name"],
                    "author_email":   c["commit"]["author"]["email"],
                    "commit_message": c["commit"]["message"][:500],
                    "committed_at":   datetime.fromisoformat(
                        c["commit"]["author"]["date"].replace("Z", "+00:00")
                    ),
                    "source_tool": "github",
                })
        return commits

    def fetch_pull_requests(self, since: datetime, until: datetime) -> list:
        prs = []
        for repo in self.repos:
            owner, repo_name = repo.strip().split("/")
            raw = self._get(f"/repos/{owner}/{repo_name}/pulls", params={
                "state": "all",
                "sort": "updated",
                "direction": "desc",
                "per_page": 100
            })
            for pr in raw:
                created = datetime.fromisoformat(pr["created_at"].replace("Z", "+00:00"))
                if created < since or created > until:
                    continue
                merged_at = None
                if pr.get("merged_at"):
                    merged_at = datetime.fromisoformat(pr["merged_at"].replace("Z", "+00:00"))
                prs.append({
                    "pr_id":          f"PR-{pr['number']}",
                    "repo_id":        f"github-{owner}-{repo_name}",
                    "repo_name":      repo_name,
                    "title":          pr["title"],
                    "author_name":    pr["user"]["login"],
                    "base_branch":    pr["base"]["ref"],
                    "head_branch":    pr["head"]["ref"],
                    "pr_created_at":  created,
                    "pr_merged_at":   merged_at,
                    "pr_closed_at":   merged_at,
                    "status":         pr["state"],
                    "source_tool":    "github",
                })
        return prs

    def fetch_pipeline_runs(self, since: datetime, until: datetime) -> list:
        runs = []
        for repo in self.repos:
            owner, repo_name = repo.strip().split("/")
            raw = self._get(f"/repos/{owner}/{repo_name}/actions/runs", params={
                "per_page": 100,
                "created": f"{since.date()}..{until.date()}"
            })
            items = raw if isinstance(raw, list) else raw.get("workflow_runs", [])
            for run in items:
                triggered = datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
                finished = None
                if run.get("updated_at"):
                    finished = datetime.fromisoformat(run["updated_at"].replace("Z", "+00:00"))
                duration = int((finished - triggered).total_seconds()) if finished else None
                runs.append({
                    "pipeline_run_id": f"ghrun-{run['id']}",
                    "repo_id":         f"github-{owner}-{repo_name}",
                    "repo_name":       repo_name,
                    "branch":          run["head_branch"],
                    "commit_sha":      run["head_sha"],
                    "pipeline_name":   run["name"],
                    "environment":     "production",
                    "status":          "success" if run["conclusion"] == "success" else "failure",
                    "triggered_at":    triggered,
                    "finished_at":     finished,
                    "duration_seconds": duration,
                    "is_deploy":       True,
                    "source_tool":     "github_actions",
                })
        return runs

    def fetch_incidents(self, since: datetime, until: datetime) -> list:
        # GitHub has no native incident API
        # V2: Wire this to PagerDuty or ServiceNow connector
        return []


# ============================================================
# GitLab Connector Stub (pattern to follow)
# ============================================================
class GitLabConnector(BaseConnector):
    """
    V2: Implement same interface using GitLab REST API.
    Auth: Personal Access Token or OAuth2
    Base URL: https://gitlab.com/api/v4
    """
    def authenticate(self, credentials): pass
    def fetch_commits(self, since, until): return []
    def fetch_pull_requests(self, since, until): return []   # MRs in GitLab
    def fetch_pipeline_runs(self, since, until): return []
    def fetch_incidents(self, since, until): return []


# ============================================================
# ServiceNow Connector Stub
# ============================================================
class ServiceNowConnector(BaseConnector):
    """
    V2: Implement ITSM incidents from ServiceNow.
    Auth: OAuth2 client credentials
    Base URL: https://{instance}.service-now.com/api/now
    """
    def authenticate(self, credentials): pass
    def fetch_commits(self, since, until): return []
    def fetch_pull_requests(self, since, until): return []
    def fetch_pipeline_runs(self, since, until): return []
    def fetch_incidents(self, since, until): return []
        # GET /api/now/table/incident
        # ?sysparm_query=opened_at>={since}&sysparm_fields=...
