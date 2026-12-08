# -*- coding: UTF-8 -*-
# Imports every module with stubbed NVDA/wx (catches names used before they are defined) and drives the
# global plugin's logic that does not need real windows.

import importlib
import sys
import threading
import types

import nvdaStubs  # noqa: F401
from conftest import FAKE
from helpers import asset, okResult, release


def importAll():
	names = ["client", "store", "rows", "monitor", "settings", "dialogs"]
	return {name: importlib.import_module("githubStatMonitor." + name) for name in names}


def test_everyModuleImports():
	modules = importAll()
	assert hasattr(modules["dialogs"], "ResultsDialog")
	package = importlib.import_module("githubStatMonitor")
	assert hasattr(package, "GlobalPlugin")


def test_formatRow():
	from githubStatMonitor import dialogs
	from githubStatMonitor.rows import Row
	repo = Row("repo", "a/b", 0, "b", count=7, delta=3, expandable=True, expanded=False)
	assert dialogs.formatRow(repo) == ("b", "7", "+3", "collapsed")
	newRelease = Row("release", "a/b#1", 1, "v1", count=0, delta=0, isNew=True, prerelease=True)
	assert dialogs.formatRow(newRelease)[0] == "  Release v1 (pre-release)"
	assert dialogs.formatRow(newRelease)[2] == "New"
	assert dialogs.formatRow(Row("error", "k", 0, "x", errorKind="notFound"))[1] == "Repository not found"
	assert dialogs.formatRow(Row("pending", "k", 0, "x"))[1] == "Not checked yet"
	assert dialogs.formatRow(Row("repo", "k", 0, "x", count=None))[1] == "No releases"
	assert dialogs.formatRow(Row("asset", "k", 2, "f.zip", count=2, delta=0))[0] == "    File f.zip"
	long = dialogs.formatRow(Row("repo", "k", 0, "x" * 800, count=1))[0]
	assert len(long.encode("utf-16-le")) // 2 <= 500
	assert dialogs.formatAge(10) == "just now" and dialogs.formatAge(300) == "5 min ago"
	assert dialogs.formatAge(7300) == "2 h ago" and dialogs.formatAge(200000) == "2 d ago"
	assert dialogs.deltaText(0, False) == "0" and dialogs.deltaText(4, False) == "+4"
	assert dialogs.deltaText(4, True) == "New, +4"


def test_settingsHelpers():
	from githubStatMonitor import settings
	assert settings.intervalLabel(0) == "Off" and settings.intervalLabel(45) == "45 minutes"
	assert settings.intervalLabel(60) == "1 hour" and settings.intervalLabel(1440) == "24 hours"
	assert settings.INTERVAL_MINUTES[settings.nearestInterval(37)] == 30
	assert settings.INTERVAL_MINUTES[settings.nearestInterval(60)] == 60


def makePlugin(tmp_path):
	sys.modules["globalVars"].appArgs.configPath = str(tmp_path)
	FAKE.conf.clear()
	package = importlib.import_module("githubStatMonitor")
	plugin = package.GlobalPlugin()
	return package, plugin


def test_pluginLifecycleAndRegistration(tmp_path):
	from gui.settingsDialogs import NVDASettingsDialog
	package, plugin = makePlugin(tmp_path)
	try:
		assert package.GithubStatMonitorSettingsPanel in NVDASettingsDialog.categoryClasses
		assert plugin._intervalSeconds == 3600
		for name in ("script_checkNow", "script_showResults", "script_showAllResults"):
			assert callable(getattr(plugin, name))
			assert "gesture" not in getattr(plugin, name).scriptMetadata
	finally:
		plugin.terminate()
	assert package.GithubStatMonitorSettingsPanel not in NVDASettingsDialog.categoryClasses
	assert not plugin.monitor._thread.is_alive() or plugin.monitor._stop.is_set()


def test_noRepositoriesMessages(tmp_path):
	package, plugin = makePlugin(tmp_path)
	try:
		FAKE.messages.clear()
		plugin.script_checkNow(None)
		plugin.script_showResults(None)
		assert len(FAKE.messages) == 2 and all(m.startswith("No repositories") for m in FAKE.messages)
	finally:
		plugin.terminate()


def test_manualCheckSummaryAndBeeper(tmp_path):
	package, plugin = makePlugin(tmp_path)
	try:
		plugin.store.setRepos(["a/one", "a/two"])
		done = threading.Event()
		plugin.monitor._fetch = lambda name, etag=None: okResult([release(1, "v1", [asset(1, 5)])])
		original = plugin._onCycleDone

		def wrapped(result):
			original(result)
			done.set()
		plugin.monitor._onCycleDone = wrapped
		FAKE.messages.clear()
		FAKE.beeps.clear()
		plugin.script_checkNow(None)
		assert done.wait(5)
		assert FAKE.beeps and FAKE.beeps[0] == (600, 40)  # progress beep at the start
		assert FAKE.messages[-1] == "No changes since last viewed"
		assert plugin._beeper is None
		# A second check while the first is gone works; a growth is reported.
		done.clear()
		plugin.monitor._fetch = lambda name, etag=None: okResult([release(1, "v1", [asset(1, 9)])])
		plugin.script_checkNow(None)
		assert done.wait(5)
		assert FAKE.messages[-1] == "Changed since last viewed: 2 of 2"
	finally:
		plugin.terminate()


def test_backgroundAnnouncement(tmp_path):
	package, plugin = makePlugin(tmp_path)
	try:
		from githubStatMonitor.monitor import CycleResult
		result = CycleResult(False)
		result.changed = ["Owner/alpha-for-nvda"]
		FAKE.messages.clear()
		plugin._handleCycleDone(result)
		assert FAKE.messages == []  # announce is off by default
		FAKE.conf["githubStatMonitor"] = {
			"interval": 60, "mode": "latest", "listed": "all", "nameFormat": "repoShort",
			"announce": "speech", "markSeenOnClose": True,
		}
		plugin._handleCycleDone(result)
		assert FAKE.messages == ["Download counts changed: alpha"]
	finally:
		plugin.terminate()


def test_showResultsWithNothingChangedSaysSo(tmp_path):
	package, plugin = makePlugin(tmp_path)
	try:
		plugin.store.setRepos(["a/one"])
		from githubStatMonitor.client import FetchResult
		plugin.store.applyResult("a/one", okResult([release(1, "v1", [asset(1, 5)])]), 1)
		FAKE.conf["githubStatMonitor"] = {
			"interval": 60, "mode": "latest", "listed": "changed", "nameFormat": "repo",
			"announce": "off", "markSeenOnClose": True,
		}
		FAKE.messages.clear()
		plugin.script_showResults(None)
		assert FAKE.messages == ["No changes since last viewed"]
		assert package.ResultsDialog.instance is None
	finally:
		plugin.terminate()
