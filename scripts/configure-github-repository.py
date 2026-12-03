import argparse
import json
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import urlopen


OWNER = "concrete-sangminlee"
REPO = f"{OWNER}/windforma"
REST = f"repos/{REPO}"
RULESET = "Windforma main"
PROJECT = "Windforma development"
CHECKS = {
    "Python 3.11", "Python 3.12", "Python 3.13", "Python 3.14",
    "OpenFOAM integration", "OpenFOAM empty-domain ABL", "OpenFOAM imported geometry",
    "OpenFOAM surrounded geometry and case replay", "OpenFOAM browser workflow",
    "Build and test release artifacts",
}
ACTIONS_APP = 15368
SOURCE = {"branch": "main", "path": "/docs"}
PROJECT_FIELDS = """
    id owner { id } issue(number: 8) { id state }
    projectsV2(first: 100) {
        pageInfo { hasNextPage }
        nodes { id title closed owner { ... on User { login } ... on Organization { login } }
                views(first: 100) { nodes { layout } pageInfo { hasNextPage } } }
    }
"""


class NeedsAction(Exception):
    pass


def api(path, method="GET", data=None, allow_missing=False):
    command = ["gh", "api", "--hostname", "github.com", "--method", method, path]
    if data is not None:
        command.extend(["--input", "-"])
    result = subprocess.run(command, input=json.dumps(data) if data is not None else None,
                            text=True, capture_output=True, timeout=45)
    if result.returncode:
        if allow_missing and "(HTTP 404)" in result.stderr:
            return None
        raise RuntimeError(result.stderr.strip() or "GitHub CLI returned an error")
    return json.loads(result.stdout) if result.stdout.strip() else None


def graphql(query, **variables):
    response = api("graphql", "POST", {"query": query, "variables": variables})
    return response["data"]


def repository_fields(fields):
    return graphql(f'{{ repository(owner: "{OWNER}", name: "windforma") {{ {fields} }} }}')["repository"]


def require_apply(apply, message):
    if not apply:
        raise NeedsAction(message)


def discussions(apply):
    if not api(REST)["has_discussions"]:
        require_apply(apply, "Enable Discussions")
        api(REST, "PATCH", {"has_discussions": True})
        if not api(REST)["has_discussions"]:
            raise NeedsAction("Discussions is still disabled")
    return "Discussions enabled"


def vulnerability_reporting(apply):
    path = f"{REST}/private-vulnerability-reporting"
    if not api(path)["enabled"]:
        require_apply(apply, "Enable private vulnerability reporting")
        api(path, "PUT")
        if not api(path)["enabled"]:
            raise NeedsAction("Private vulnerability reporting is still disabled")
    return "Private vulnerability reporting enabled"


def rules_sufficient(rules):
    types = {rule["type"] for rule in rules}
    checks = {check["context"] for rule in rules if rule["type"] == "required_status_checks"
              for check in rule["parameters"]["required_status_checks"]
              if check.get("integration_id") == ACTIONS_APP}
    return {"pull_request", "deletion", "non_fast_forward"} <= types and CHECKS <= checks


def main_protected():
    if rules_sufficient(api(f"{REST}/rules/branches/main")):
        return True
    if not api(f"{REST}/branches/main")["protected"]:
        return False
    classic = api(f"{REST}/branches/main/protection", allow_missing=True) or {}
    status = classic.get("required_status_checks") or {}
    checks = {item["context"] for item in status.get("checks", []) if item.get("app_id") == ACTIONS_APP}
    return (classic.get("required_pull_request_reviews") is not None
            and not classic.get("allow_force_pushes", {}).get("enabled")
            and not classic.get("allow_deletions", {}).get("enabled")
            and CHECKS <= checks)


def protection(apply):
    if not main_protected():
        require_apply(apply, "Protect main and require the ten CI and distribution checks")
        existing = api(f"{REST}/rulesets?includes_parents=true&per_page=100")
        if any(rule["name"] == RULESET for rule in existing) or len(existing) == 100:
            raise NeedsAction("Review the existing rulesets before changing protection")
        runs = api(f"{REST}/commits/main/check-runs?per_page=100")["check_runs"]
        available = {run["name"] for run in runs if run["app"]["id"] == ACTIONS_APP}
        if missing := CHECKS - available:
            raise NeedsAction("Run these checks on main first: " + ", ".join(sorted(missing)))
        api(f"{REST}/rulesets", "POST", {
            "name": RULESET, "target": "branch", "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
            "rules": [
                {"type": "deletion"}, {"type": "non_fast_forward"},
                {"type": "pull_request", "parameters": {
                    "required_approving_review_count": 0, "dismiss_stale_reviews_on_push": False,
                    "require_code_owner_review": False, "require_last_push_approval": False,
                    "required_review_thread_resolution": False}},
                {"type": "required_status_checks", "parameters": {
                    "strict_required_status_checks_policy": True,
                    "required_status_checks": [{"context": name, "integration_id": ACTIONS_APP}
                                               for name in sorted(CHECKS)]}},
            ],
        })
        if not main_protected():
            raise NeedsAction("Main branch protection is awaiting verification")
    return "Main requires pull requests and ten checks, with force pushes and deletion blocked"


def public_text(url):
    try:
        with urlopen(url, timeout=10) as response:
            return response.read(1024 * 1024).decode("utf-8", errors="replace")
    except HTTPError as error:
        if error.code == 404:
            return ""
        raise


def pages(apply):
    path = f"{REST}/pages"
    if not api(REST)["has_pages"]:
        require_apply(apply, "Enable Pages from main:/docs")
        api(path, "POST", {"build_type": "legacy", "source": SOURCE})
    config = api(path)
    if config.get("source") != SOURCE or config.get("build_type") != "legacy":
        raise NeedsAction("Review the existing Pages publication source in Settings")
    url = config["html_url"]
    for attempt in range(13 if apply else 1):
        if attempt:
            time.sleep(10)
        if "Building wind engineering with Windforma" in public_text(url):
            break
    else:
        raise NeedsAction(f"Pages source configured. Rerun after the site is published at {url}")
    homepage = api(REST)["homepage"] or ""
    if homepage.rstrip("/") != url.rstrip("/"):
        if homepage:
            raise NeedsAction(f"Review the existing About website {homepage} before replacing it with {url}")
        require_apply(apply, f"Set the About website to the published site {url}")
        api(REST, "PATCH", {"homepage": url})
        if (api(REST)["homepage"] or "").rstrip("/") != url.rstrip("/"):
            raise NeedsAction("About website is awaiting verification")
    return f"Windforma documentation served from main:/docs and linked in About at {url}"


def project(apply):
    repo = repository_fields(PROJECT_FIELDS)
    linked = repo["projectsV2"]
    matches = [p for p in linked["nodes"] if p["title"] == PROJECT and p["owner"]["login"] == OWNER]
    if linked["pageInfo"]["hasNextPage"] or len(matches) > 1:
        raise NeedsAction("Select the development project from the repository Projects tab")
    if matches and matches[0]["closed"]:
        raise NeedsAction(f"Review the closed {PROJECT} project before replacing it")
    if not matches:
        if linked["nodes"]:
            for existing in linked["nodes"]:
                if not existing["closed"] and any(v["layout"] == "BOARD_LAYOUT" for v in existing["views"]["nodes"]):
                    return f"Linked board available in {existing['title']}"
            raise NeedsAction("Choose a board view in an existing linked project")
        require_apply(apply, f"Create and link the {PROJECT} project")
        graphql("""mutation($owner: ID!, $repo: ID!, $title: String!) {
            createProjectV2(input: {ownerId: $owner, repositoryId: $repo, title: $title}) {
                projectV2 { id }
            }
        }""", owner=repo["owner"]["id"], repo=repo["id"], title=PROJECT)
        repo = repository_fields(PROJECT_FIELDS)
        matches = [p for p in repo["projectsV2"]["nodes"] if p["title"] == PROJECT and p["owner"]["login"] == OWNER]
        if len(matches) != 1:
            raise NeedsAction("Verify that the new project is linked")
    board = matches[0]
    views = board["views"]
    if not any(v["layout"] == "BOARD_LAYOUT" for v in views["nodes"]):
        if views["pageInfo"]["hasNextPage"]:
            raise NeedsAction("Review the existing project views")
        require_apply(apply, "Add a board view to the development project")
        result = graphql("""mutation($id: ID!) {
            createProjectV2View(input: {projectId: $id, name: "Board", layout: BOARD_LAYOUT}) {
                projectV2View { layout }
            }
        }""", id=board["id"])
        if result["createProjectV2View"]["projectV2View"]["layout"] != "BOARD_LAYOUT":
            raise NeedsAction("Verify the project board layout")
    issue = repo["issue"]
    if issue and issue["state"] == "OPEN":
        items = repository_fields("issue(number: 8) { projectItems(first: 100) { nodes { project { id } } pageInfo { hasNextPage } } }")
        membership = items["issue"]["projectItems"]
        if not any(item["project"]["id"] == board["id"] for item in membership["nodes"]):
            if membership["pageInfo"]["hasNextPage"]:
                raise NeedsAction("Review project memberships for issue #8")
            require_apply(apply, "Add the open settings issue to the development board")
            result = graphql("""mutation($project: ID!, $content: ID!) {
                addProjectV2ItemById(input: {projectId: $project, contentId: $content}) {
                    item { content { ... on Issue { id } } }
                }
            }""", project=board["id"], content=issue["id"])
            if result["addProjectV2ItemById"]["item"]["content"]["id"] != issue["id"]:
                raise NeedsAction("Verify the settings issue on the board")
    return f"Linked {PROJECT} board verified"


def wiki(apply):
    if not api(REST)["has_wiki"]:
        require_apply(apply, "Enable the repository wiki")
        api(REST, "PATCH", {"has_wiki": True})
    with tempfile.TemporaryDirectory() as directory:
        url = f"https://github.com/{REPO}.wiki.git"
        clone = subprocess.run(["git", "clone", "--bare", "--depth=1", "--filter=blob:none", url, directory],
                               text=True, capture_output=True, timeout=60)
        if clone.returncode:
            if "repository not found" in clone.stderr.lower():
                raise NeedsAction("Create the first wiki Home page using docs/wiki-home.md")
            raise RuntimeError(clone.stderr.strip())
        files = subprocess.run(["git", "-C", directory, "ls-tree", "--name-only", "HEAD"],
                               text=True, capture_output=True, check=True, timeout=30).stdout.splitlines()
        name = next((name for name in files if name.startswith("Home.")), None)
        if not name:
            raise NeedsAction("Publish the wiki Home page using docs/wiki-home.md")
        home = subprocess.run(["git", "-C", directory, "show", f"HEAD:{name}"],
                              text=True, capture_output=True, check=True, timeout=30).stdout
    if not all(path in home for path in ("workspace.md", "validation.md", "CONTRIBUTING.md")):
        raise NeedsAction("Publish the wiki Home page using docs/wiki-home.md")
    return "Wiki Home links to the workspace, validation and contribution guides"


def social_preview(apply):
    if not repository_fields("usesCustomOpenGraphImage")["usesCustomOpenGraphImage"]:
        raise NeedsAction("Upload docs/images/social-preview.jpg in Settings and review the crop")
    return "Custom social preview configured. Review its crop in Settings"


def main():
    parser = argparse.ArgumentParser(description=f"Verify GitHub settings for {REPO}.")
    parser.add_argument("--apply", action="store_true", help="apply missing settings with the current GitHub CLI login")
    args = parser.parse_args()
    status = 0
    for check in (protection, discussions, vulnerability_reporting, project, wiki, social_preview, pages):
        try:
            print(f"VERIFIED  {check(args.apply)}", flush=True)
        except NeedsAction as error:
            print(f"PENDING   {error}", flush=True)
            status = max(status, 1)
        except (RuntimeError, OSError, subprocess.SubprocessError) as error:
            print(f"ERROR     {check.__name__}: {error}", file=sys.stderr, flush=True)
            status = 2
    return status


if __name__ == "__main__":
    sys.exit(main())
