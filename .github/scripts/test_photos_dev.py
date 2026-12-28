import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import photos_dev as ci


class DevTests(unittest.TestCase):
    def test_compare_sources(self):
        with patch.object(ci, "fetch", side_effect=["8.9.0.1", "8.10.0.2"]):
            self.assertEqual(ci.source(), "8.10.0.2")
        with patch.object(ci, "fetch", side_effect=["8.9.0.1", ValueError("offline")]):
            self.assertEqual(ci.source(), "8.9.0.1")
        with patch.object(ci, "fetch", side_effect=ValueError("offline")):
            with self.assertRaises(RuntimeError):
                ci.source()

    def test_apkmirror_success_stops_downloads(self):
        version = "8.10.0.2"
        with patch.object(ci, "fetch", return_value=version) as fetch:
            self.assertEqual(ci.source(version), version)
            fetch.assert_called_once_with("APKMirror", ci.SOURCES["APKMirror"], version)

    def test_download_fallback_keeps_version(self):
        version = "8.10.0.2"
        with patch.object(ci, "fetch", side_effect=[ValueError("bundle"), version]) as fetch:
            self.assertEqual(ci.source(version), version)
            self.assertEqual([(c.args[0], c.args[2]) for c in fetch.call_args_list],
                             [("APKMirror", version), ("Uptodown", version)])

    def test_version_order(self):
        self.assertEqual(ci.latest(["8.9.0.99", "8.10.0.1", "9.0.0.2 beta"]), "8.10.0.1")
        tags = ["v1.0.3-dev.9", "v1.0.3-dev.10", "v1.0.4-dev.13"]
        self.assertEqual(ci.next_dev("1.0.2", tags), "1.0.3-dev.11")

    def test_issue_gate(self):
        issue = dict(title="Crash", body="Photos 8.5.0.123", state="open", html_url="url")
        for changes, expected in [
            ({}, "url"),
            (dict(body="Photos 8.5"), "url"),
            (dict(body="Photos 8.50"), None),
            (dict(body="Photos 8.5.0.1234"), None),
            (dict(state="closed", state_reason="completed"), None),
            (dict(state="closed", state_reason="not_planned"), "url"),
            (dict(pull_request={}), None),
        ]:
            self.assertEqual(ci.blocker([issue | changes], "8.5.0.123"), expected)

    def test_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "output")
            with (patch.dict(os.environ, GITHUB_OUTPUT=str(out)),
                  patch.object(ci, "source", return_value="99.1.0.123"),
                  patch.object(ci, "blocked", side_effect=[True, False]),
                  patch.object(ci, "output", return_value=""),
                  patch.object(ci, "next_dev", return_value="1.0.3-dev.1")):
                ci.detect()
                self.assertFalse(out.exists())
                ci.detect()
                self.assertEqual(out.read_text(), "photos=99.1.0.123\ndev=1.0.3-dev.1\n")

    def test_existing_target_stops_before_issue_lookup(self):
        with (patch.object(ci, "source", return_value=ci.latest(ci.supported(ci.COMPAT.read_text()))),
              patch.object(ci, "blocked") as check):
            ci.detect()
            check.assert_not_called()

    def test_target_is_additive(self):
        original = ci.COMPAT.read_text()
        with tempfile.TemporaryDirectory() as tmp, patch.object(ci, "COMPAT", Path(tmp, "compat.kt")):
            ci.COMPAT.write_text(original)
            ci.prepare("99.1.0.123")
            self.assertEqual(ci.supported(ci.COMPAT.read_text()), ["99.1.0.123", *ci.supported(original)])
            with self.assertRaises(ValueError):
                ci.prepare("99.1.0.123")

    def test_verification(self):
        version = "8.5.0.123"
        dev = "1.0.3-dev.1"
        package = dict(packageName=ci.PACKAGE, targets=[dict(version=version, isExperimental=True)])
        catalog = dict(version=dev, patches=[dict(name="Test", compatiblePackages=[package])])
        result = dict(success=True, packageName=ci.PACKAGE, packageVersion=version,
                      failedPatches=[], appliedPatches=["Test"],
                      stepResults=[dict(step=s, success=True) for s in ("PATCHING", "REBUILDING", "SIGNING")])
        log = "\n".join(["Patched OneGoogle ring model", "Bound BentoDecorationPatch",
                         "Bound GmsCoreSystemCompat", "Bound Toolkit symbols", "Bound StoryFontResolver"])
        ci.verify(log, result, catalog, version, dev)
        for bad_log, changes in [(log, dict(appliedPatches=[])), (log, dict(failedPatches=["Test"])),
                                 (log, dict(packageVersion="8.4")), ("", {}), (log + "\nWARNING: skipped", {})]:
            with self.assertRaises(ValueError):
                ci.verify(bad_log, result | changes, catalog, version, dev)
