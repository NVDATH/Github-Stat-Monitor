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
		self.columns = ["Name", "Downloads"]

	def GetColumnCount(self):
		return len(self.columns)

	def InsertColumn(self, index, label, width=None):
		self.columns.insert(index, label)

	def DeleteColumn(self, index):
		del self.columns[index]

	def SetColumnWidth(self, index, width):
		pass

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
		for name in ("addButton", "refreshButton", "refreshAllButton", "toggleButton", "sortButton", "infoButton", "openButton", "downloadButton", "settingsButton", "closeButton"):
			setattr(self, name, FakeButton())
		self.SetTitle(self._title())
		self.label = FakeLabel()
		self.label.SetLabel(dialogs.levelLabel(self._path, onlyChanged))
		self._updateControls()
		self.list.SetItemCount(len(self.rows))

	def SetTitle(self, title):
		self.title = title

	def FromDIP(self, value):
		return value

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
	assert window.title == "GitHub Stat Monitor, not checked yet" and window.label.label == "All repositories:"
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
	assert window._path == () and window.list.focused == 0 and window.label.label == "All repositories:"
	assert window.addButton.visible and window.addButton.enabled and say()[-1] == "All repositories"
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
	assert names(window) == ["beta"] and window.label.label == "Changed repositories:"
	assert window.toggleButton.label == "&Show all repositories"
	assert window.title == "GitHub Stat Monitor, not checked yet"  # the title does not carry the listing
	window._toggleListed()
	assert names(window) == ["alpha", "beta", "gamma"] and window.label.label == "All repositories:"
	assert window.toggleButton.label == "&Show only changed" and say()[-1] == "All repositories"
	window.list.focused = 1
	window._toggleListed()
	assert names(window) == ["beta"]


def test_nothingChangedGivesAnEmptyListWithFocusOnTheToggle():
	window = Window(FakeHost(threeRepos()), onlyChanged=True)
	assert window.rows == [] and window.label.label == "Changed repositories:"
	window._render()
	assert window.toggleButton.hasFocus and say()[-1] == "No changes since last viewed"
	window._toggleListed()
	assert names(window) == ["alpha", "beta", "gamma"] and say()[-1] == "All repositories"
	window._toggleListed()
	assert window.rows == [] and say()[-1] == "No changes since last viewed"  # said once, not twice
	assert say().count("No changes since last viewed") == 2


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


class FakeMenu:
	made = []

	def __init__(self):
		self.items = []
		self.destroyed = False
		FakeMenu.made.append(self)

	def _add(self, label, radio, check=False):
		item = types.SimpleNamespace(label=label, radio=radio, check=check, checked=None, id=100 + len(self.items))
		item.GetId = lambda: item.id
		item.Check = lambda value: setattr(item, "checked", value)
		self.items.append(item)
		return item

	def Append(self, itemId, label):
		return self._add(label, False)

	def AppendRadioItem(self, itemId, label):
		return self._add(label, True)

	def AppendCheckItem(self, itemId, label):
		return self._add(label, False, True)

	def AppendSeparator(self):
		self.items.append(None)

	def Destroy(self):
		self.destroyed = True


def attachMenuFakes(window, monkeypatch, choose=None):
	"""Give the window the menu calls it needs; popping up a menu picks the item labelled choose."""
	FakeMenu.made = []
	monkeypatch.setattr(wx, "Menu", FakeMenu, raising=False)
	bound = {}
	window.Bind = lambda event, handler, id=None: bound.__setitem__(id, handler)
	window.Unbind = lambda event, id=None: bound.pop(id, None)
	window.shownAt = None

	def popupMenu(menu, point):
		window.shownAt = point
		if choose is not None:
			item = next(item for item in menu.items if item is not None and item.label == choose)
			bound[item.id](None)
	window.PopupMenu = popupMenu
	return bound


def contextLabels(window):
	return [None if entry is None else entry[0] for entry in window._contextEntries(window._focusedRow())]


def runContext(window, label):
	dict((entry[0], entry[1]) for entry in window._contextEntries(window._focusedRow()) if entry)[label]()


def test_popupMenuRunsTheChosenItemAndLeavesNoHandlerBehind(monkeypatch):
	window = Window(FakeHost(threeRepos()))
	bound = attachMenuFakes(window, monkeypatch, "Two")
	ran = []
	window._popupMenu([("One", lambda: ran.append(1), None), None, ("Two", lambda: ran.append(2), True)], "here")
	menu = FakeMenu.made[0]
	assert ran == [2] and bound == {} and menu.destroyed and window.shownAt == "here"
	assert [item and (item.label, item.radio, item.checked) for item in menu.items] == [
		("One", False, None), None, ("Two", True, True),
	]


def test_sortMenuChecksTheCurrentOrderAndSpeaksTheLabelWithoutItsAccessKey(monkeypatch):
	from githubStatMonitor import settings
	window = Window(FakeHost(threeRepos()), sort="mostFirst")
	window.sortButton.GetPosition = lambda: types.SimpleNamespace(x=5, y=6)
	window.sortButton.GetSize = lambda: types.SimpleNamespace(height=20)
	bound = attachMenuFakes(window, monkeypatch, "&Fewest downloads first")
	window.onSort(None)
	menu = FakeMenu.made[0]
	assert [item.label for item in menu.items] == [label for key, label in settings.SORT_CHOICES]
	assert [item.checked for item in menu.items] == [False, True, False, False]
	assert window._sort == "leastFirst" and say()[-1] == "Fewest downloads first" and bound == {}


def test_accessKeysOfTheSortLabelsAreDifferent():
	from githubStatMonitor import settings
	labels = [label for key, label in settings.SORT_CHOICES]
	assert all(label.count("&") == 1 for label in labels)
	assert len(set(label.split("&")[1][0].lower() for label in labels)) == len(labels)
	assert settings.plainLabel("Most &new downloads first") == "Most new downloads first"
	assert settings.plainLabel("Fish && &chips") == "Fish & chips"


def test_contextMenuOfARepositoryHasEveryAction():
	host = FakeHost(threeRepos())
	window = Window(host)
	window.list.focused = 1
	assert contextLabels(window) == [
		"&Open\tEnter", "&Info...", "Open on &GitHub\tCtrl+O", "&Refresh repository\tF5", None,
		"Re&name...\tF2", "Watch download &statistics", "Watch new r&eleases", "Move &up\tCtrl+Up",
		"Move &down\tCtrl+Down", "Remo&ve...\tDelete", None, "&Add...",
	]
	keys = [label.split("&")[1][0].lower() for label in contextLabels(window) if label]
	assert len(set(keys)) == len(keys)  # one access key for each item of the menu
	window.list.focused = 0
	assert "Move &up\tCtrl+Up" not in contextLabels(window) and "Move &down\tCtrl+Down" in contextLabels(window)
	window.list.focused = 2
	assert "Move &down\tCtrl+Down" not in contextLabels(window) and "Move &up\tCtrl+Up" in contextLabels(window)
	window.list.focused = 1
	window._sort = "mostFirst"
	assert not any(label and label.startswith("Move") for label in contextLabels(window))
	window._sort = "manual"
	window._onlyChanged = True
	assert not any(label and label.startswith("Move") for label in contextLabels(window))


def test_contextMenuActionsDoWhatTheKeysDo(monkeypatch):
	host = FakeHost(threeRepos())
	window = Window(host)
	window.list.focused = 1
	window._ask = lambda *args, **kwargs: "Bee"
	runContext(window, "Re&name...\tF2")
	assert host.store.aliasOf("o/beta") == "Bee" and names(window) == ["alpha", "Bee", "gamma"]
	runContext(window, "Move &up\tCtrl+Up")
	assert host.store.repos == ["o/beta", "o/alpha", "o/gamma"] and window.list.focused == 0
	monkeypatch.setattr(wx, "MessageBox", lambda *args: wx.YES, raising=False)
	runContext(window, "Remo&ve...\tDelete")
	assert host.store.repos == ["o/alpha", "o/gamma"]
	window._add = lambda: FAKE.messages.append("add")
	runContext(window, "&Add...")
	assert say()[-1] == "add"
	runContext(window, "&Refresh repository\tF5")
	assert host.refreshes == [["o/alpha"]]


def test_contextMenuInsideARepositoryAndWithoutRows():
	window = Window(FakeHost(threeRepos()))
	window.list.focused = 0
	runContext(window, "&Open\tEnter")
	releaseMenu = ["&Open\tEnter", "&Info...", "Open on &GitHub\tCtrl+O", "&Refresh repository\tF5", None, "&Back\tLeft"]
	assert window._path and contextLabels(window) == releaseMenu
	runContext(window, "&Open\tEnter")  # a release opens its files, and a file has nothing to open
	fileMenu = [
		"&Download file\tEnter", "&Info...", "Open on &GitHub\tCtrl+O", "&Refresh repository\tF5", None, "&Back\tLeft",
	]
	assert contextLabels(window) == fileMenu
	for menu in (releaseMenu, fileMenu):
		keys = [label.split("&")[1][0].lower() for label in menu if label]
		assert len(set(keys)) == len(keys)
	runContext(window, "&Back\tLeft")
	runContext(window, "&Back\tLeft")
	assert window._path == ()
	assert [entry[0] for entry in window._contextEntries(None)] == ["&Add..."]


def test_contextMenuEventOpensTheMenuUnderTheFocusedRowOrAtTheMouse(monkeypatch):
	window = Window(FakeHost(threeRepos()))
	window.list.focused = 1
	window.list.GetItemRect = lambda index: types.SimpleNamespace(x=0, y=40, height=20)
	window.list.ClientToScreen = lambda point: point
	window.ScreenToClient = lambda point: point
	attachMenuFakes(window, monkeypatch)
	window.onContextMenu(types.SimpleNamespace(GetPosition=lambda: wx.DefaultPosition))
	assert FakeMenu.made[0].items[0].label == "&Open\tEnter" and window.shownAt is not None
	mouse = object()
	window.onContextMenu(types.SimpleNamespace(GetPosition=lambda: mouse))
	assert window.shownAt is mouse and len(FakeMenu.made) == 2


class FakeInfoDialog:
	made = []
	links = []
	files = []
	destroyed = 0

	def __init__(self, parent, title, text, address=None, download=None, files=None):
		FakeInfoDialog.made.append((title, text))
		FakeInfoDialog.links.append((address, download))
		FakeInfoDialog.files.append(files)

	def ShowModal(self):
		return 0

	def Destroy(self):
		FakeInfoDialog.destroyed += 1


def test_infoHelpers():
	assert dialogs.formatSize(500) == "500 bytes" and dialogs.formatSize(2048) == "2.0 KB"
	assert dialogs.formatSize(5 * 1024 * 1024) == "5.0 MB" and dialogs.formatSize(3 * 1024 ** 3) == "3.0 GB"
	assert dialogs.parsePublished(None) is None and dialogs.parsePublished("nonsense") is None
	assert dialogs.publishedText("", 0) == "" and dialogs.publishedText("nonsense", 0) == ""
	assert dialogs.countText(5, 0, False) == "5" and dialogs.countText(5, 2, False) == "5 (+2)"
	assert dialogs.countText(5, 5, True) == "5 (New)"


def test_infoTextForARepositoryAReleaseAndAFile():
	store = threeRepos()
	store.applyResult(
		"o/alpha",
		okResult([release(2, "v2", [asset(21, 8), asset(22, 1)]), release(1, "v1", [asset(11, 9)], prerelease=True)]),
		2,
	)
	view = store.buildView()
	now = dialogs.parsePublished("2026-01-11T00:00:00Z")
	key = repoKey("o/alpha")
	top = dialogs.buildRows(view, "latest", False, "repo")
	title, text = dialogs.infoText(view, top[0], "repo", now)
	lines = text.split("\n")
	assert title == "Information: alpha"
	assert lines[:3] == [
		"Repository: o/alpha", "Address: https://github.com/o/alpha",
		"Watching: Download statistics and new releases",
	]
	assert lines[3].startswith("Last fetched: ")
	assert lines[4:] == [
		"Releases: 2", "Downloads of all releases: 18 (+3)", "Latest release: v2, 2026-01-01 00:00 UTC (10 d ago)",
		"Downloads of the latest release: 9 (+3)", "", "Releases:",
		"v2, 2026-01-01, downloads: 9 (+3)", "v1 (pre-release), 2026-01-01, downloads: 9",
	]
	releases = dialogs.buildRows(view, "latest", False, "repo", (key,))
	title, text = dialogs.infoText(view, releases[0], "repo", now)
	assert title == "Information: alpha, v2"
	assert text.split("\n") == [
		"Repository: o/alpha", "Release: v2", "Published: 2026-01-01 00:00 UTC (10 d ago)",
		"Address: https://example.invalid/v2", "Downloads: 9 (+3)", "", "Files:",
		"file21.nvda-addon, 1000 bytes, downloads: 8 (+3)", "file22.nvda-addon, 1000 bytes, downloads: 1",
	]
	assert "Release: v1 (pre-release)" in dialogs.infoText(view, releases[1], "repo", now)[1]
	files = dialogs.buildRows(view, "latest", False, "repo", (key, 2))
	title, text = dialogs.infoText(view, files[0], "repo", now)
	assert title == "Information: file21.nvda-addon"
	assert text.split("\n") == [
		"Repository: o/alpha", "Name: file21.nvda-addon", "Size: 1000 bytes", "Downloads: 8 (+3)", "Release: v2",
		"Published: 2026-01-01 00:00 UTC (10 d ago)", "Address: https://example.invalid/v2",
	]
	# A row whose data is gone gives nothing.
	gone = types.SimpleNamespace(repo="o/alpha", kind="release", releaseId=99, assetId=None)
	assert dialogs.infoText(view, gone, "repo", now) is None
	assert dialogs.infoText(view, types.SimpleNamespace(repo="x/y", kind="repo", releaseId=None), "repo", now) is None


def test_infoTextOfRepositoriesWithoutData():
	from githubStatMonitor.client import FetchResult
	store = Store(None)
	store.setRepos(["o/bad", "o/new", "o/empty"])
	failed = FetchResult("error")
	failed.errorKind, failed.detail = "notFound", "404"
	store.applyResult("o/bad", failed, 1)
	store.applyResult("o/empty", okResult([]), 5)
	view = store.buildView()
	rows = dialogs.buildRows(view, "latest", False, "repo")
	texts = [dialogs.infoText(view, row, "repo", 100)[1].split("\n") for row in rows]
	watching = "Watching: Download statistics and new releases"
	assert texts[0] == [
		"Repository: o/bad", "Address: https://github.com/o/bad", watching, "Last problem: Repository not found",
	]
	assert texts[1] == ["Repository: o/new", "Address: https://github.com/o/new", watching, "Not checked yet"]
	assert texts[2][:3] == ["Repository: o/empty", "Address: https://github.com/o/empty", watching]
	assert texts[2][3].startswith("Last fetched: ") and texts[2][4:] == ["No releases"]


def test_infoButtonAndMenuShowTheFocusedRow(monkeypatch):
	FakeInfoDialog.made = []
	FakeInfoDialog.destroyed = 0
	monkeypatch.setattr(dialogs, "InfoDialog", FakeInfoDialog)
	window = Window(FakeHost(threeRepos()))
	assert window.infoButton.enabled
	window.list.focused = 1
	window._afterButton(window._showInfo)
	assert [title for title, text in FakeInfoDialog.made] == ["Information: beta"]
	runContext(window, "&Info...")
	assert len(FakeInfoDialog.made) == 2 and FakeInfoDialog.destroyed == 2
	window.list.focused = -1
	window._showInfo()
	assert len(FakeInfoDialog.made) == 2  # no focused row, nothing to show
	assert not Window(FakeHost(makeStore())).infoButton.enabled


def test_infoLinksAreBuiltFromWhatIsStored():
	from githubStatMonitor.client import FetchResult
	store = Store(None)
	store.setRepos(["o/alpha", "o/bad"])
	store.applyResult("o/alpha", okResult([
		dict(release(2, "v2", [asset(21, 5, "my add-on.nvda-addon")]), url="https://github.com/o/alpha/releases/tag/v2"),
		release(1, "rel/1.0", [asset(11, 9, "a+b.nvda-addon")]),
	]), 1)
	failed = FetchResult("error")
	failed.errorKind = "network"
	store.applyResult("o/bad", failed, 1)
	view = store.buildView()
	key = repoKey("o/alpha")
	top = dialogs.buildRows(view, "latest", False, "repo")
	assert dialogs.infoLinks(view, top[0]) == ("https://github.com/o/alpha", None)
	assert dialogs.infoLinks(view, top[1]) == ("https://github.com/o/bad", None)  # an error row has a page too
	releases = dialogs.buildRows(view, "latest", False, "repo", (key,))
	assert dialogs.infoLinks(view, releases[0]) == ("https://github.com/o/alpha/releases/tag/v2", None)
	# The address stored for a release is used only when it is on GitHub; a slash of a tag stays.
	assert dialogs.infoLinks(view, releases[1]) == ("https://github.com/o/alpha/releases/tag/rel/1.0", None)
	first = dialogs.buildRows(view, "latest", False, "repo", (key, 2))
	assert dialogs.infoLinks(view, first[0]) == (
		"https://github.com/o/alpha/releases/tag/v2",
		"https://github.com/o/alpha/releases/download/v2/my%20add-on.nvda-addon",
	)
	second = dialogs.buildRows(view, "latest", False, "repo", (key, 1))
	assert dialogs.infoLinks(view, second[0])[1] == "https://github.com/o/alpha/releases/download/rel/1.0/a%2Bb.nvda-addon"
	gone = types.SimpleNamespace(repo="o/alpha", kind="asset", releaseId=2, assetId=999)
	assert dialogs.infoLinks(view, gone) == (None, None)
	assert dialogs.infoLinks(view, types.SimpleNamespace(repo="x/y", kind="repo", releaseId=None)) == (None, None)


def test_openAddressOnlyOpensGitHub(monkeypatch):
	opened = []
	monkeypatch.setattr(dialogs.os, "startfile", opened.append, raising=False)
	assert dialogs.openAddress("https://github.com/o/a") is True
	for refused in (
		None, "", "http://github.com/o/a", "file:///C:/x", "C:\\Windows\\notepad.exe",
		"https://github.com.evil.example/x", "https://example.com/",
	):
		assert dialogs.openAddress(refused) is False
	assert opened == ["https://github.com/o/a"]

	def fail(address):
		raise OSError("no browser")
	monkeypatch.setattr(dialogs.os, "startfile", fail, raising=False)
	assert dialogs.openAddress("https://github.com/o/a") is False and say()[-1] == "Could not open the address"


def test_contextMenuOpensGitHubAndStartsDownloadsInTheBrowser(monkeypatch):
	opened = []
	monkeypatch.setattr(dialogs.os, "startfile", opened.append, raising=False)
	window = Window(FakeHost(threeRepos()))
	window.list.focused = 0
	runContext(window, "Open on &GitHub\tCtrl+O")
	assert opened == ["https://github.com/o/alpha"]
	runContext(window, "&Open\tEnter")
	runContext(window, "Open on &GitHub\tCtrl+O")
	assert opened[-1] == "https://github.com/o/alpha/releases/tag/v2"
	runContext(window, "&Open\tEnter")
	runContext(window, "&Download file\tEnter")
	assert opened[-1] == "https://github.com/o/alpha/releases/download/v2/file21.nvda-addon"
	runContext(window, "Open on &GitHub\tCtrl+O")
	assert opened[-1] == "https://github.com/o/alpha/releases/tag/v2"


def test_infoWindowReceivesTheAddresses(monkeypatch):
	FakeInfoDialog.links = []
	monkeypatch.setattr(dialogs, "InfoDialog", FakeInfoDialog)
	window = Window(FakeHost(threeRepos()))
	window.list.focused = 0
	window._showInfo()
	runContext(window, "&Open\tEnter")
	runContext(window, "&Open\tEnter")
	window._showInfo()
	assert FakeInfoDialog.links == [
		("https://github.com/o/alpha", None),
		(
			"https://github.com/o/alpha/releases/tag/v2",
			"https://github.com/o/alpha/releases/download/v2/file21.nvda-addon",
		),
	]


def test_theInfoWindowOfAReleaseGetsItsFilesToDownload(monkeypatch):
	FakeInfoDialog.files = []
	monkeypatch.setattr(dialogs, "InfoDialog", FakeInfoDialog)
	window = Window(FakeHost(threeRepos()))
	window.list.focused = 0
	window._showInfo()  # a repository has no list of files
	window.onKeyDown(FakeKey(wx.WXK_RIGHT))
	window.list.focused = 0
	window._showInfo()  # a release has
	window.onKeyDown(FakeKey(wx.WXK_RIGHT))
	window.list.focused = 0
	window._showInfo()  # a file is downloaded with its own button
	base = "https://github.com/o/alpha/releases/download/v2/"
	assert FakeInfoDialog.files == [
		[], [("file21.nvda-addon", "5", "1000 bytes", base + "file21.nvda-addon"),
			 ("file22.nvda-addon", "1", "1000 bytes", base + "file22.nvda-addon")], [],
	]
	assert FakeInfoDialog.links[-1][1] == base + "file21.nvda-addon"


def test_infoWindowBuildsTheListOfFilesAndDownloadsTheSelectedOne(monkeypatch):
	from unittest import mock
	opened = []
	monkeypatch.setattr(dialogs, "openAddress", opened.append)
	monkeypatch.setattr(dialogs, "wx", mock.MagicMock())
	monkeypatch.setattr(dialogs, "_VirtualList", mock.MagicMock())

	class Probe(dialogs.InfoDialog):
		def __getattr__(self, name):  # the window calls many methods that the stand-in of wx does not have
			return mock.MagicMock()
	files = [("a.addon", "5", "1000 bytes", "https://github.com/o/a/releases/download/v1/a.addon"),
			 ("b.addon", "1", "2.0 KB", "https://github.com/o/a/releases/download/v1/b.addon")]
	probe = Probe(None, "title", "text", "https://github.com/o/a", None, files)
	probe.fileList.SetItemCount.assert_called_with(2)
	probe.fileList.Select.assert_called_with(0)
	assert probe.getCellText(1, 0) == "b.addon" and probe.getCellText(1, 2) == "2.0 KB"
	assert probe.getCellText(5, 0) == ""
	probe.fileList.GetFocusedItem.return_value = 1
	probe.onDownload(None)
	assert opened == [files[1][3]]
	probe.fileList.GetFocusedItem.return_value = -1
	probe.fileList.GetFirstSelected.return_value = 0
	probe.onDownload(None)
	probe._downloadFile(7)  # no such row: nothing happens
	assert opened == [files[1][3], files[0][3]]
	# A file row has no list: the button downloads the file the window is about.
	single = Probe(None, "title", "text", "https://github.com/o/a", "https://github.com/o/a/releases/download/v1/c")
	assert not hasattr(single, "fileList") or isinstance(single.fileList, mock.MagicMock)
	single.onDownload(None)
	assert opened[-1] == "https://github.com/o/a/releases/download/v1/c"


def test_infoFilesAreOnlyForReleases():
	store = threeRepos()
	view = store.buildView()
	key = repoKey("o/alpha")
	base = "https://github.com/o/alpha/releases/download/v2/"
	release = dialogs.buildRows(view, "latest", False, "repo", (key,))[0]
	assert dialogs.infoFiles(view, release) == [
		("file21.nvda-addon", "5", "1000 bytes", base + "file21.nvda-addon"),
		("file22.nvda-addon", "1", "1000 bytes", base + "file22.nvda-addon"),
	]
	assert dialogs.infoFiles(view, dialogs.buildRows(view, "latest", False, "repo")[0]) == []
	assert dialogs.infoFiles(view, dialogs.buildRows(view, "latest", False, "repo", (key, 2))[0]) == []
	gone = types.SimpleNamespace(repo="o/alpha", kind="release", releaseId=99, assetId=None)
	assert dialogs.infoFiles(view, gone) == []


def test_watchItemsInTheContextMenuTurnWhatIsFollowedOnAndOff(monkeypatch):
	host = FakeHost(threeRepos())
	window = Window(host)
	window.list.focused = 1
	statistics, releases = "Watch download &statistics", "Watch new r&eleases"

	def choose(label):
		attachMenuFakes(window, monkeypatch, label)
		window._popupMenu(window._contextEntries(window._focusedRow()), "here")
		return {item.label: item for item in FakeMenu.made[0].items if item is not None}
	items = choose(statistics)
	assert items[statistics].check and items[statistics].checked is True and items[releases].checked is True
	assert host.store.trackOf("o/beta") == (False, True) and host.changes == 1 and say()[-1] == "Not watching download statistics"
	assert window.list.focused == 1
	items = choose(releases)
	assert items[statistics].checked is False and items[releases].checked is True  # the state the menu showed
	assert host.store.trackOf("o/beta") == (False, False) and say()[-1] == "Not watching new releases"
	choose(statistics)
	assert host.store.trackOf("o/beta") == (True, False) and say()[-1] == "Watching download statistics"
	assert host.changes == 3
	# Only for a repository of the top level.
	window.list.focused = 0
	window.onKeyDown(FakeKey(wx.WXK_RIGHT))
	window._toggleWatch("stats")
	assert host.changes == 3


def test_infoShowsWhatIsFollowed():
	store = threeRepos()
	store.setTrack("o/alpha", False, True)
	store.setTrack("o/beta", True, False)
	store.setTrack("o/gamma", False, False)
	view = store.buildView()
	rows = dialogs.buildRows(view, "latest", False, "repo")
	watching = [dialogs.infoText(view, row, "repo", 100)[1].split("\n")[2] for row in rows]
	assert watching == ["Watching: New releases only", "Watching: Download statistics only", "Watching: Nothing"]


def openFiles(window):
	window.list.focused = 0
	window.onKeyDown(FakeKey(wx.WXK_RIGHT))
	window.onKeyDown(FakeKey(wx.WXK_RIGHT))


def test_controlOControlDAndEnterOpenThePageAndDownload(monkeypatch):
	opened = []
	monkeypatch.setattr(dialogs.os, "startfile", opened.append, raising=False)
	window = Window(FakeHost(threeRepos()))
	window.list.focused = 0
	key = FakeKey(ord("O"), ctrl=True)
	window.onKeyDown(key)
	assert opened == ["https://github.com/o/alpha"] and not key.skipped
	window.onKeyDown(FakeKey(ord("D"), ctrl=True))
	assert opened == ["https://github.com/o/alpha"]  # nothing to download on a repository
	window.onActivated(types.SimpleNamespace(GetIndex=lambda: 0))  # Enter opens a repository
	assert window._path and opened == ["https://github.com/o/alpha"]
	window.list.focused = 0
	window.onActivated(types.SimpleNamespace(GetIndex=lambda: 0))  # and a release
	assert len(window._path) == 2 and len(opened) == 1
	window.list.focused = 0
	window.onKeyDown(FakeKey(ord("D"), ctrl=True))
	assert opened[-1] == "https://github.com/o/alpha/releases/download/v2/file21.nvda-addon"
	window.onActivated(types.SimpleNamespace(GetIndex=lambda: 1))  # Enter on a file downloads it
	assert opened[-1] == "https://github.com/o/alpha/releases/download/v2/file22.nvda-addon"
	window.onKeyDown(FakeKey(ord("O"), ctrl=True))
	assert opened[-1] == "https://github.com/o/alpha/releases/tag/v2"
	other = FakeKey(ord("P"), ctrl=True)
	window.onKeyDown(other)
	assert other.skipped and len(opened) == 4


def test_sizeColumnAndButtonsFollowTheLevel(monkeypatch):
	window = Window(FakeHost(threeRepos()))
	assert window.list.columns == ["Name", "Downloads"] and window.getCellText(0, 2) == ""
	assert window.openButton.enabled and not window.downloadButton.visible and not window.downloadButton.enabled
	window.list.focused = 0
	window.onKeyDown(FakeKey(wx.WXK_RIGHT))
	assert window.list.columns == ["Name", "Downloads"] and not window.downloadButton.visible
	window.onKeyDown(FakeKey(wx.WXK_RIGHT))
	assert window.list.columns == ["Name", "Downloads", "Size"]
	assert [window.getCellText(0, column) for column in range(3)] == ["file21.nvda-addon", "5", "1000 bytes"]
	assert window.downloadButton.visible and window.downloadButton.enabled and window.openButton.enabled
	copied = []
	monkeypatch.setattr(dialogs.api, "copyToClip", lambda text, notify=False: copied.append(text) or True)
	window.onCopy(None)
	assert copied[0].split("\n")[1:] == ["file21.nvda-addon\t5\t1000 bytes", "file22.nvda-addon\t1\t1000 bytes"]
	window.onKeyDown(FakeKey(wx.WXK_LEFT))
	assert window.list.columns == ["Name", "Downloads"] and not window.downloadButton.enabled
	window.onKeyDown(FakeKey(wx.WXK_LEFT))
	assert window.list.columns == ["Name", "Downloads"] and window._path == ()


def test_addOffersTheRepositoryFoundOnTheClipboard(monkeypatch):
	window = Window(FakeHost(threeRepos()))
	asked = []

	def ask(title, prompt, value=""):
		asked.append(value)
		return None
	window._ask = ask
	for clip in ("https://github.com/New/Thing/releases", "not a repository", "O/ALPHA", "  x/y\n", None):
		monkeypatch.setattr(dialogs.api, "getClipData", lambda clip=clip: clip, raising=False)
		window._add()

	def failing():
		raise OSError("no text on the clipboard")
	monkeypatch.setattr(dialogs.api, "getClipData", failing, raising=False)
	window._add()
	assert asked == ["New/Thing", "", "", "x/y", "", ""]  # a repository already listed is not offered again
	# After a wrong answer the box comes back empty.
	answers = iter(["nonsense", None])
	monkeypatch.setattr(dialogs.api, "getClipData", lambda: "a/b", raising=False)
	asked.clear()
	window._ask = lambda title, prompt, value="": asked.append(value) or next(answers)
	monkeypatch.setattr(wx, "MessageBox", lambda *args: None, raising=False)
	window._add()
	assert asked == ["a/b", ""]


class FakeQuestion:
	answer = None
	made = []
	labels = None

	def __init__(self, parent, message, title, style):
		FakeQuestion.made.append(message)

	def SetYesNoLabels(self, yes, no):
		FakeQuestion.labels = (yes, no)

	def ShowModal(self):
		return FakeQuestion.answer

	def Destroy(self):
		pass


def test_theSettingsOfferAnIntervalThatFitsTheNumberOfRepositories(monkeypatch):
	chosen = []
	panel = types.SimpleNamespace(intervalChoice=types.SimpleNamespace(SetSelection=chosen.append))
	check = dialogs.GithubStatMonitorSettingsPanel._checkRequestRate
	monkeypatch.setattr(wx, "MessageDialog", FakeQuestion, raising=False)
	boxes = []
	monkeypatch.setattr(wx, "MessageBox", lambda *args: boxes.append(args[0]), raising=False)
	FakeQuestion.made = []
	# Nothing to say when the checks stay within what is allowed, or are off.
	conf = {"interval": 15}
	for repos, interval in ((12, 15), (3, 10), (12, 0)):
		check(panel, conf, repos, interval)
	assert FakeQuestion.made == [] and boxes == [] and chosen == [] and conf == {"interval": 15}
	# 12 repositories every 10 minutes: 72 requests per hour. Refusing the offer changes nothing.
	conf = {"interval": 10}
	FakeQuestion.answer = wx.ID_NO
	check(panel, conf, 12, 10)
	assert conf == {"interval": 10} and chosen == []
	assert FakeQuestion.labels == ("&Use 15 minutes", "&Keep 10 minutes")
	assert "12 repositories checked every 10 minutes, about 72 requests per hour" in FakeQuestion.made[0]
	assert "Checking every 15 minutes sends about 48 requests per hour" in FakeQuestion.made[0]
	# Accepting it changes the setting and the control.
	FakeQuestion.answer = wx.ID_YES
	check(panel, conf, 12, 10)
	from githubStatMonitor import settings
	assert conf["interval"] == 15 and chosen == [settings.nearestInterval(15)]
	# When no interval fits there is nothing to offer, only the warning.
	FakeQuestion.made = []
	check(panel, conf, 4000, 1440)
	assert FakeQuestion.made == [] and len(boxes) == 1 and "4000 repositories" in boxes[0]
	assert conf["interval"] == 15


def test_settingsButtonOpensTheSettingsOfTheAddon():
	window = Window(FakeHost(threeRepos()))
	assert window.settingsButton.visible and window.settingsButton.enabled
	window._openSettings()
	kind, dialog, args = FAKE.mainFrame.calls[-1]
	assert kind == "settings" and args == (dialogs.GithubStatMonitorSettingsPanel,)
	# A window opened from the settings has them right behind it.
	modal = Window(FakeHost(threeRepos()), modal=True)
	assert not modal.settingsButton.visible and not modal.settingsButton.enabled
