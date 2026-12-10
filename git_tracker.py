#!/usr/bin/env python3
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests


class GitTracker:
    def __init__(self):
        self.base_dir = Path(__file__).resolve().parent
        self.readme_path = self.base_dir / "README.md"
        self.analytics_path = self.base_dir / "analytics.json"
        self.svg_path = self.base_dir / "activity-graph.svg"
        self.token = self._resolve_token()
        self.repo = self._resolve_repository()
        self.username = self.repo.split("/")[0] if "/" in self.repo else "dripar-webkul"
        self.headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        self.data = {}

    def _resolve_token(self):
        token = os.environ.get("GITHUB_TOKEN", "").strip()
        if token:
            return token
        for gh_bin in ("gh", "/home/users/dripar.gupta/bin/gh"):
            try:
                return subprocess.check_output(
                    [gh_bin, "auth", "token"],
                    stderr=subprocess.DEVNULL,
                    text=True,
                ).strip()
            except Exception:
                continue
        return ""

    def _resolve_repository(self):
        repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
        if repo:
            return repo
        try:
            remote_url = subprocess.check_output(
                ["git", "-C", str(self.base_dir), "remote", "get-url", "origin"],
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
            match = re.search(r"github\.com[:/]([^/]+/[^/.]+?)(?:\.git)?$", remote_url)
            if match:
                return match.group(1)
        except Exception:
            pass
        return "dripar-webkul/dripar-webkul"

    def _search_count(self, query):
        url = f"https://api.github.com/search/issues?q={query}"
        resp = requests.get(url, headers=self.headers, timeout=15)
        resp.raise_for_status()
        return resp.json().get("total_count", 0)

    def fetch_graphql_analytics(self):
        now = datetime.now(timezone.utc)
        today_str = now.strftime("%Y-%m-%d")
        today_from = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        week_from = (now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()

        query = """
        query($login: String!, $todayFrom: DateTime!, $weekFrom: DateTime!) {
          user(login: $login) {
            today: contributionsCollection(from: $todayFrom) {
              totalCommitContributions
              totalPullRequestContributions
              totalPullRequestReviewContributions
              totalIssueContributions
            }
            week: contributionsCollection(from: $weekFrom) {
              totalCommitContributions
              totalPullRequestContributions
              totalPullRequestReviewContributions
              totalIssueContributions
            }
            year: contributionsCollection {
              totalCommitContributions
              totalPullRequestContributions
              totalPullRequestReviewContributions
              totalIssueContributions
              contributionCalendar {
                totalContributions
                weeks {
                  contributionDays {
                    date
                    contributionCount
                  }
                }
              }
              commitContributionsByRepository(maxRepositories: 50) {
                repository {
                  nameWithOwner
                  url
                  stargazerCount
                  forkCount
                  primaryLanguage { name }
                  pushedAt
                }
                contributions {
                  totalCount
                }
              }
              pullRequestContributionsByRepository(maxRepositories: 50) {
                repository {
                  nameWithOwner
                  url
                  stargazerCount
                  forkCount
                  primaryLanguage { name }
                  pushedAt
                }
                contributions {
                  totalCount
                }
              }
              pullRequestReviewContributionsByRepository(maxRepositories: 50) {
                repository {
                  nameWithOwner
                  url
                  stargazerCount
                  forkCount
                  primaryLanguage { name }
                  pushedAt
                }
                contributions {
                  totalCount
                }
              }
            }
            repositories(first: 100, ownerAffiliations: OWNER, orderBy: {field: STARGAZERS, direction: DESC}) {
              totalCount
              nodes {
                nameWithOwner
                isFork
                stargazerCount
                forkCount
                primaryLanguage { name }
                pushedAt
                url
              }
            }
            repositoriesContributedTo(first: 100, contributionTypes: [COMMIT, PULL_REQUEST, PULL_REQUEST_REVIEW]) {
              totalCount
              nodes {
                nameWithOwner
                stargazerCount
                forkCount
                primaryLanguage { name }
                pushedAt
                url
              }
            }
            pullRequests(first: 15, orderBy: {field: CREATED_AT, direction: DESC}) {
              nodes {
                title
                url
                state
                createdAt
                mergedAt
                repository { nameWithOwner }
              }
            }
            followers { totalCount }
            following { totalCount }
          }
        }
        """

        resp = requests.post(
            "https://api.github.com/graphql",
            json={
                "query": query,
                "variables": {
                    "login": self.username,
                    "todayFrom": today_from,
                    "weekFrom": week_from,
                },
            },
            headers=self.headers,
            timeout=20,
        )
        resp.raise_for_status()
        payload = resp.json()
        if "errors" in payload:
            raise RuntimeError(f"GraphQL errors: {payload['errors']}")

        user = payload["data"]["user"]
        calendar_weeks = user["year"]["contributionCalendar"]["weeks"]
        days = [d for w in calendar_weeks for d in w["contributionDays"]]
        days_sorted = sorted(days, key=lambda x: x["date"])

        current_streak = 0
        for d in reversed(days_sorted):
            if d["date"] == today_str and d["contributionCount"] == 0:
                continue
            if d["contributionCount"] > 0:
                current_streak += 1
            else:
                break

        longest_streak = 0
        running = 0
        for d in days_sorted:
            if d["contributionCount"] > 0:
                running += 1
                longest_streak = max(longest_streak, running)
            else:
                running = 0

        best_day = max(days_sorted, key=lambda x: x["contributionCount"], default={"date": today_str, "contributionCount": 0})
        last_7_days = days_sorted[-7:]
        last_30_days = days_sorted[-30:]
        last_30_total = sum(d["contributionCount"] for d in last_30_days)

        repos_data = user["repositories"]["nodes"]
        total_stars = sum(r["stargazerCount"] for r in repos_data)
        owned_source = sum(1 for r in repos_data if not r["isFork"])
        owned_forks = sum(1 for r in repos_data if r["isFork"])

        repo_map = {}

        def ensure_repo(repo_node, is_owned=False, is_fork=False):
            name = repo_node["nameWithOwner"]
            if name not in repo_map:
                lang = repo_node.get("primaryLanguage") or {}
                pushed = repo_node.get("pushedAt") or ""
                repo_map[name] = {
                    "name": name,
                    "url": repo_node["url"],
                    "language": lang.get("name", "—"),
                    "stars": repo_node.get("stargazerCount", 0),
                    "forks": repo_node.get("forkCount", 0),
                    "pushed_at": pushed[:10] if pushed else "—",
                    "commits": 0,
                    "actual_commits": 0,
                    "prs": 0,
                    "merged_prs": 0,
                    "reviews": 0,
                    "is_owned": is_owned,
                    "is_fork": is_fork,
                }
            else:
                if is_owned:
                    repo_map[name]["is_owned"] = True
                    repo_map[name]["is_fork"] = is_fork
            return repo_map[name]

        for r in repos_data:
            ensure_repo(r, is_owned=True, is_fork=r["isFork"])

        for r in user["repositoriesContributedTo"]["nodes"]:
            ensure_repo(r)

        for item in user["year"]["commitContributionsByRepository"]:
            entry = ensure_repo(item["repository"])
            entry["commits"] = item["contributions"]["totalCount"]

        for item in user["year"]["pullRequestContributionsByRepository"]:
            entry = ensure_repo(item["repository"])
            entry["prs"] = item["contributions"]["totalCount"]

        for item in user["year"]["pullRequestReviewContributionsByRepository"]:
            entry = ensure_repo(item["repository"])
            entry["reviews"] = item["contributions"]["totalCount"]

        tracked_repos = list(repo_map.values())
        for r in tracked_repos:
            r["total_activity"] = r["commits"] + r["prs"] + r["reviews"]

        tracked_repos.sort(key=lambda x: (x["total_activity"], x["pushed_at"]), reverse=True)
        top_repos = [r for r in tracked_repos if r["total_activity"] > 0]

        recent_prs = [
            {
                "title": pr["title"],
                "url": pr["url"],
                "state": pr["state"],
                "repo": pr["repository"]["nameWithOwner"],
                "created_at": pr["createdAt"][:10],
                "merged_at": pr["mergedAt"][:10] if pr["mergedAt"] else None,
            }
            for pr in user["pullRequests"]["nodes"]
        ]

        self.data.update({
            "username": self.username,
            "updated_at": now.strftime("%Y-%m-%d %H:%M:%S UTC"),
            "today_date": today_str,
            "today": {
                "commits": user["today"]["totalCommitContributions"],
                "prs_opened": user["today"]["totalPullRequestContributions"],
                "pr_reviews": user["today"]["totalPullRequestReviewContributions"],
                "issues": user["today"]["totalIssueContributions"],
            },
            "week": {
                "commits": user["week"]["totalCommitContributions"],
                "prs_opened": user["week"]["totalPullRequestContributions"],
                "pr_reviews": user["week"]["totalPullRequestReviewContributions"],
                "issues": user["week"]["totalIssueContributions"],
                "contributions": sum(d["contributionCount"] for d in last_7_days),
                "days": last_7_days,
            },
            "month": {
                "contributions": last_30_total,
                "days": last_30_days,
            },
            "overall": {
                "total_contributions": user["year"]["contributionCalendar"]["totalContributions"],
                "year_commits": user["year"]["totalCommitContributions"],
                "year_prs": user["year"]["totalPullRequestContributions"],
                "year_reviews": user["year"]["totalPullRequestReviewContributions"],
                "repositories": user["repositories"]["totalCount"],
                "owned_source_repos": owned_source,
                "owned_fork_repos": owned_forks,
                "contributed_repos": user["repositoriesContributedTo"]["totalCount"],
                "tracked_repos_count": len(tracked_repos),
                "total_stars": total_stars,
                "followers": user["followers"]["totalCount"],
                "following": user["following"]["totalCount"],
                "current_streak": current_streak,
                "longest_streak": longest_streak,
                "best_day": best_day,
            },
            "top_repos": top_repos,
            "tracked_repos": tracked_repos,
            "recent_prs": recent_prs,
        })

    def fetch_search_metrics(self):
        now = datetime.now(timezone.utc)
        today_str = now.strftime("%Y-%m-%d")
        week_str = (now - timedelta(days=6)).strftime("%Y-%m-%d")

        commits_resp = requests.get(
            f"https://api.github.com/search/commits?q=author:{self.username}",
            headers=self.headers,
            timeout=15,
        )
        commits_resp.raise_for_status()
        total_commits = commits_resp.json().get("total_count", 0)

        total_prs = self._search_count(f"author:{self.username}+type:pr")
        merged_prs = self._search_count(f"author:{self.username}+type:pr+is:merged")
        open_prs = self._search_count(f"author:{self.username}+type:pr+is:open")
        closed_unmerged_prs = self._search_count(f"author:{self.username}+type:pr+is:closed+is:unmerged")
        issues_count = self._search_count(f"author:{self.username}+type:issue")
        merged_today = self._search_count(f"author:{self.username}+type:pr+is:merged+merged:>={today_str}")
        merged_week = self._search_count(f"author:{self.username}+type:pr+is:merged+merged:>={week_str}")

        merge_rate = round((merged_prs / total_prs) * 100, 1) if total_prs > 0 else 0.0

        self.data["today"]["prs_merged"] = merged_today
        self.data["week"]["prs_merged"] = merged_week
        self.data["overall"].update({
            "commits": total_commits,
            "pull_requests": total_prs,
            "merged_prs": merged_prs,
            "open_prs": open_prs,
            "closed_unmerged_prs": closed_unmerged_prs,
            "merge_rate": merge_rate,
            "issues": issues_count,
            "pull_shark_tier": self._pull_shark_tier(merged_prs),
        })

        for repo in self.data.get("top_repos", []):
            repo_name = repo["name"]
            try:
                c_resp = requests.get(
                    f"https://api.github.com/search/commits?q=author:{self.username}+repo:{repo_name}",
                    headers=self.headers,
                    timeout=10,
                )
                if c_resp.ok:
                    repo["actual_commits"] = max(repo["commits"], c_resp.json().get("total_count", 0))
                else:
                    repo["actual_commits"] = repo["commits"]
            except Exception:
                repo["actual_commits"] = repo["commits"]
            try:
                repo["merged_prs"] = self._search_count(f"author:{self.username}+type:pr+is:merged+repo:{repo_name}")
            except Exception:
                repo["merged_prs"] = 0
            repo["total_activity"] = repo["actual_commits"] + repo["prs"] + repo["reviews"]

        self.data["top_repos"].sort(key=lambda x: (x["total_activity"], x["pushed_at"]), reverse=True)

    def fetch_languages(self, limit=6):
        resp = requests.get(
            f"https://api.github.com/users/{self.username}/repos?per_page=100",
            headers=self.headers,
            timeout=15,
        )
        resp.raise_for_status()
        repos = resp.json()

        lang_counts = {}
        for repo in repos:
            if repo.get("fork"):
                continue
            lang_url = repo.get("languages_url", "")
            if not lang_url:
                continue
            lang_resp = requests.get(lang_url, headers=self.headers, timeout=15)
            lang_resp.raise_for_status()
            for lang, byte_count in lang_resp.json().items():
                lang_counts[lang] = lang_counts.get(lang, 0) + byte_count

        sorted_langs = sorted(lang_counts.items(), key=lambda x: x[1], reverse=True)[:limit]
        total_bytes = sum(c for _, c in sorted_langs)

        self.data["languages"] = [
            {
                "name": lang,
                "percentage": round((byte_count / total_bytes) * 100) if total_bytes > 0 else 0,
                "bytes": byte_count,
            }
            for lang, byte_count in sorted_langs
        ]

    @staticmethod
    def _pull_shark_tier(merged_count):
        if merged_count >= 1024:
            return "x4"
        if merged_count >= 128:
            return "x3"
        if merged_count >= 16:
            return "x2"
        if merged_count >= 2:
            return "x1"
        return "(not yet earned)"

    def save_analytics_json(self):
        history = []
        if self.analytics_path.exists():
            try:
                existing = json.loads(self.analytics_path.read_text(encoding="utf-8"))
                history = existing.get("daily_history", [])
            except Exception:
                history = []

        today_entry = {
            "date": self.data["today_date"],
            "commits": self.data["today"]["commits"],
            "prs_opened": self.data["today"]["prs_opened"],
            "prs_merged": self.data["today"]["prs_merged"],
            "pr_reviews": self.data["today"]["pr_reviews"],
            "total_merged_prs": self.data["overall"]["merged_prs"],
            "total_commits": self.data["overall"]["commits"],
        }
        history = [h for h in history if h.get("date") != today_entry["date"]]
        history.append(today_entry)
        history = sorted(history, key=lambda x: x["date"])[-90:]

        output = dict(self.data)
        output["daily_history"] = history
        self.analytics_path.write_text(json.dumps(output, indent=2), encoding="utf-8")

    @staticmethod
    def _replace_section(content, name, body):
        pattern = rf"<!-- {name}_START -->.*?<!-- {name}_END -->"
        replacement = f"<!-- {name}_START -->\n{body}\n<!-- {name}_END -->"
        return re.sub(pattern, replacement, content, flags=re.DOTALL)

    def update_readme(self):
        content = self.readme_path.read_text(encoding="utf-8")
        ov = self.data["overall"]
        td = self.data["today"]
        wk = self.data["week"]

        badges_block = "\n".join([
            f"![Contributions](https://img.shields.io/badge/Contributions-{ov['total_contributions']}-58a6ff?style=for-the-badge&logo=github)",
            f"![Commits](https://img.shields.io/badge/Commits-{ov['commits']}-2ea043?style=for-the-badge&logo=git)",
            f"![Merged PRs](https://img.shields.io/badge/Merged%20PRs-{ov['merged_prs']}%20({ov['merge_rate']}%25)-a371f7?style=for-the-badge&logo=github)",
            f"![Pull Shark](https://img.shields.io/badge/Pull%20Shark-{ov['pull_shark_tier']}-d29922?style=for-the-badge&logo=githubsponsors)",
            f"![Followers](https://img.shields.io/badge/Followers-{ov['followers']}-f778ba?style=for-the-badge&logo=github)",
        ])
        content = self._replace_section(content, "BADGES", badges_block)

        stats_table = "\n".join([
            "| Metric | Count | Details |",
            "|--------|-------|---------|",
            f"| **Total Contributions** | **{ov['total_contributions']}** | Last 12 months |",
            f"| **Total Commits** | **{ov['commits']}** | {ov['year_commits']} in last 12 months |",
            f"| **Pull Requests** | **{ov['pull_requests']}** | {ov['merged_prs']} merged ({ov['merge_rate']}%) • {ov['open_prs']} open |",
            f"| **PR Reviews** | **{ov['year_reviews']}** | Last 12 months |",
            f"| **Repositories** | **{ov['tracked_repos_count']}** | {ov['repositories']} owned ({ov['owned_source_repos']} source, {ov['owned_fork_repos']} forks) • {ov['contributed_repos']} contributed |",
            f"| **Stars Received** | **{ov['total_stars']}** | Across owned repositories |",
            f"| **Followers / Following** | **{ov['followers']} / {ov['following']}** | GitHub network |",
        ])
        content = self._replace_section(content, "STATS", stats_table)

        tracker_lines = [
            "| Window | Commits | PRs Opened | PRs Merged | PR Reviews | Total Activity |",
            "|:-------|:-------:|:----------:|:----------:|:----------:|:--------------:|",
            f"| **Today (`{self.data['today_date']}`)** | {td['commits']} | {td['prs_opened']} | {td['prs_merged']} | {td['pr_reviews']} | {td['commits'] + td['prs_opened'] + td['pr_reviews'] + td['issues']} |",
            f"| **Last 7 Days** | {wk['commits']} | {wk['prs_opened']} | {wk['prs_merged']} | {wk['pr_reviews']} | {wk['contributions']} |",
            f"| **Last 30 Days** | — | — | — | — | {self.data['month']['contributions']} |",
            "",
            f"> 🔥 **Current Streak:** `{ov['current_streak']} day(s)` &nbsp;|&nbsp; 🏆 **Longest Streak:** `{ov['longest_streak']} day(s)` &nbsp;|&nbsp; ⭐ **Best Day:** `{ov['best_day']['date']}` (`{ov['best_day']['contributionCount']}` contributions)",
        ]
        content = self._replace_section(content, "TRACKER", "\n".join(tracker_lines))

        if self.data.get("languages"):
            lang_lines = []
            for lang in self.data["languages"]:
                bar_length = max(1, lang["percentage"] // 5)
                bar = "█" * bar_length + "░" * (20 - bar_length)
                lang_lines.append(f"- **{lang['name']}** `{lang['percentage']}%` {bar}")
            content = self._replace_section(content, "LANGUAGES", "\n".join(lang_lines))

        overview_block = "\n".join([
            "```text",
            f"Contributions Last Year: {ov['total_contributions']}",
            f"Commits Authored:        {ov['commits']}",
            f"PRs Merged / Total:      {ov['merged_prs']} / {ov['pull_requests']} ({ov['merge_rate']}%)",
            f"Tracked Repositories:    {ov['tracked_repos_count']} ({ov['repositories']} owned, {ov['contributed_repos']} contributed)",
            f"Owned Stars Earned:      {ov['total_stars']}",
            "```",
        ])
        content = self._replace_section(content, "OVERVIEW", overview_block)

        now_year = datetime.now(timezone.utc).year
        activity_block = "\n".join([
            f"**{now_year} Contributions (Last 12 Months):** `{ov['total_contributions']}` total  ",
            f"**Notable:** `{ov['pull_requests']}` PRs (`{ov['merged_prs']}` merged) • `{ov['year_reviews']}` PR Reviews • `{ov['issues']}` Issues Created",
        ])
        content = self._replace_section(content, "ACTIVITY", activity_block)

        achievements_block = "\n".join([
            f"- 🦈 **Pull Shark {ov['pull_shark_tier']}** — `{ov['merged_prs']}` pull requests successfully merged (`{ov['merge_rate']}%` merge rate)",
            f"- 🔥 **Longest Contribution Streak** — `{ov['longest_streak']} day(s)` (`{ov['best_day']['contributionCount']}` contributions on `{ov['best_day']['date']}`)",
        ])
        content = self._replace_section(content, "ACHIEVEMENTS", achievements_block)

        active_repos = self.data.get("top_repos", [])
        repo_header = [
            f"Showing **{len(active_repos)}** active repositories (out of **{ov['tracked_repos_count']}** total tracked: **{ov['repositories']}** owned, **{ov['contributed_repos']}** contributed):",
            "",
            "| Repository | Language | Commits | PRs (Merged) | Reviews | Stars | Last Push |",
            "|:-----------|:---------|:-------:|:------------:|:-------:|:-----:|:---------:|",
        ]
        top_repo_rows = [
            f"| [{r['name']}]({r['url']}) | {r['language']} | {r.get('actual_commits', r['commits'])} | {r['prs']} ({r.get('merged_prs', 0)}) | {r['reviews']} | {r['stars']} | {r['pushed_at']} |"
            for r in active_repos[:5]
        ]
        more_repo_rows = [
            f"| [{r['name']}]({r['url']}) | {r['language']} | {r.get('actual_commits', r['commits'])} | {r['prs']} ({r.get('merged_prs', 0)}) | {r['reviews']} | {r['stars']} | {r['pushed_at']} |"
            for r in active_repos[5:]
        ]
        repo_lines = repo_header + top_repo_rows
        if more_repo_rows:
            repo_lines += [
                "",
                "<details>",
                f"<summary><b>📂 View all {len(active_repos)} active repositories</b></summary>",
                "<br/>",
                "",
                "| Repository | Language | Commits | PRs (Merged) | Reviews | Stars | Last Push |",
                "|:-----------|:---------|:-------:|:------------:|:-------:|:-----:|:---------:|",
                *more_repo_rows,
                "",
                "</details>",
            ]
        content = self._replace_section(content, "REPOS", "\n".join(repo_lines))

        recent_prs = self.data.get("recent_prs", [])
        pr_header = [
            "| Pull Request | Repository | Status | Created |",
            "|:-------------|:-----------|:------:|:-------:|",
        ]
        pr_rows = []
        for pr in recent_prs[:8]:
            badge = "🟣 MERGED" if pr["state"] == "MERGED" else ("🟢 OPEN" if pr["state"] == "OPEN" else "🔴 CLOSED")
            title = pr["title"].replace("|", "\\|")
            pr_rows.append(f"| [{title}]({pr['url']}) | `{pr['repo']}` | {badge} | {pr['created_at']} |")
        content = self._replace_section(content, "PRS", "\n".join(pr_header + pr_rows))

        content = self._replace_section(content, "UPDATED", f"**Last updated:** `{self.data['updated_at']}`")
        self.readme_path.write_text(content, encoding="utf-8")

    def generate_activity_svg(self):
        days = self.data.get("month", {}).get("days", [])
        if not days:
            return
        width, height = 900, 280
        pad_l, pad_r, pad_t, pad_b = 56, 28, 52, 42
        plot_w = width - pad_l - pad_r
        plot_h = height - pad_t - pad_b
        max_val = max(4, max(d["contributionCount"] for d in days))
        n = len(days)
        step_x = plot_w / max(1, n - 1)

        points = []
        for idx, d in enumerate(days):
            x = round(pad_l + idx * step_x, 1)
            y = round(pad_t + plot_h - (d["contributionCount"] / max_val) * plot_h, 1)
            points.append((x, y, d["date"], d["contributionCount"]))

        poly_pts = " ".join(f"{x},{y}" for x, y, _, _ in points)
        area_pts = f"{points[0][0]},{pad_t + plot_h} {poly_pts} {points[-1][0]},{pad_t + plot_h}"

        grid_lines = []
        for i in range(5):
            val = round((max_val * i) / 4)
            gy = round(pad_t + plot_h - (i / 4) * plot_h, 1)
            grid_lines.append(
                f'<line x1="{pad_l}" y1="{gy}" x2="{width - pad_r}" y2="{gy}" stroke="#292e42" stroke-width="1" stroke-dasharray="4 4"/>'
                f'<text x="{pad_l - 10}" y="{gy + 4}" fill="#7aa2f7" font-size="11" text-anchor="end" font-family="Segoe UI, Ubuntu, sans-serif">{val}</text>'
            )

        x_labels = []
        for idx, (x, _, date_str, _) in enumerate(points):
            if idx % 5 == 0 or idx == n - 1:
                x_labels.append(
                    f'<text x="{x}" y="{height - 14}" fill="#7aa2f7" font-size="11" text-anchor="middle" font-family="Segoe UI, Ubuntu, sans-serif">{date_str[5:]}</text>'
                )

        dots = []
        for x, y, date_str, count in points:
            if count > 0:
                dots.append(
                    f'<circle cx="{x}" cy="{y}" r="4" fill="#bb9af7" stroke="#1a1b26" stroke-width="1.5">'
                    f'<title>{date_str}: {count} contributions</title></circle>'
                )

        total_30 = self.data["month"]["contributions"]
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
  <defs>
    <linearGradient id="areaGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#7aa2f7" stop-opacity="0.45"/>
      <stop offset="100%" stop-color="#7aa2f7" stop-opacity="0.02"/>
    </linearGradient>
    <linearGradient id="lineGrad" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#7aa2f7"/>
      <stop offset="50%" stop-color="#bb9af7"/>
      <stop offset="100%" stop-color="#7dcfff"/>
    </linearGradient>
  </defs>
  <rect width="{width}" height="{height}" rx="12" fill="#1a1b26"/>
  <text x="{pad_l}" y="30" fill="#c0caf5" font-size="16" font-weight="700" font-family="Segoe UI, Ubuntu, sans-serif">@{self.username} — Last 30 Days Contribution Activity ({total_30} total)</text>
  {''.join(grid_lines)}
  <polygon points="{area_pts}" fill="url(#areaGrad)"/>
  <polyline points="{poly_pts}" fill="none" stroke="url(#lineGrad)" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="2000" stroke-dashoffset="2000">
    <animate attributeName="stroke-dashoffset" from="2000" to="0" dur="1.6s" fill="freeze"/>
  </polyline>
  {''.join(dots)}
  {''.join(x_labels)}
</svg>"""
        self.svg_path.write_text(svg, encoding="utf-8")

    def run(self):
        print(f"🔄 Running Git & PR Tracker for @{self.username}...")
        self.fetch_graphql_analytics()
        self.fetch_search_metrics()
        self.fetch_languages()
        self.save_analytics_json()
        self.generate_activity_svg()
        self.update_readme()
        print("✅ Tracker updated analytics.json, activity-graph.svg, and README.md!")


if __name__ == "__main__":
    GitTracker().run()
