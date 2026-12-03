import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "configure-github-repository.py"
SPEC = importlib.util.spec_from_file_location("github_settings", SCRIPT)
settings = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(settings)
SITE = "https://concrete-sangminlee.github.io/windforma/"
PAGES = {"source": settings.SOURCE, "build_type": "legacy", "html_url": SITE}


class GitHubSettingsTests(unittest.TestCase):
    def test_cli_applies_the_same_protection_as_the_importable_main_ruleset(self):
        preset = settings.RULESET
        self.assertEqual(preset["conditions"]["ref_name"], {"include": ["refs/heads/main"], "exclude": []})
        self.assertEqual(preset["enforcement"], "active")
        self.assertEqual(preset["bypass_actors"], [])
        self.assertEqual(len(settings.CHECKS), 10)
        self.assertTrue(settings.rules_sufficient(preset["rules"]))
        jobs = [{"name": name, "app": {"id": settings.ACTIONS_APP}} for name in settings.CHECKS]
        with patch.object(settings, "main_protected", side_effect=[False, True]), \
                patch.object(settings, "api", side_effect=[[], {"check_runs": jobs}, {}]) as api:
            settings.protection(True)
        route, method, body = api.call_args.args
        self.assertEqual((route, method), (f"{settings.REST}/rulesets", "POST"))
        self.assertEqual({**body, "source_type": "Repository"}, preset)

    def test_pages_preserves_existing_publication_source(self):
        with patch.object(settings, "api", side_effect=[
            {"has_pages": True}, {**PAGES, "source": {"branch": "site", "path": "/"}},
        ]) as api, self.assertRaisesRegex(settings.NeedsAction, "publication source"):
            settings.pages(True)
        self.assertEqual(api.call_count, 2)

    def test_pages_preserves_an_existing_about_website(self):
        with patch.object(settings, "api", side_effect=[
            {"has_pages": True}, PAGES, {"homepage": "https://example.org/"},
        ]) as api, patch.object(settings, "public_text", return_value="Building wind engineering with Windforma"):
            with self.assertRaisesRegex(settings.NeedsAction, "existing About website"):
                settings.pages(True)
        self.assertEqual(api.call_count, 3)

    def test_unpublished_site_never_changes_about(self):
        with patch.object(settings, "api", side_effect=[{"has_pages": True}, PAGES]) as api, \
                patch.object(settings, "public_text", return_value="Page not found"), \
                patch.object(settings.time, "sleep"), self.assertRaisesRegex(settings.NeedsAction, "published"):
            settings.pages(True)
        self.assertEqual(api.call_count, 2)

    def test_verified_site_updates_empty_about_once(self):
        with patch.object(settings, "api", side_effect=[
            {"has_pages": True}, PAGES, {"homepage": ""}, {}, {"homepage": SITE},
            {"has_pages": True}, PAGES, {"homepage": SITE.rstrip("/")},
        ]) as api, patch.object(settings, "public_text", return_value="Building wind engineering with Windforma"):
            self.assertIn(SITE, settings.pages(True))
            self.assertIn(SITE, settings.pages(True))
        updates = [call.args for call in api.call_args_list if len(call.args) > 1]
        self.assertEqual(updates, [(settings.REST, "PATCH", {"homepage": SITE})])

    def test_rules_must_require_all_checks_from_github_actions(self):
        checks = [{"context": name, "integration_id": settings.ACTIONS_APP} for name in settings.CHECKS]
        rules = [{"type": name} for name in ("pull_request", "deletion", "non_fast_forward")]
        rules.append({"type": "required_status_checks", "parameters": {"required_status_checks": checks}})
        self.assertTrue(settings.rules_sufficient(rules))
        checks[0]["integration_id"] = 0
        self.assertFalse(settings.rules_sufficient(rules))

    def test_configuration_reuses_linked_project_after_interrupted_setup(self):
        board = {"id": "P1", "title": settings.PROJECT, "owner": {"login": settings.OWNER},
                 "closed": False, "views": {"nodes": [], "pageInfo": {"hasNextPage": False}}}
        repo = {"issue": {"id": "I8", "state": "OPEN"},
                "projectsV2": {"nodes": [board], "pageInfo": {"hasNextPage": False}}}
        empty = {"issue": {"projectItems": {"nodes": [], "pageInfo": {"hasNextPage": False}}}}
        added = {"issue": {"projectItems": {"nodes": [{"project": {"id": "P1"}}], "pageInfo": {"hasNextPage": False}}}}
        with patch.object(settings, "repository_fields", side_effect=[repo, empty, repo, added]), \
                patch.object(settings, "graphql", side_effect=[
                    {"createProjectV2View": {"projectV2View": {"layout": "BOARD_LAYOUT"}}},
                    {"addProjectV2ItemById": {"item": {"content": {"id": "I8"}}}},
                ]) as graphql:
            settings.project(True)
            board["views"]["nodes"].append({"layout": "BOARD_LAYOUT"})
            settings.project(True)
        self.assertEqual([call.kwargs for call in graphql.call_args_list], [
            {"id": "P1"}, {"project": "P1", "content": "I8"},
        ])
