#!/usr/bin/env python3
"""
GitHub Profile README Auto-Updater
Fetches live GitHub stats and updates README.md with current data
"""

import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
import requests


class GitHubStatsUpdater:
    def __init__(self):
        self.base_dir = Path(__file__).resolve().parent
        self.readme_path = self.base_dir / "README.md"
        self.token = self._resolve_token()
        self.repo = self._resolve_repository()
        self.username = self.repo.split('/')[0] if '/' in self.repo else ""
        self.headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        self.stats = {}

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

    def fetch_user_stats(self):
        """Fetch basic user statistics via GraphQL"""
        query = """
        {
          user(login: "%s") {
            contributionsCollection {
              contributionCalendar {
                totalContributions
              }
              totalCommitContributions
              totalPullRequestContributions
              totalIssueContributions
              totalPullRequestReviewContributions
            }
            repositories(first: 100, ownerAffiliations: OWNER, orderBy: {field: STARGAZERS, direction: DESC}) {
              totalCount
              nodes {
                stargazers {
                  totalCount
                }
              }
            }
            followers {
              totalCount
            }
            following {
              totalCount
            }
          }
        }
        """ % self.username

        try:
            resp = requests.post(
                "https://api.github.com/graphql",
                json={"query": query},
                headers=self.headers,
                timeout=10
            )
            resp.raise_for_status()
            data = resp.json()

            if "errors" in data:
                print(f"GraphQL Error: {data['errors']}")
                return False

            user_data = data.get("data", {}).get("user", {})
            contributions = user_data.get("contributionsCollection", {})
            self.stats["total_contributions"] = contributions.get("contributionCalendar", {}).get("totalContributions", 0)
            self.stats["pr_reviews"] = contributions.get("totalPullRequestReviewContributions", 0)
            self.stats["followers"] = user_data.get("followers", {}).get("totalCount", 0)
            self.stats["following"] = user_data.get("following", {}).get("totalCount", 0)

            # Calculate total stars
            repos = user_data.get("repositories", {}).get("nodes", [])
            self.stats["total_stars"] = sum(repo.get("stargazers", {}).get("totalCount", 0) for repo in repos)
            self.stats["repo_count"] = user_data.get("repositories", {}).get("totalCount", 0)

            return True
        except Exception as e:
            print(f"Error fetching user stats: {e}")
            return False

    def fetch_commit_count(self):
        """Fetch total commit count"""
        try:
            # This endpoint requires authentication
            url = f"https://api.github.com/search/commits?q=author:{self.username}"
            resp = requests.get(url, headers=self.headers, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            self.stats["commits"] = data.get("total_count", 0)
            return True
        except Exception as e:
            print(f"Error fetching commit count: {e}")
            # Fallback if search fails
            self.stats["commits"] = self.stats.get("total_contributions", 0)
            return False

    def fetch_languages(self, limit=6):
        """Fetch top programming languages from all repositories"""
        try:
            url = f"https://api.github.com/users/{self.username}/repos?per_page=100"
            resp = requests.get(url, headers=self.headers, timeout=10)
            resp.raise_for_status()
            repos = resp.json()

            lang_counts = {}

            for repo in repos:
                if repo.get("fork"):
                    continue

                lang_url = repo.get("languages_url", "")
                if lang_url:
                    lang_resp = requests.get(lang_url, headers=self.headers, timeout=10)
                    lang_resp.raise_for_status()
                    languages = lang_resp.json()

                    for lang, bytes_count in languages.items():
                        lang_counts[lang] = lang_counts.get(lang, 0) + bytes_count

            # Sort by byte count and take top N
            sorted_langs = sorted(lang_counts.items(), key=lambda x: x[1], reverse=True)[:limit]
            total_bytes = sum(count for _, count in sorted_langs)

            self.stats["languages"] = []
            for lang, bytes_count in sorted_langs:
                percentage = round((bytes_count / total_bytes) * 100) if total_bytes > 0 else 0
                self.stats["languages"].append({
                    "name": lang,
                    "percentage": percentage,
                    "bytes": bytes_count
                })

            return True
        except Exception as e:
            print(f"Error fetching languages: {e}")
            self.stats["languages"] = []
            return False

    def fetch_pull_requests(self):
        """Fetch PR and issue counts (plus merged PRs for Pull Shark tier)"""
        try:
            # PRs created by user
            prs_url = f"https://api.github.com/search/issues?q=author:{self.username}+type:pr"
            prs_resp = requests.get(prs_url, headers=self.headers, timeout=10)
            prs_resp.raise_for_status()
            self.stats["pull_requests"] = prs_resp.json().get("total_count", 0)

            # Issues created by user
            issues_url = f"https://api.github.com/search/issues?q=author:{self.username}+type:issue"
            issues_resp = requests.get(issues_url, headers=self.headers, timeout=10)
            issues_resp.raise_for_status()
            self.stats["issues"] = issues_resp.json().get("total_count", 0)

            # Merged PRs drive the Pull Shark achievement tier
            merged_url = f"https://api.github.com/search/issues?q=author:{self.username}+type:pr+is:merged"
            merged_resp = requests.get(merged_url, headers=self.headers, timeout=10)
            merged_resp.raise_for_status()
            merged = merged_resp.json().get("total_count", 0)
            self.stats["merged_prs"] = merged
            self.stats["pull_shark_tier"] = self._pull_shark_tier(merged)

            return True
        except Exception as e:
            print(f"Error fetching PR/Issue counts: {e}")
            self.stats["pull_requests"] = 0
            self.stats["issues"] = 0
            self.stats["merged_prs"] = 0
            self.stats["pull_shark_tier"] = ""
            return False

    @staticmethod
    def _pull_shark_tier(merged_count):
        """Map merged-PR count to GitHub's Pull Shark badge tier."""
        if merged_count >= 1024:
            return "x4"
        if merged_count >= 128:
            return "x3"
        if merged_count >= 16:
            return "x2"
        if merged_count >= 2:
            return "x1"
        return "(not yet earned)"

    @staticmethod
    def _replace_section(content, name, body):
        pattern = rf"<!-- {name}_START -->.*?<!-- {name}_END -->"
        replacement = f"<!-- {name}_START -->\n{body}\n<!-- {name}_END -->"
        return re.sub(pattern, replacement, content, flags=re.DOTALL)

    def update_readme(self):
        """Read, update, and write README.md"""
        try:
            with open(self.readme_path, "r", encoding="utf-8") as f:
                content = f.read()

            total_contributions = self.stats.get("total_contributions", 0)
            commits = self.stats.get("commits", 0)
            repo_count = self.stats.get("repo_count", 0)
            total_stars = self.stats.get("total_stars", 0)
            pull_requests = self.stats.get("pull_requests", 0)
            issues = self.stats.get("issues", 0)
            followers = self.stats.get("followers", 0)
            following = self.stats.get("following", 0)
            pr_reviews = self.stats.get("pr_reviews", 0)
            merged_prs = self.stats.get("merged_prs", 0)
            pull_shark_tier = self.stats.get("pull_shark_tier", "")

            stats_table = "\n".join([
                "| Metric | Count |",
                "|--------|-------|",
                f"| **Total Contributions** | {total_contributions} |",
                f"| **Commits** | {commits} |",
                f"| **Repositories** | {repo_count} |",
                f"| **Stars Received** | {total_stars} |",
                f"| **Pull Requests** | {pull_requests} |",
                f"| **Issues Created** | {issues} |",
                f"| **Followers** | {followers} |",
                f"| **Following** | {following} |",
            ])
            content = self._replace_section(content, "STATS", stats_table)

            if self.stats.get("languages"):
                lang_lines = []
                for lang in self.stats["languages"]:
                    bar_length = max(1, lang["percentage"] // 5)
                    bar = "█" * bar_length + "░" * (20 - bar_length)
                    lang_lines.append(f"- **{lang['name']}** {lang['percentage']}% {bar}")
                content = self._replace_section(content, "LANGUAGES", "\n".join(lang_lines))

            overview_block = "\n".join([
                "```",
                f"Contributions Last Year: {total_contributions}",
                f"Commits Authored:        {commits}",
                f"Public Repositories:     {repo_count}",
                f"Total Stars Earned:      {total_stars}",
                "```",
            ])
            content = self._replace_section(content, "OVERVIEW", overview_block)

            now_utc = datetime.now(timezone.utc)
            activity_block = "\n".join([
                f"**{now_utc.year} Contributions (Last 12 Months)**: {total_contributions} total  ",
                f"**Notable**: {pull_requests} PRs | {pr_reviews} PR Reviews | {issues} Issues Created",
            ])
            content = self._replace_section(content, "ACTIVITY", activity_block)

            achievements_block = f"- 🦈 **Pull Shark {pull_shark_tier}** — {merged_prs} pull requests successfully merged"
            content = self._replace_section(content, "ACHIEVEMENTS", achievements_block)

            timestamp = now_utc.strftime("%Y-%m-%d %H:%M:%S UTC")
            content = self._replace_section(content, "UPDATED", f"Last updated: {timestamp}")

            with open(self.readme_path, "w", encoding="utf-8") as f:
                f.write(content)

            print("✅ README.md updated successfully!")
            return True
        except Exception as e:
            print(f"Error updating README: {e}")
            return False

    def run(self):
        """Execute the full update pipeline"""
        print(f"🔄 Updating README for @{self.username}...")

        self.fetch_user_stats()
        self.fetch_commit_count()
        self.fetch_languages()
        self.fetch_pull_requests()

        print(f"📊 Stats collected:")
        for key, value in self.stats.items():
            if key != "languages":
                print(f"   {key}: {value}")

        self.update_readme()


if __name__ == "__main__":
    updater = GitHubStatsUpdater()
    updater.run()
