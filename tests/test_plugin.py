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
	repo = Row("repo", "a/b", "a/b", "b", count=7, delta=3, path=("a/b",))
	assert dialogs.formatRow(repo) == ("b", "7")
	assert dialogs.formatRow(repo, True) == ("b", "7 (+3)")
	assert dialogs.formatRow(Row("repo", "a/b", "a/b", "b", count=7, delta=0), True) == ("b", "7")
	assert dialogs.formatRow(Row("repo", "a/b", "a/b", "b", count=7, delta=7, isNew=True), True) == ("b", "7 (New)")
	beta = Row("release", "a/b#1", "a/b", "v1", count=0, prerelease=True)
	assert dialogs.formatRow(beta) == ("v1 (pre-release)", "0")
	assert dialogs.formatRow(Row("error", "k", "x/y", "x", errorKind="notFound"), True)[1] == "Repository not found"
	assert dialogs.formatRow(Row("error", "k", "x/y", "x", errorKind="http", errorDetail="500"))[1] == "Error 500"
	assert dialogs.formatRow(Row("pending", "k", "x/y", "x"))[1] == "Not checked yet"
	assert dialogs.formatRow(Row("repo", "k", "x/y", "x", count=None), True)[1] == "No releases"
	assert dialogs.formatRow(Row("asset", "k", "x/y", "f.zip", count=2, delta=1), True) == ("f.zip", "2 (+1)")
	long = dialogs.formatRow(Row("repo", "k", "x/y", "x" * 800, count=1))[0]
	assert len(long.encode("utf-16-le")) // 2 <= 500
	assert dialogs.formatAge(10) == "just now" and dialogs.formatAge(300) == "5 min ago"
	assert dialogs.formatAge(7300) == "2 h ago" and dialogs.formatAge(200000) == "2 d ago"


def test_titlesAndStatusText():
	from githubStatMonitor import dialogs
	from githubStatMonitor.rows import repoKey
	from githubStatMonitor.store import Store
	store = Store(None)
	assert dialogs.levelTitle(store.buildView(), (), "repo") == "GitHub Stat Monitor, no repositories"
	store.setRepos(["Owner/alpha"])
	store.applyResult("Owner/alpha", okResult([release(5, "v5", [asset(1, 3), asset(2, 4)]), release(4, "v4", [asset(3, 1)])]), 1)
	view = store.buildView()
	key = repoKey("Owner/alpha")
	assert dialogs.levelTitle(view, (), "repo") == "GitHub Stat Monitor, not checked yet"
	store.setLastCheck(__import__("time").time() - 300)
	assert dialogs.levelTitle(store.buildView(), (), "repo") == "GitHub Stat Monitor, checked 5 min ago"
	assert dialogs.levelTitle(view, (key,), "repo") == "alpha, total 8"
	assert dialogs.levelTitle(view, (key, 5), "ownerRepo") == "Owner/alpha, v5, total 7"
	assert [dialogs.levelLabel(path) for path in ((), (key,), (key, 5))] == ["All repositories:", "Releases:", "Files:"]
	assert dialogs.levelLabel((), True) == "Changed repositories:" and dialogs.levelLabel((key,), True) == "Releases:"
	assert dialogs.rateText(None, 100) == "GitHub requests: not known yet"
	rate = {"limit": 60, "remaining": 53, "reset": 1000 + 12 * 60, "seen": 1000}
	assert dialogs.rateText(rate, 1000) == "GitHub requests: 7 of 60 used, resets in 12 min"
	assert dialogs.rateText(rate, 1000 + 12 * 60 - 20) == "GitHub requests: 7 of 60 used, resets in 20 s"
	assert dialogs.rateText(rate, 1000 + 13 * 60) == "GitHub requests: 0 of 60 used"
	assert dialogs.rateText({"limit": None, "remaining": 0, "reset": 5000, "seen": 1}, 4999).startswith("GitHub requests: 60 of 60 used")


def test_settingsHelpers():
	from githubStatMonitor import settings
	assert settings.intervalLabel(0) == "Off" and settings.intervalLabel(45) == "45 minutes"
	assert settings.intervalLabel(60) == "1 hour" and settings.intervalLabel(1440) == "24 hours"
	assert settings.INTERVAL_MINUTES[settings.nearestInterval(37)] == 30
	assert settings.INTERVAL_MINUTES[settings.nearestInterval(60)] == 60


def test_requestsPerHourAndTheSuggestedInterval():
	from githubStatMonitor import settings
	assert settings.requestsPerHour(12, 10) == 72 and settings.requestsPerHour(12, 0) == 0
	assert settings.suggestInterval(12) == 15  # 48 requests per hour, the most that is allowed for checks
	assert settings.suggestInterval(5) == 10 and settings.suggestInterval(20) == 30
	assert settings.suggestInterval(1) == 5 and settings.suggestInterval(0) == 5
	assert settings.suggestInterval(4000) is None


def makePlugin(tmp_path):
	sys.modules["globalVars"].appArgs.configPath = str(tmp_path)
	FAKE.conf.clear()
	package = importlib.import_module("githubStatMonitor")
	plugin = package.GlobalPlugin()
	return package, plugin


def test_pluginLifecycleAndRegistration(tmp_path):
	from gui.settingsDialogs import NVDASettingsDialog
	from githubStatMonitor import settings as settings_
	package, plugin = makePlugin(tmp_path)
	try:
		assert package.GithubStatMonitorSettingsPanel in NVDASettingsDialog.categoryClasses
		assert plugin._intervalSeconds == 3600
		for name in ("script_checkNow", "script_showResults"):
			assert callable(getattr(plugin, name))
			assert "gesture" not in getattr(plugin, name).scriptMetadata
		assert not hasattr(plugin, "script_showAllResults") and not hasattr(plugin, "script_manageRepositories")
		assert settings_.runtime.openWindow == plugin._openWindowFromSettings
	finally:
		plugin.terminate()
	assert package.GithubStatMonitorSettingsPanel not in NVDASettingsDialog.categoryClasses
	assert not plugin.monitor._thread.is_alive() or plugin.monitor._stop.is_set()
	assert settings_.runtime.openWindow is None


class FakeWindow:
	"""Stands in for ResultsDialog, which needs real windows."""

	instance = None
	made = []

	def __init__(self, parent, host, view, mode, onlyChanged, nameStyle, showChange, sort, markSeen, modal=False):
		self.args = dict(
			host=host, mode=mode, onlyChanged=onlyChanged, nameStyle=nameStyle, showChange=showChange,
			sort=sort, markSeen=markSeen, modal=modal, repos=len(view.views),
		)
		FakeWindow.made.append(self.args)
		self.events = []

	def Show(self):
		self.events.append("show")

	def ShowModal(self):
		self.events.append("modal")
		return 0

	def Destroy(self):
		self.events.append("destroy")

	def Raise(self):
		self.events.append("raise")


def useFakeWindow(package):
	FakeWindow.instance = None
	FakeWindow.made = []
	original = package.ResultsDialog
	package.ResultsDialog = FakeWindow
	return original


def test_noRepositoriesMessages(tmp_path):
	package, plugin = makePlugin(tmp_path)
	original = useFakeWindow(package)
	try:
		FAKE.messages.clear()
		plugin.script_checkNow(None)
		assert FAKE.messages and FAKE.messages[0].startswith("No repositories")
		# The window is where repositories are added, so it opens even with the "changed only" listing.
		FAKE.conf["githubStatMonitor"] = dict(FAKE.conf["githubStatMonitor"], listed="changed")
		plugin.script_showResults(None)
		assert len(FakeWindow.made) == 1 and FakeWindow.made[0]["repos"] == 0
		assert FakeWindow.made[0]["onlyChanged"] is False
	finally:
		package.ResultsDialog = original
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
		import time
		for attempt in range(200):  # the beeper begins when GitHub has answered, in a thread of its own
			if FAKE.beeps:
				break
			time.sleep(0.01)
		assert FAKE.beeps and FAKE.beeps[0] == (600, 40)  # progress beep, after the first answer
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


def test_theProgressBeepIsSilentWhenTheCheckIsRefusedBecauseOfTheLimit(tmp_path):
	import time
	from githubStatMonitor.client import FetchResult
	package, plugin = makePlugin(tmp_path)
	try:
		plugin.store.setRepos(["a/one", "a/two"])
		done = threading.Event()
		original = plugin._onCycleDone

		def wrapped(result):
			original(result)
			done.set()
		plugin.monitor._onCycleDone = wrapped
		# A limit that is already known: no request is sent, so nothing answers and nothing beeps.
		plugin.monitor._blockedUntil = time.time() + 600
		FAKE.messages.clear()
		FAKE.beeps.clear()
		plugin.script_checkNow(None)
		assert done.wait(5)
		time.sleep(0.2)
		assert FAKE.beeps == [] and FAKE.messages[-1].startswith("GitHub rate limit reached")
		assert plugin._beeper is None
		# The first request is refused: the same.
		plugin.monitor._blockedUntil = 0

		def refuse(name, etag=None):
			result = FetchResult("rateLimited")
			result.errorKind = "rateLimited"
			result.rateReset = int(time.time()) + 600
			return result
		plugin.monitor._fetch = refuse
		done.clear()
		FAKE.messages.clear()
		plugin.script_checkNow(None)
		assert done.wait(5)
		time.sleep(0.2)
		assert FAKE.beeps == [] and FAKE.messages[-1].startswith("GitHub rate limit reached")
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
			"interval": 60, "mode": "latest", "listed": "all", "nameFormat": "repo",
			"announce": "speech", "markSeenOnClose": True,
		}
		plugin._handleCycleDone(result)
		assert FAKE.messages == ["Download counts changed: alpha-for-nvda"]
		plugin.store.setEntries([("Owner/alpha-for-nvda", "Alpha")])
		FAKE.messages.clear()
		plugin._handleCycleDone(result)
		assert FAKE.messages == ["Download counts changed: Alpha"]
	finally:
		plugin.terminate()


def test_showResultsWithNothingChangedSaysSoAndTwiceForcesTheWindow(tmp_path):
	package, plugin = makePlugin(tmp_path)
	original = useFakeWindow(package)
	try:
		plugin.store.setRepos(["a/one"])
		plugin.store.applyResult("a/one", okResult([release(1, "v1", [asset(1, 5)])]), 1)
		FAKE.conf["githubStatMonitor"] = {
			"interval": 60, "mode": "latest", "listed": "changed", "nameFormat": "repo",
			"announce": "off", "markSeenOnClose": True, "showChange": True, "sort": "mostFirst",
		}
		FAKE.messages.clear()
		FAKE.repeats.count = 0
		plugin.script_showResults(None)
		assert FAKE.messages == ["No changes since last viewed"] and FakeWindow.made == []
		FAKE.repeats.count = 1  # pressed again quickly
		plugin.script_showResults(None)
		assert len(FakeWindow.made) == 1
		args = FakeWindow.made[0]
		assert args["onlyChanged"] is False and args["showChange"] is True and args["sort"] == "mostFirst"
		assert args["markSeen"] == plugin._markSeen and args["modal"] is False and args["host"] is plugin
		assert FAKE.mainFrame.calls[-1] == "pre"  # the window brackets itself with postPopup when it closes
		# Something changed: the first press opens the window with the changed ones only.
		FakeWindow.instance = package.ResultsDialog.instance = None
		plugin.store.applyResult("a/one", okResult([release(1, "v1", [asset(1, 9)])]), 2)
		FAKE.repeats.count = 0
		plugin.script_showResults(None)
		assert len(FakeWindow.made) == 2 and FakeWindow.made[1]["onlyChanged"] is True
	finally:
		package.ResultsDialog = original
		plugin.terminate()


def test_showResultsRaisesTheOpenWindow(tmp_path):
	package, plugin = makePlugin(tmp_path)
	original = useFakeWindow(package)
	try:
		plugin.store.setRepos(["a/one"])
		plugin.store.applyResult("a/one", okResult([release(1, "v1", [asset(1, 5)])]), 1)
		opened = FakeWindow(None, plugin, plugin.store.buildView(), "latest", False, "repo", False, "manual", None)
		opened.list = types.SimpleNamespace(SetFocus=lambda: opened.events.append("focus"))
		package.ResultsDialog.instance = opened
		FakeWindow.made = []
		plugin.script_showResults(None)
		assert FakeWindow.made == [] and opened.events == ["raise", "focus"]
	finally:
		package.ResultsDialog.instance = None
		package.ResultsDialog = original
		plugin.terminate()


def test_firstShowFetchesWhenNothingWasFetched(tmp_path):
	package, plugin = makePlugin(tmp_path)
	original = useFakeWindow(package)
	try:
		plugin.store.setRepos(["a/one"])
		done = threading.Event()
		plugin.monitor._fetch = lambda name, etag=None: okResult([release(1, "v1", [asset(1, 5)])])
		wrapped = plugin._onCycleDone

		def finished(result):
			wrapped(result)
			done.set()
		plugin.monitor._onCycleDone = finished
		FAKE.conf["githubStatMonitor"] = dict(FAKE.conf["githubStatMonitor"], listed="all")
		plugin.script_showResults(None)
		assert done.wait(5)
		assert len(FakeWindow.made) == 1  # the window opened after the check
	finally:
		package.ResultsDialog.instance = None
		package.ResultsDialog = original
		plugin.terminate()


def test_windowFromSettingsIsModalAndRepositoryChangesAreSaved(tmp_path):
	package, plugin = makePlugin(tmp_path)
	original = useFakeWindow(package)
	try:
		from githubStatMonitor import settings as settings_
		plugin.store.setRepos(["a/one"])
		settings_.runtime.openWindow(object())
		assert FakeWindow.made[0]["modal"] is True and FakeWindow.made[0]["onlyChanged"] is False
		assert package.ResultsDialog.instance is None
		plugin.store.setEntries([("a/one", "One"), ("a/two", "")])
		plugin.repositoriesChanged()
		import json
		saved = json.load(open(str(tmp_path / "githubStatMonitor.json"), encoding="utf-8"))
		assert saved["repos"] == ["a/one", "a/two"] and saved["aliases"] == {"a/one": "One"}
	finally:
		package.ResultsDialog = original
		plugin.terminate()


def test_refreshFromTheResultsWindow(tmp_path):
	package, plugin = makePlugin(tmp_path)
	try:
		plugin.store.setRepos(["a/one", "a/two"])
		fetched = []
		done = threading.Event()
		plugin.monitor._fetch = lambda name, etag=None: fetched.append(name) or okResult([release(1, "v1", [asset(1, 5)])])
		original = plugin._onCycleDone

		def wrapped(result):
			original(result)
			done.set()
		plugin.monitor._onCycleDone = wrapped
		answers = []

		def onDone(result):
			answers.append((result.checked, result.ok))
			return True
		FAKE.messages.clear()
		assert plugin.startRefresh(["a/two"], onDone) is True
		assert done.wait(5)
		assert fetched == ["a/two"] and answers == [(1, 1)]
		assert FAKE.messages == []  # the window speaks, not the plugin
		assert plugin._manualDone is None and plugin._beeper is None
		# When the window does not take the result over, the usual summary is spoken.
		done.clear()
		assert plugin.startRefresh(None, lambda result: False) is True
		assert done.wait(5)
		assert FAKE.messages[-1].startswith(("No changes", "Changed since"))
		from githubStatMonitor.monitor import CycleResult
		assert plugin.problemText(CycleResult(True)) is None
	finally:
		plugin.terminate()


class FocusEvent:
	def __init__(self, handle, row):
		self.windowHandle = handle
		self.IAccessibleChildID = row


def test_repeatedFocusEventForTheSameRowIsDroppedForAShortTime(tmp_path, monkeypatch):
	import time as timeModule
	package, plugin = makePlugin(tmp_path)
	try:
		spoken = []

		def deliver(handle, row):
			plugin.event_gainFocus(FocusEvent(handle, row), lambda: spoken.append((handle, row)))
		deliver(1, 1)
		deliver(1, 1)
		assert spoken == [(1, 1), (1, 1)]  # nothing is dropped unless the window asked for it
		spoken.clear()
		plugin.armFocusGuard(7)
		deliver(7, 3)
		deliver(7, 3)  # the repeat for the row that already had the focus
		deliver(7, 4)  # an arrow key moved to another row
		deliver(7, 4)
		deliver(9, 4)  # another window is never touched
		deliver(9, 4)
		assert spoken == [(7, 3), (7, 4), (9, 4), (9, 4)]
		# Objects without a row (not a list item) pass.
		plugin.event_gainFocus(types.SimpleNamespace(windowHandle=7), lambda: spoken.append("object"))
		plugin.event_gainFocus(types.SimpleNamespace(windowHandle=7), lambda: spoken.append("object"))
		assert spoken[-2:] == ["object", "object"]
		# After the short time everything passes again.
		plugin._focusGuard["until"] = timeModule.time() - 1
		spoken.clear()
		deliver(7, 4)
		deliver(7, 4)
		assert spoken == [(7, 4), (7, 4)]
	finally:
		plugin.terminate()


def test_wantedKindsOfRelease():
	from githubStatMonitor import settings as settings_
	assert settings_.isWantedRelease("all", True) and settings_.isWantedRelease("all", False)
	assert settings_.isWantedRelease("stable", False) and not settings_.isWantedRelease("stable", True)
	assert settings_.isWantedRelease("prerelease", True) and not settings_.isWantedRelease("prerelease", False)
	assert [key for key, label in settings_.NEW_RELEASE_CHOICES] == ["off", "speech", "dialog"]
	assert [key for key, label in settings_.RELEASE_KIND_CHOICES] == ["all", "stable", "prerelease"]


def newReleaseResult():
	from githubStatMonitor.monitor import CycleResult
	result = CycleResult(False)
	result.newReleases = [("Owner/alpha", 7, "v2", False), ("Owner/alpha", 6, "v2-beta", True)]
	return result


def test_newReleasesAreSpokenAccordingToTheSettings(tmp_path):
	package, plugin = makePlugin(tmp_path)
	try:
		plugin.store.setEntries([("Owner/alpha", "Alpha")])
		conf = FAKE.conf["githubStatMonitor"]
		FAKE.messages.clear()
		plugin._handleCycleDone(newReleaseResult())
		assert FAKE.messages == []  # off by default
		conf["newRelease"] = "speech"
		plugin._handleCycleDone(newReleaseResult())
		assert FAKE.messages == ["New release: Alpha v2, Alpha v2-beta (pre-release)"]
		conf["releaseKinds"] = "stable"
		plugin._handleCycleDone(newReleaseResult())
		assert FAKE.messages[-1] == "New release: Alpha v2"
		conf["releaseKinds"] = "prerelease"
		plugin._handleCycleDone(newReleaseResult())
		assert FAKE.messages[-1] == "New release: Alpha v2-beta (pre-release)"
		count = len(FAKE.messages)
		result = newReleaseResult()
		result.newReleases = [("Owner/alpha", 7, "v2", False)]
		plugin._handleCycleDone(result)
		assert len(FAKE.messages) == count  # nothing of the wanted kind
	finally:
		plugin.terminate()


class FakeMessageDialog:
	answers = []
	asked = []

	def __init__(self, parent, message, title, style):
		FakeMessageDialog.asked.append((message, title))

	def ShowModal(self):
		return FakeMessageDialog.answers.pop(0)

	def Destroy(self):
		pass


class FakeInfo:
	shown = []
	links = []
	files = []

	def __init__(self, parent, title, text, address=None, download=None, files=None):
		FakeInfo.shown.append((title, text))
		FakeInfo.links.append((address, download))
		FakeInfo.files.append(files)

	def ShowModal(self):
		return 0

	def Destroy(self):
		pass


def test_newReleasesCanBeAskedAboutInDialogs(tmp_path, monkeypatch):
	package, plugin = makePlugin(tmp_path)
	try:
		wx = package.wx
		monkeypatch.setattr(wx, "CallAfter", lambda function, *args: function(*args), raising=False)
		monkeypatch.setattr(wx, "MessageDialog", FakeMessageDialog, raising=False)
		monkeypatch.setattr(package, "InfoDialog", FakeInfo)
		FakeMessageDialog.answers = [wx.ID_YES, wx.ID_NO]
		FakeMessageDialog.asked = []
		FakeInfo.shown = []
		plugin.store.setEntries([("Owner/alpha", "Alpha")])
		plugin.store.applyResult(
			"Owner/alpha", okResult([release(7, "v2", [asset(1, 5)]), release(6, "v2-beta", [asset(2, 1)], True)]), 1,
		)
		FAKE.conf["githubStatMonitor"]["newRelease"] = "dialog"
		FAKE.messages.clear()
		FAKE.mainFrame.calls.clear()
		plugin._handleCycleDone(newReleaseResult())
		assert [asked[0] for asked in FakeMessageDialog.asked] == [
			"New release: Alpha v2\n\nShow its details?", "New release: Alpha v2-beta (pre-release)\n\nShow its details?",
		]
		assert [title for title, text in FakeInfo.shown] == ["Information: Alpha, v2"]  # only the first was said yes to
		assert FakeInfo.links == [("https://github.com/Owner/alpha/releases/tag/v2", None)]
		assert FakeInfo.files == [[(
			"file1.nvda-addon", "5", "1000 bytes",
			"https://github.com/Owner/alpha/releases/download/v2/file1.nvda-addon",
		)]]
		assert plugin._pendingAlerts == [] and not plugin._alertOpen and FAKE.messages == []
		assert FAKE.mainFrame.calls.count("pre") == FAKE.mainFrame.calls.count("post") == 3
		# A release that is not stored any more has no details to show.
		FakeMessageDialog.answers = [wx.ID_YES]
		result = newReleaseResult()
		result.newReleases = [("Owner/alpha", 99, "v9", False)]
		plugin._handleCycleDone(result)
		assert FAKE.messages[-1] == "The details of this release are not available"
		# While a dialog is open, new releases wait in line and no second dialog is started.
		plugin._alertOpen = True
		started = []
		monkeypatch.setattr(wx, "CallAfter", lambda function, *args: started.append(function), raising=False)
		plugin._handleCycleDone(newReleaseResult())
		assert len(plugin._pendingAlerts) == 2 and started == []
	finally:
		plugin.terminate()


def test_toolsMenuItemOpensTheWindowWithEveryRepository(tmp_path):
	tray = sys.modules["gui"].mainFrame.sysTrayIcon
	package, plugin = makePlugin(tmp_path)
	original = useFakeWindow(package)
	try:
		assert [item.label for item in tray.toolsMenu.items] == ["GitHub Stat &Monitor..."]
		item = tray.toolsMenu.items[0]
		plugin.store.setRepos(["a/one"])
		plugin.store.applyResult("a/one", okResult([release(1, "v1", [asset(1, 5)])]), 1)
		FAKE.conf["githubStatMonitor"]["listed"] = "changed"
		tray.bound[id(item)](None)
		assert len(FakeWindow.made) == 1 and FakeWindow.made[0]["onlyChanged"] is False and FakeWindow.made[0]["repos"] == 1
	finally:
		package.ResultsDialog.instance = None
		package.ResultsDialog = original
		plugin.terminate()
	assert tray.toolsMenu.items == [] and tray.bound == {}


def test_pluginWorksWithoutAToolsMenu(tmp_path, monkeypatch):
	monkeypatch.delattr(sys.modules["gui"].mainFrame, "sysTrayIcon")
	package, plugin = makePlugin(tmp_path)
	try:
		assert plugin._menuItem is None
	finally:
		plugin.terminate()
