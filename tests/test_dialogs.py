# -*- coding: UTF-8 -*-
# Drives the logic of the statistics window with fake controls, since real windows need NVDA and wx.

import time
import types

import pytest

import nvdaStubs  # noqa: F401
from conftest import FAKE
from helpers import asset, okResult, release

from githubStatMonitor import dialogs
from githubStatMonitor.rows import repoKey
from githubStatMonitor.store import Store

wx = dialogs.wx


class FakeList:
	def __init__(self):
		self.count = 0
		self.focused = -1
		self.selected = -1
		self.calls = []
		self.hasFocus = True

	def HasFocus(self):
		return self.hasFocus

	def GetHandle(self):
		return 4321

	def SetItemCount(self, count):
		self.count = count

	def RefreshItems(self, first, last):
		self.calls.append(("refresh", first, last))

	def GetFocusedItem(self):
		return self.focused

	def SetItemState(self, index, state, mask):
		if index < 0:
			self.calls.append("clear")
			self.focused = self.selected = -1
		else:
			self.calls.append(("state", index))
			self.focused = self.selected = index

	def Select(self, index):
		self.calls.append(("select", index))
		self.selected = index

	def Focus(self, index):
		self.calls.append(("focus", index))
		self.focused = index

	def EnsureVisible(self, index):
		pass

	def SetFocus(self):
		self.calls.append("setfocus")
		self.hasFocus = True


class FakeButton:
	def __init__(self):
		self.enabled = True
		self.visible = True
		self.label = ""
		self.hasFocus = False
		self.order = []

	def Enable(self, value):
		self.enabled = value
		self.order.append("enable")

	def Show(self, value):
		self.visible = value
		self.order.append("show")

	def SetLabel(self, label):
		self.label = label

	def SetFocus(self):
		self.hasFocus = True


class FakeLabel:
	label = ""

	def SetLabel(self, label):
		self.label = label


class FakeStatus:
	text = ""

	def SetStatusText(self, text, field=0):
		self.text = text


class FakeKey:
	def __init__(self, code, ctrl=False, alt=False, shift=False):
		self.code, self.ctrl, self.alt, self.shift = code, ctrl, alt, shift
		self.skipped = False

	def GetKeyCode(self):
		return self.code

	def ControlDown(self):
		return self.ctrl

	def AltDown(self):
		return self.alt

	def ShiftDown(self):
		return self.shift

	def HasModifiers(self):
		return self.ctrl or self.alt

	def Skip(self):
		self.skipped = True


class FakeHost:
	def __init__(self, store):
		self.store = store
		self.refreshes = []
		self.changes = 0
		self.guards = []

	def startRefresh(self, names, onDone):
		self.refreshes.append(names)
		self.onDone = onDone
		return True

	def problemText(self, result):
		return None

	def repositoriesChanged(self):
		self.changes += 1

	def armFocusGuard(self, handle):
		self.guards.append(handle)


class Window(dialogs.ResultsDialog):
	"""The real logic of the window on fake controls."""

	def __init__(self, host, mode="latest", onlyChanged=False, showChange=False, sort="manual", modal=False):
		self.title = ""
		self.layouts = 0
		self._closing = False
		self._modal = modal
		self._host = host
		self._view = host.store.buildView()
		self._mode = mode
		self._onlyChanged = onlyChanged
		self._nameStyle = "repo"
		self._showChange = showChange
		self._sort = sort
		self.seen = []
		self._markSeen = self.seen.append
		self._path = ()
		self._cache = {}
		self.ended = []
		self.destroyed = False
		self.rows = self._buildRows()
		self.list = FakeList()
		self.label = FakeLabel()
		self.statusBar = FakeStatus()
		for name in ("addButton", "refreshButton", "refreshAllButton", "toggleButton", "sortButton", "closeButton"):
			setattr(self, name, FakeButton())
		self.SetTitle(self._title())
		self._updateControls()
		self.list.SetItemCount(len(self.rows))

	def SetTitle(self, title):
		self.title = title

	def GetTitle(self):
		return self.title

	def Layout(self):
		self.layouts += 1

	def EndModal(self, code):
		self.ended.append(code)

	def Destroy(self):
		self.destroyed = True


def makeStore(*repos):
	store = Store(None)
	store.setRepos([name for name, releases in repos])
	for name, releases in repos:
		store.applyResult(name, okResult(releases), 1)
	return store


def threeRepos():
	return makeStore(
		("o/alpha", [release(2, "v2", [asset(21, 5), asset(22, 1)]), release(1, "v1", [asset(11, 9)])]),
		("o/beta", [release(3, "v3", [asset(31, 40)])]),
		("o/gamma", [release(4, "v4", [asset(41, 2)])]),
	)


def names(window):
	return [row.name for row in window.rows]


def say():
	return list(FAKE.messages)


@pytest.fixture(autouse=True)
def quiet():
	FAKE.messages.clear()
	FAKE.mainFrame.calls.clear()
	yield
	dialogs.ResultsDialog.instance = None


def test_topLevelStartsWithEveryControlUsable():
	window = Window(FakeHost(threeRepos()))
	assert names(window) == ["alpha", "beta", "gamma"] and window.list.count == 3
	assert window.title == "GitHub Stat Monitor, all repositories, not checked yet"
	for button in (window.addButton, window.refreshAllButton, window.toggleButton, window.sortButton):
		assert button.visible and button.enabled
	assert window.toggleButton.label == "&Show only changed" and window.refreshButton.enabled


def test_enteringARepositoryHidesAndDisablesTheTopLevelButtonsTogether():
	window = Window(FakeHost(threeRepos()))
	window.onActivated(types.SimpleNamespace(GetIndex=lambda: 0))
	assert window._path == (repoKey("o/alpha"),)
	assert window.title == "alpha, total 15" and window.label.label == "Releases:"
	assert names(window) == ["v2", "v1"]
	for button in (window.addButton, window.refreshAllButton, window.toggleButton, window.sortButton):
		assert not button.visible and not button.enabled  # hidden and disabled, never one without the other
	assert window.refreshButton.visible and window.refreshButton.enabled
	assert say()[-1] == "alpha, total 15"
	# One more level, then back up with Left and Backspace; the row we came from is focused again.
	window.list.focused = 0
	window.onKeyDown(FakeKey(wx.WXK_RIGHT))
	assert window.title == "alpha, v2, total 6" and names(window) == ["file21.nvda-addon", "file22.nvda-addon"]
	left = FakeKey(wx.WXK_LEFT)
	window.onKeyDown(left)
	assert window._path == (repoKey("o/alpha"),) and window.list.focused == 0 and not left.skipped
	window.onKeyDown(FakeKey(wx.WXK_BACK))
	assert window._path == () and window.list.focused == 0 and window.label.label == "Repositories:"
	assert window.addButton.visible and window.addButton.enabled and say()[-1] == "Repositories"
	# At the top level Left is not ours, and a row that cannot be opened ignores Right.
	left = FakeKey(wx.WXK_LEFT)
	window.onKeyDown(left)
	assert left.skipped
	window.list.focused = 0
	window.onKeyDown(FakeKey(wx.WXK_RIGHT))
	window.onKeyDown(FakeKey(wx.WXK_RIGHT))  # a release row has files, so it opens; this goes one deeper
	last = FakeKey(wx.WXK_RIGHT)
	window.list.focused = 0
	window.onKeyDown(last)
	assert last.skipped  # files have nothing to open


def test_theFirstFocusSequenceMatchesTheRepositoryDialogs():
	window = Window(FakeHost(threeRepos()))
	window.list.calls.clear()
	window._focusRow(0, clear=True)
	assert window.list.calls == ["clear", ("select", 0), ("focus", 0)]
	window.list.calls.clear()
	window._focusRow(1)  # later moves are one change of state: one notification for NVDA to read
	assert window.list.calls == [("state", 1)] and window.list.focused == window.list.selected == 1


def test_refreshKeysAndButtons():
	host = FakeHost(threeRepos())
	window = Window(host)
	window.list.focused = 1
	window.onCharHook(FakeKey(wx.WXK_F5))
	window.onCharHook(FakeKey(wx.WXK_F5, ctrl=True))
	assert host.refreshes == [["o/beta"], None]
	other = FakeKey(wx.WXK_F2)
	window.onCharHook(other)
	assert other.skipped
	# Inside a repository F5 refreshes that repository and Ctrl+F5 does nothing.
	window.list.focused = 0
	window.onKeyDown(FakeKey(wx.WXK_RIGHT))
	window.list.focused = 0
	host.refreshes.clear()
	window.onCharHook(FakeKey(wx.WXK_F5))
	window.onCharHook(FakeKey(wx.WXK_F5, ctrl=True))
	window._refreshAll()
	assert host.refreshes == [["o/alpha"]]


def test_refreshAnswerRebuildsTheListAndSaysSo():
	host = FakeHost(threeRepos())
	window = Window(host)
	window.list.focused = 1
	host.store.applyResult("o/beta", okResult([release(3, "v3", [asset(31, 99)])]), 2)
	host.store.setRate(60, 50, int(time.time()) + 600, 1.0)
	assert window._onRefreshed(types.SimpleNamespace()) is True
	assert window.rows[1].count == 99 and window.list.focused == 1
	assert say()[-1] == "Refreshed" and window.statusBar.text.startswith("GitHub requests: 10 of 60 used, resets in")
	window._closing = True
	assert window._onRefreshed(types.SimpleNamespace()) is None  # a closed window leaves the result to the plugin


def test_toggleBetweenChangedAndAll():
	store = threeRepos()
	store.applyResult("o/beta", okResult([release(3, "v3", [asset(31, 45)])]), 2)
	window = Window(FakeHost(store), onlyChanged=True)
	assert names(window) == ["beta"] and window.title.startswith("GitHub Stat Monitor, changed only")
	assert window.toggleButton.label == "&Show all repositories"
	window._toggleListed()
	assert names(window) == ["alpha", "beta", "gamma"] and window.title.startswith("GitHub Stat Monitor, all repositories")
	assert window.toggleButton.label == "&Show only changed" and say()[-1] == window.title
	window.list.focused = 1
	window._toggleListed()
	assert names(window) == ["beta"]


def test_nothingChangedGivesAnEmptyListWithFocusOnTheToggle():
	window = Window(FakeHost(threeRepos()), onlyChanged=True)
	assert window.rows == [] and window.title.startswith("GitHub Stat Monitor, no changes")
	window._render()
	assert window.toggleButton.hasFocus and say()[-1] == window.title


def test_inlineChangeAndSortUseTheSettings():
	store = threeRepos()
	store.applyResult("o/gamma", okResult([release(4, "v4", [asset(41, 7)])]), 2)
	window = Window(FakeHost(store), showChange=True)
	assert [window.getCellText(i, 1) for i in range(3)] == ["6", "40", "7 (+5)"]
	window.setSort("mostFirst", "Most downloads first")
	assert names(window) == ["beta", "gamma", "alpha"] and say()[-1] == "Most downloads first"
	window.setSort("leastFirst", "Fewest downloads first")
	assert names(window) == ["alpha", "gamma", "beta"]
	window.setSort("changeFirst", "Most new downloads first")
	assert names(window) == ["gamma", "alpha", "beta"]  # gamma has +5, the others no change keep their order
	assert window.getCellText(0, 1) == "7 (+5)"
	window._showChange = False
	window._cache.clear()
	assert window.getCellText(0, 1) == "7"


def test_renameWithF2(monkeypatch):
	host = FakeHost(threeRepos())
	window = Window(host)
	window.list.focused = 1
	asked = []
	window._ask = lambda title, prompt, value="": asked.append((title, value)) or "  Bee  "
	window.onKeyDown(FakeKey(wx.WXK_F2))
	assert host.store.entries == [("o/alpha", ""), ("o/beta", "Bee"), ("o/gamma", "")]
	assert names(window) == ["alpha", "Bee", "gamma"] and host.changes == 1 and window.list.focused == 1
	assert asked == [("Rename", "")]
	# Cancelling changes nothing; inside a repository F2 is not ours.
	window._ask = lambda *args, **kwargs: None
	window.onKeyDown(FakeKey(wx.WXK_F2))
	assert host.changes == 1
	window.list.focused = 0
	window.onKeyDown(FakeKey(wx.WXK_RIGHT))
	other = FakeKey(wx.WXK_F2)
	window.onKeyDown(other)
	assert other.skipped


def test_removeWithDeleteAsksFirst(monkeypatch):
	host = FakeHost(threeRepos())
	window = Window(host)
	window.list.focused = 1
	monkeypatch.setattr(wx, "MessageBox", lambda *args: wx.NO, raising=False)
	window.onKeyDown(FakeKey(wx.WXK_DELETE))
	assert host.store.repos == ["o/alpha", "o/beta", "o/gamma"] and host.changes == 0
	monkeypatch.setattr(wx, "MessageBox", lambda *args: wx.YES, raising=False)
	window.onKeyDown(FakeKey(wx.WXK_DELETE))
	assert host.store.repos == ["o/alpha", "o/gamma"] and host.changes == 1
	assert names(window) == ["alpha", "gamma"] and window.list.focused == 1  # the next row takes the place
	window.list.focused = 1
	window.onKeyDown(FakeKey(wx.WXK_DELETE))
	assert names(window) == ["alpha"] and window.list.focused == 0
	window.onKeyDown(FakeKey(wx.WXK_DELETE))
	assert window.rows == [] and window.addButton.hasFocus  # an emptied list cannot keep the focus
	assert window.title == "GitHub Stat Monitor, no repositories" and say()[-1] == window.title


def test_moveWithControlUpAndDown():
	host = FakeHost(threeRepos())
	window = Window(host)
	window.list.focused = 0
	key = FakeKey(wx.WXK_DOWN, ctrl=True)
	window.onKeyDown(key)
	assert host.store.repos == ["o/beta", "o/alpha", "o/gamma"] and window.list.focused == 1 and not key.skipped
	window.onKeyDown(FakeKey(wx.WXK_UP, ctrl=True))
	assert host.store.repos == ["o/alpha", "o/beta", "o/gamma"] and window.list.focused == 0
	window.onKeyDown(FakeKey(wx.WXK_UP, ctrl=True))  # already first: nothing happens
	assert host.store.repos == ["o/alpha", "o/beta", "o/gamma"] and host.changes == 2
	# Not while only changed ones are listed or while the list is sorted by downloads.
	window._onlyChanged = True
	window._render()
	window.list.focused = -1
	window._onlyChanged = False
	window.setSort("mostFirst", "x")
	window.list.focused = 0
	window.onKeyDown(FakeKey(wx.WXK_DOWN, ctrl=True))
	assert say()[-1] == "Choose the order as arranged in the list to move repositories" and host.changes == 2
	window.setSort("manual", "y")
	window._onlyChanged = True
	store = host.store
	store.applyResult("o/alpha", okResult([release(2, "v2", [asset(21, 50), asset(22, 1)]), release(1, "v1", [asset(11, 9)])]), 2)
	window._view = store.buildView()
	window._render()
	window.list.focused = 0
	window.onKeyDown(FakeKey(wx.WXK_DOWN, ctrl=True))
	assert say()[-1] == "Show all repositories to change the order" and host.changes == 2
	# Inside a repository Ctrl+Up and Ctrl+Down keep their normal job.
	window._onlyChanged = False
	window._render()
	window.list.focused = 0
	window.onKeyDown(FakeKey(wx.WXK_RIGHT))
	other = FakeKey(wx.WXK_DOWN, ctrl=True)
	window.onKeyDown(other)
	assert other.skipped


def test_addValidatesAndRefusesDuplicates(monkeypatch):
	host = FakeHost(threeRepos())
	window = Window(host)
	answers = iter(["nonsense", "O/ALPHA", "https://github.com/New/Thing/releases", ])
	window._ask = lambda *args, **kwargs: next(answers)
	shown = []
	monkeypatch.setattr(wx, "MessageBox", lambda *args: shown.append(args[0]), raising=False)
	window._add()
	assert [m.split(".")[0] for m in shown] == ["This is not a valid repository", "This repository is already in the list"]
	assert host.store.entries[-1] == ("New/Thing", "") and host.changes == 1
	assert names(window)[-1] == "Thing" and window.rows[window.list.focused].repo == "New/Thing"
	assert window.rows[-1].kind == "pending"
	window._ask = lambda *args, **kwargs: None
	window._add()  # cancelled
	assert host.changes == 1


def test_closingMarksSeenAndBracketsTheNonModalWindow():
	window = Window(FakeHost(threeRepos()))
	dialogs.ResultsDialog.instance = window
	window.onClose(None)
	assert window.seen == [window._view.snapshots] and window.destroyed
	assert FAKE.mainFrame.calls == ["post"] and dialogs.ResultsDialog.instance is None
	window.onClose(None)  # a second close does nothing
	assert FAKE.mainFrame.calls == ["post"]


def test_closingTheModalWindowEndsTheModalLoop():
	window = Window(FakeHost(threeRepos()), modal=True)
	window.onClose(None)
	assert window.ended == [wx.ID_CLOSE] and not window.destroyed and FAKE.mainFrame.calls == []


def test_copyIncludesTheTitleAndTheVisibleRows():
	copied = []
	import api
	original = api.copyToClip
	api.copyToClip = lambda text, notify=False: copied.append(text) or True
	try:
		window = Window(FakeHost(threeRepos()), showChange=True)
		window.onCopy(None)
	finally:
		api.copyToClip = original
	assert copied[0].split("\n") == [window.title, "alpha\t6", "beta\t40", "gamma\t2"]
	assert say()[-1] == "Copied"


def test_sortChosenInTheWindowIsKeptLikeASetting():
	FAKE.conf["githubStatMonitor"] = {"sort": "manual"}
	window = Window(FakeHost(threeRepos()))
	window.setSort("mostFirst", "Most downloads first")
	assert FAKE.conf["githubStatMonitor"]["sort"] == "mostFirst"
	window.setSort("manual", "As arranged in the list")
	assert FAKE.conf["githubStatMonitor"]["sort"] == "manual"


def test_buttonsGiveTheKeyboardBackToTheList(monkeypatch):
	store = threeRepos()
	store.applyResult("o/beta", okResult([release(3, "v3", [asset(31, 45)])]), 2)  # something to list when only changed
	host = FakeHost(store)
	window = Window(host)
	window.list.focused = 0
	for action in (window._toggleListed, window._toggleListed, window._refreshFocused, window._refreshAll):
		window.list.hasFocus = False  # the button had the focus
		window._afterButton(action)
		assert window.list.hasFocus and window.list.calls[-1] == "setfocus"
	# When the list already has the focus nothing is asked of it again.
	window.list.calls.clear()
	window._afterButton(window._refreshFocused)
	assert "setfocus" not in window.list.calls
	# The sort menu and the copy button do the same.
	import api
	api.copyToClip = lambda text, notify=False: True
	window.list.hasFocus = False
	window.onCopy(None)
	assert window.list.hasFocus
	# An emptied list cannot take it; a usable button does.
	window.rows = []
	window.list.hasFocus = False
	window._returnFocus()
	assert window.addButton.hasFocus


def test_listChangesArmTheFocusGuardOnlyWhenTheListHasTheFocus():
	host = FakeHost(threeRepos())
	window = Window(host)
	window._render()
	assert host.guards == [4321]
	window.list.hasFocus = False
	window._render()
	assert host.guards == [4321]  # a list without the focus makes no focus event, so no guard
	window.list.hasFocus = True
	window.list.focused = 0
	window.onKeyDown(FakeKey(wx.WXK_RIGHT))
	assert host.guards == [4321, 4321]
