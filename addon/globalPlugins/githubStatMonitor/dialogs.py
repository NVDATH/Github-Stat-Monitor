# -*- coding: UTF-8 -*-
# GitHub Stat Monitor: the statistics window (results and repository management) and the settings panel.

import functools
import time

import addonHandler
import api
import config
import gui
import gui.settingsDialogs
import ui
import wx
from gui import guiHelper
from logHandler import log

from . import settings
from .client import parseRepo
from .rows import buildRows, keyOfPath, levelInfo
from .store import repoKey

addonHandler.initTranslation()

# A list cell holds about 511 UTF-16 units; stay below it.
_CELL_LIMIT = 500
# GitHub's limit for requests that are not signed in, used when a response did not say.
DEFAULT_RATE_LIMIT = 60


def _clip(text):
	if len(text.encode("utf-16-le")) // 2 <= _CELL_LIMIT:
		return text
	while len(text.encode("utf-16-le")) // 2 > _CELL_LIMIT - 3:
		text = text[:-1]
	return text + "..."


def _ignoreDeleted(function):
	"""Make a deferred handler harmless when its window was destroyed in the meantime."""
	@functools.wraps(function)
	def wrapper(self, *args, **kwargs):
		if getattr(self, "_closing", False):
			return None
		try:
			return function(self, *args, **kwargs)
		except RuntimeError as error:
			if "has been deleted" in str(error):
				return None
			raise
	return wrapper


def errorText(kind, detail=""):
	if kind == "notFound":
		# Translators: Shown in the results list when GitHub says the repository does not exist.
		return _("Repository not found")
	if kind == "network":
		# Translators: Shown in the results list when GitHub could not be reached.
		return _("Network error")
	if kind == "rateLimited":
		# Translators: Shown in the results list when GitHub refused the request because of its rate limit.
		return _("Rate limit reached")
	if kind == "badData":
		# Translators: Shown in the results list when GitHub's answer could not be understood.
		return _("Unexpected response")
	# Translators: Shown in the results list when GitHub answered with an error. {code} is an HTTP status.
	return _("Error {code}").format(code=detail or "?")


def deltaText(delta, isNew):
	"""The change since last viewed, to put after the downloads: "(+3)", "(New)" or "" when there is none."""
	if isNew:
		# Translators: Added after the downloads of a release that appeared since the results were last viewed.
		return _("(New)")
	if delta > 0:
		return "(+%d)" % delta
	return ""


def formatAge(seconds):
	if seconds < 60:
		# Translators: How long ago the last check was, when it was less than a minute ago.
		return _("just now")
	if seconds < 3600:
		# Translators: How long ago the last check was. {count} is a number of minutes.
		return _("{count} min ago").format(count=int(seconds // 60))
	if seconds < 86400:
		# Translators: How long ago the last check was. {count} is a number of hours.
		return _("{count} h ago").format(count=int(seconds // 3600))
	# Translators: How long ago the last check was. {count} is a number of days.
	return _("{count} d ago").format(count=int(seconds // 86400))


def formatWait(seconds):
	"""How long until the rate limit resets."""
	if seconds < 60:
		# Translators: A short time left until GitHub's request counter resets. {count} is a number of seconds.
		return _("{count} s").format(count=max(1, int(seconds)))
	# Translators: A time left until GitHub's request counter resets. {count} is a number of minutes.
	return _("{count} min").format(count=int((seconds + 59) // 60))


def rateText(rate, now):
	"""Status bar text about the GitHub requests, from the state seen in the last response."""
	if not rate:
		# Translators: Status bar of the results window, before any request to GitHub was made.
		return _("GitHub requests: not known yet")
	limit = rate.get("limit") or DEFAULT_RATE_LIMIT
	if now >= rate["reset"]:
		# Translators: Status bar of the results window when GitHub's request counter has been reset since
		# the last request. {limit} is the number of requests allowed per hour.
		return _("GitHub requests: 0 of {limit} used").format(limit=limit)
	# Translators: Status bar of the results window. {used} requests of the {limit} allowed per hour were
	# used, and the count resets in {wait}, such as "12 min".
	return _("GitHub requests: {used} of {limit} used, resets in {wait}").format(
		used=max(0, limit - max(0, rate["remaining"])), limit=limit, wait=formatWait(rate["reset"] - now),
	)


def formatRow(row, showChange=False):
	"""The two cells (name, downloads) of a row."""
	name = row.name
	if row.kind == "release" and row.prerelease:
		# Translators: Added after the name of a release that is marked as a pre-release.
		name += " " + _("(pre-release)")
	if row.kind == "error":
		downloads = errorText(row.errorKind, row.errorDetail)
	elif row.kind == "pending":
		# Translators: Shown in the results list for a repository that has not been checked yet.
		downloads = _("Not checked yet")
	elif row.count is None:
		# Translators: Shown in the results list for a repository that has no releases.
		downloads = _("No releases")
	else:
		downloads = str(row.count)
		change = deltaText(row.delta, row.isNew) if showChange else ""
		if change:
			downloads += " " + change
	return (_clip(name), _clip(downloads))


def levelTitle(view, path, nameStyle, onlyChanged=False, hasRows=True):
	"""Title of the results window for the level that path leads to."""
	info = levelInfo(view, path, nameStyle)
	if info is None:
		if not view.views:
			# Translators: Title of the results window when no repository was added.
			return _("GitHub Stat Monitor, no repositories")
		if not onlyChanged:
			# Translators: Part of the title of the results window: every repository is listed.
			listed = _("all repositories")
		elif hasRows:
			# Translators: Part of the title of the results window: only the repositories that changed since
			# they were last viewed are listed.
			listed = _("changed only")
		else:
			# Translators: Part of the title of the results window: nothing changed since last viewed, so
			# nothing is listed.
			listed = _("no changes")
		if view.lastCheck:
			# Translators: Part of the title of the results window. {age} says how long ago the data was
			# fetched, such as "5 min ago".
			checked = _("checked {age}").format(age=formatAge(max(0, time.time() - view.lastCheck)))
		else:
			# Translators: Part of the title of the results window when nothing was fetched yet.
			checked = _("not checked yet")
		# Translators: Title of the results window. {listed} says which repositories are listed and
		# {checked} says when the data was fetched.
		return _("GitHub Stat Monitor, {listed}, {checked}").format(listed=listed, checked=checked)
	if info["tag"] is None:
		# Translators: Title of the results window inside a repository. {name} is the repository,
		# {total} is the number of downloads of all its releases.
		return _("{name}, total {total}").format(name=info["name"], total=info["total"])
	# Translators: Title of the results window inside a release. {name} is the repository, {tag} is the
	# release such as v1.2, {total} is the number of downloads of all its files.
	return _("{name}, {tag}, total {total}").format(name=info["name"], tag=info["tag"], total=info["total"])


def levelLabel(path):
	"""Label of the list for the level that path leads to."""
	if not path:
		# Translators: Label of the list in the results window, at the top level.
		return _("Repositories:")
	if len(path) == 1:
		# Translators: Label of the list in the results window, inside a repository.
		return _("Releases:")
	# Translators: Label of the list in the results window, inside a release.
	return _("Files:")


class _VirtualList(wx.ListCtrl):
	"""A virtual list whose cells come from its owner (OnGetItemText must be on a ListCtrl subclass)."""

	def __init__(self, parent, owner, **kwargs):
		super().__init__(parent, **kwargs)
		self._owner = owner

	def OnGetItemText(self, item, column):
		return self._owner.getCellText(item, column)


class ResultsDialog(wx.Dialog):
	"""The statistics window.

	One list that works like folders: repositories, then the releases of one, then its files. At the top
	level the repositories can also be added, renamed, removed and reordered.
	"""

	instance = None

	def __init__(self, parent, host, view, mode, onlyChanged, nameStyle, showChange, sort, markSeen,
			modal=False):
		super().__init__(parent, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
		self._closing = False
		self._modal = modal
		self._host = host
		self._view = view
		self._mode = mode
		self._onlyChanged = onlyChanged
		self._nameStyle = nameStyle
		self._showChange = showChange
		self._sort = sort
		self._markSeen = markSeen
		self._path = ()
		self._cache = {}
		self.rows = self._buildRows()
		self.SetTitle(self._title())

		mainSizer = wx.BoxSizer(wx.VERTICAL)
		self.label = wx.StaticText(self, label=levelLabel(self._path))
		mainSizer.Add(self.label, flag=wx.LEFT | wx.RIGHT | wx.TOP, border=8)
		self.list = _VirtualList(
			self, self,
			style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL,
			size=self.FromDIP(wx.Size(620, 360)),
		)
		# Translators: Column header in the results list.
		self.list.InsertColumn(0, _("Name"), width=self.FromDIP(380))
		# Translators: Column header in the results list.
		self.list.InsertColumn(1, _("Downloads"), width=self.FromDIP(200))
		mainSizer.Add(self.list, proportion=1, flag=wx.EXPAND | wx.ALL, border=8)

		buttons = wx.BoxSizer(wx.HORIZONTAL)
		# Translators: Button in the results window that adds a repository.
		self.addButton = wx.Button(self, label=_("A&dd..."))
		# Translators: Button in the results window that fetches again the repository of the focused row.
		self.refreshButton = wx.Button(self, label=_("&Refresh repository"))
		# Translators: Button in the results window that fetches again every repository.
		self.refreshAllButton = wx.Button(self, label=_("Refresh &all"))
		# The label of this button says what it does now; see _updateControls.
		self.toggleButton = wx.Button(self)
		# Translators: Button in the results window that opens a menu to choose the order of the repositories.
		self.sortButton = wx.Button(self, label=_("Sor&t..."))
		# Translators: Button in the results window that copies the visible rows as text.
		self.copyButton = wx.Button(self, label=_("&Copy"))
		# Translators: Button in the results window that closes it.
		self.closeButton = wx.Button(self, id=wx.ID_CLOSE, label=_("C&lose"))
		for button in (
			self.addButton, self.refreshButton, self.refreshAllButton, self.toggleButton, self.sortButton,
			self.copyButton,
		):
			buttons.Add(button, flag=wx.RIGHT, border=8)
		buttons.Add(self.closeButton)
		mainSizer.Add(buttons, flag=wx.ALIGN_RIGHT | wx.ALL, border=8)
		self.statusBar = wx.StatusBar(self)
		self.statusBar.SetFieldsCount(1)
		mainSizer.Add(self.statusBar, flag=wx.EXPAND)
		self._updateControls()
		self.SetSizerAndFit(mainSizer)
		self.SetEscapeId(wx.ID_CLOSE)
		self._updateStatus()

		self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.onActivated)
		self.list.Bind(wx.EVT_KEY_DOWN, self.onKeyDown)
		self.Bind(wx.EVT_CHAR_HOOK, self.onCharHook)
		self.addButton.Bind(wx.EVT_BUTTON, lambda evt: self._afterButton(self._add))
		self.refreshButton.Bind(wx.EVT_BUTTON, lambda evt: self._afterButton(self._refreshFocused))
		self.refreshAllButton.Bind(wx.EVT_BUTTON, lambda evt: self._afterButton(self._refreshAll))
		self.toggleButton.Bind(wx.EVT_BUTTON, lambda evt: self._afterButton(self._toggleListed))
		self.sortButton.Bind(wx.EVT_BUTTON, self.onSort)
		self.copyButton.Bind(wx.EVT_BUTTON, self.onCopy)
		self.closeButton.Bind(wx.EVT_BUTTON, lambda evt: self.Close())
		self.Bind(wx.EVT_CLOSE, self.onClose)

		# Focus is given once, before the window is shown, in the same order as the repository dialogs of
		# NVDA do it. Giving it again after the window is shown makes NVDA read the first row twice.
		self.list.SetItemCount(len(self.rows))
		if self.rows:
			self._focusRow(0, clear=True)
			self.list.SetFocus()
		else:
			self._focusEmpty()

	# Data for the list

	def _buildRows(self):
		return buildRows(
			self._view, self._mode, self._onlyChanged, self._nameStyle, self._path, self._sort,
		)

	def _title(self):
		return levelTitle(
			self._view, self._path, self._nameStyle, self._onlyChanged, bool(getattr(self, "rows", True)),
		)

	def getCellText(self, item, column):
		try:
			cells = self._cache.get(item)
			if cells is None:
				cells = self._cache[item] = formatRow(self.rows[item], self._showChange)
			return cells[column]
		except (IndexError, KeyError):
			return ""

	def _focusedRow(self):
		index = self.list.GetFocusedItem()
		return self.rows[index] if 0 <= index < len(self.rows) else None

	def _render(self, focusKey=None):
		"""Show the rows of the current level again, focusing the row with focusKey, else the first."""
		if self.list.HasFocus():
			# NVDA reads the focused row a second time after the list changed under it.
			self._host.armFocusGuard(self.list.GetHandle())
		self.rows = self._buildRows()
		if self._path and levelInfo(self._view, self._path, self._nameStyle) is None:
			# What this level showed does not exist any more.
			self._path = ()
			self.rows = self._buildRows()
		self._cache.clear()
		self.SetTitle(self._title())
		self.label.SetLabel(levelLabel(self._path))
		self._updateControls()
		self.list.SetItemCount(len(self.rows))
		if not self.rows:
			self._focusEmpty()
			ui.message(self.GetTitle())
			return
		self.list.RefreshItems(0, len(self.rows) - 1)
		index = 0
		for position, row in enumerate(self.rows):
			if row.key == focusKey:
				index = position
				break
		self._focusRow(index)

	def _focusRow(self, index, clear=False):
		if clear:
			# Before the window is shown, in the same steps as the repository dialogs of NVDA.
			self.list.SetItemState(-1, 0, wx.LIST_STATE_SELECTED | wx.LIST_STATE_FOCUSED)
			self.list.Select(index)
			self.list.Focus(index)
		else:
			# One change of state, so NVDA gets one notification. The list has a single selection, so
			# the row that was selected is deselected by the control.
			state = wx.LIST_STATE_SELECTED | wx.LIST_STATE_FOCUSED
			self.list.SetItemState(index, state, state)
		self.list.EnsureVisible(index)

	def _focusEmpty(self):
		"""An emptied list cannot hold focus for NVDA, so move it to a button that can be used."""
		if self._path:
			self.closeButton.SetFocus()
		elif self._onlyChanged and self._view.views:
			self.toggleButton.SetFocus()
		else:
			self.addButton.SetFocus()

	def _afterButton(self, action):
		"""Run what a button does, then give the keyboard back to the list."""
		action()
		self._returnFocus()

	def _returnFocus(self):
		if self._closing:
			return
		if not self.rows:
			self._focusEmpty()
		elif not self.list.HasFocus():
			self.list.SetFocus()

	def _setUsable(self, button, usable):
		"""Show and enable together, or hide and disable together."""
		button.Enable(usable)
		button.Show(usable)

	def _updateControls(self):
		atTop = not self._path
		for button in (self.addButton, self.refreshAllButton, self.toggleButton, self.sortButton):
			self._setUsable(button, atTop)
		self.refreshButton.Enable(bool(self.rows))
		if self._onlyChanged:
			# Translators: Button in the results window that lists every repository, not only the changed ones.
			self.toggleButton.SetLabel(_("&Show all repositories"))
		else:
			# Translators: Button in the results window that lists only the repositories that changed.
			self.toggleButton.SetLabel(_("&Show only changed"))
		self.Layout()

	def _updateStatus(self):
		self.statusBar.SetStatusText(rateText(self._view.rate, time.time()), 0)

	# Going into a repository or a release and back

	def _go(self, path, focusKey=None):
		self._path = path
		self._render(focusKey)
		# The title is the new place. NVDA does not say a changed title by itself.
		if self._path:
			ui.message(self.GetTitle())
		else:
			ui.message(levelLabel(self._path).rstrip(":"))

	def _open(self, row):
		if row is not None and row.path is not None:
			self._go(row.path)

	def _up(self):
		if self._path:
			self._go(self._path[:-1], keyOfPath(self._path))

	def onActivated(self, evt):
		index = evt.GetIndex()
		if 0 <= index < len(self.rows):
			self._open(self.rows[index])

	def onKeyDown(self, evt):
		key = evt.GetKeyCode()
		if evt.ControlDown() and not evt.AltDown() and not evt.ShiftDown() and key in (wx.WXK_UP, wx.WXK_DOWN):
			if not self._path:
				self._move(-1 if key == wx.WXK_UP else 1)
				return
			evt.Skip()
			return
		if evt.HasModifiers():
			evt.Skip()
			return
		if key == wx.WXK_F2 and not self._path:
			self._rename()
			return
		if key == wx.WXK_DELETE and not self._path:
			self._remove()
			return
		if key == wx.WXK_RIGHT:
			row = self._focusedRow()
			if row is not None and row.path is not None:
				self._open(row)
				return
		elif key in (wx.WXK_LEFT, wx.WXK_BACK):
			if self._path:
				self._up()
				return
		evt.Skip()

	def onCharHook(self, evt):
		if evt.GetKeyCode() == wx.WXK_F5 and not evt.AltDown() and not evt.ShiftDown():
			if not evt.ControlDown():
				self._refreshFocused()
			elif not self._path:
				self._refreshAll()
			return
		evt.Skip()

	# Refreshing

	def _refreshFocused(self):
		row = self._focusedRow()
		if row is not None:
			self._refresh([row.repo])

	def _refreshAll(self):
		if not self._path:
			self._refresh(None)

	def _refresh(self, names):
		"""Fetch names again (every repository when None). The answer arrives in _onRefreshed."""
		self._host.startRefresh(names, self._onRefreshed)

	@_ignoreDeleted
	def _onRefreshed(self, result):
		self._view = self._host.store.buildView()
		row = self._focusedRow()
		self._render(row.key if row is not None else None)
		self._updateStatus()
		# Translators: Spoken after the results window fetched its data again.
		ui.message(self._host.problemText(result) or _("Refreshed"))
		return True

	# Which repositories are listed, and in which order

	def _toggleListed(self):
		if self._path:
			return
		focused = self._focusedRow()
		self._onlyChanged = not self._onlyChanged
		self._render(focused.key if focused is not None else None)
		ui.message(self.GetTitle())

	def onSort(self, evt):
		if self._path:
			return
		menu = wx.Menu()
		choices = {}
		for key, label in settings.SORT_CHOICES:
			item = menu.AppendRadioItem(wx.ID_ANY, label)
			item.Check(key == self._sort)
			choices[item.GetId()] = (key, label)
			self.Bind(wx.EVT_MENU, self._onSortChosen(choices), id=item.GetId())
		position = self.sortButton.GetPosition()
		self.PopupMenu(menu, wx.Point(position.x, position.y + self.sortButton.GetSize().height))
		menu.Destroy()
		self._returnFocus()

	def _onSortChosen(self, choices):
		def handler(evt):
			key, label = choices[evt.GetId()]
			self.setSort(key, label)
		return handler

	def setSort(self, key, label):
		focused = self._focusedRow()
		self._sort = key
		# Kept like a choice made in the settings.
		settings.setValue("sort", key)
		self._render(focused.key if focused is not None else None)
		ui.message(label)

	# Managing the repositories (top level only)

	def _changeEntries(self, entries, focusKey):
		store = self._host.store
		store.setEntries(entries)
		self._host.repositoriesChanged()
		self._view = store.buildView()
		self._render(focusKey)
		self._updateStatus()

	def _entryIndex(self, entries, repo):
		for index, (name, alias) in enumerate(entries):
			if name.lower() == repo.lower():
				return index
		return -1

	def _ask(self, title, prompt, value=""):
		dialog = wx.TextEntryDialog(self, prompt, title, value)
		try:
			if dialog.ShowModal() != wx.ID_OK:
				return None
			return dialog.GetValue()
		finally:
			dialog.Destroy()

	def _add(self):
		if self._path:
			return
		while True:
			text = self._ask(
				# Translators: Title of the dialog that asks for a repository.
				_("Add repository"),
				# Translators: Prompt in the dialog that asks for a repository.
				_("Enter the repository as owner/name, or paste its GitHub address:"),
			)
			if text is None:
				return
			repo = parseRepo(text)
			if repo is None:
				wx.MessageBox(
					# Translators: Error shown when the entered repository is not in a valid form.
					_("This is not a valid repository. Use the form owner/name."),
					# Translators: Title of an error message.
					_("Error"), wx.OK | wx.ICON_ERROR, self,
				)
				continue
			entries = list(self._host.store.entries)
			if self._entryIndex(entries, repo) >= 0:
				# Translators: Error shown when the repository is already in the list.
				wx.MessageBox(_("This repository is already in the list."), _("Error"), wx.OK | wx.ICON_ERROR, self)
				continue
			entries.append((repo, ""))
			self._changeEntries(entries, repoKey(repo))
			return

	def _rename(self):
		row = self._focusedRow()
		if row is None or self._path:
			return
		store = self._host.store
		# Translators: Prompt in the dialog that asks for the name shown for a repository. {repo} is the
		# repository, such as owner/name.
		prompt = _("Name to show for {repo}. Leave it empty to use the repository name format:").format(repo=row.repo)
		# Translators: Title of the dialog that asks for the name shown for a repository.
		text = self._ask(_("Rename"), prompt, store.aliasOf(row.repo))
		if text is None:
			return
		entries = [
			(name, text.strip() if name.lower() == row.repo.lower() else alias)
			for name, alias in store.entries
		]
		self._changeEntries(entries, row.key)

	def _remove(self):
		row = self._focusedRow()
		if row is None or self._path:
			return
		answer = wx.MessageBox(
			# Translators: Question asked before a repository is removed from the list. {repo} is the repository.
			_("Remove {repo} from the list?").format(repo=row.repo),
			# Translators: Title of the question asked before a repository is removed from the list.
			_("Remove repository"), wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION, self,
		)
		if answer != wx.YES:
			return
		index = self.rows.index(row)
		neighbour = self.rows[index + 1] if index + 1 < len(self.rows) else (self.rows[index - 1] if index else None)
		entries = [(name, alias) for name, alias in self._host.store.entries if name.lower() != row.repo.lower()]
		self._changeEntries(entries, neighbour.key if neighbour is not None else None)

	def _move(self, step):
		row = self._focusedRow()
		if row is None:
			return
		if self._onlyChanged:
			# Translators: Spoken when the user tries to move a repository while only changed ones are listed.
			ui.message(_("Show all repositories to change the order"))
			return
		if self._sort != "manual":
			# Translators: Spoken when the user tries to move a repository while the list is sorted by downloads.
			ui.message(_("Choose the order as arranged in the list to move repositories"))
			return
		entries = list(self._host.store.entries)
		index = self._entryIndex(entries, row.repo)
		target = index + step
		if index < 0 or not 0 <= target < len(entries):
			return
		entries[index], entries[target] = entries[target], entries[index]
		self._changeEntries(entries, row.key)

	# Buttons and closing

	def onCopy(self, evt):
		lines = [self.GetTitle()]
		for row in self.rows:
			lines.append("\t".join(formatRow(row, self._showChange)).rstrip())
		if api.copyToClip("\n".join(lines)):
			# Translators: Spoken after the rows of the results list were copied to the clipboard.
			ui.message(_("Copied"))
		self._returnFocus()

	def onClose(self, evt):
		if self._closing:
			return
		self._closing = True
		try:
			if self._markSeen:
				self._markSeen(self._view.snapshots)
		except Exception:
			log.error("GithubStatMonitor: could not mark results as seen", exc_info=True)
		ResultsDialog.instance = None
		if self._modal:
			self.EndModal(wx.ID_CLOSE)
			return
		gui.mainFrame.postPopup()
		self.Destroy()


class GithubStatMonitorSettingsPanel(gui.settingsDialogs.SettingsPanel):
	# Translators: Name of the settings category of the add-on.
	title = _("GitHub Stat Monitor")

	def makeSettings(self, settingsSizer):
		helper = guiHelper.BoxSizerHelper(self, sizer=settingsSizer)

		# Translators: Label of a choice in the settings panel.
		self.intervalChoice = helper.addLabeledControl(
			_("&Background check interval:"), wx.Choice,
			choices=[settings.intervalLabel(minutes) for minutes in settings.INTERVAL_MINUTES],
		)
		self.intervalChoice.SetSelection(settings.nearestInterval(settings.get("interval")))

		# Translators: Label of a choice in the settings panel.
		self.modeChoice = helper.addLabeledControl(
			_("&Downloads shown:"), wx.Choice, choices=[label for value, label in settings.MODE_CHOICES],
		)
		self.modeChoice.SetSelection(self._indexOf(settings.MODE_CHOICES, settings.get("mode")))

		# Translators: Label of a choice in the settings panel.
		self.listedChoice = helper.addLabeledControl(
			_("&Repositories listed:"), wx.Choice, choices=[label for value, label in settings.LISTED_CHOICES],
		)
		self.listedChoice.SetSelection(self._indexOf(settings.LISTED_CHOICES, settings.get("listed")))

		# Translators: Label of a choice in the settings panel.
		self.sortChoice = helper.addLabeledControl(
			_("Sor&t repositories:"), wx.Choice, choices=[label for value, label in settings.SORT_CHOICES],
		)
		self.sortChoice.SetSelection(self._indexOf(settings.SORT_CHOICES, settings.get("sort")))

		# Translators: Label of a choice in the settings panel.
		self.nameChoice = helper.addLabeledControl(
			_("Repository &name format:"), wx.Choice,
			choices=[label for value, label in settings.NAME_FORMAT_CHOICES],
		)
		self.nameChoice.SetSelection(self._indexOf(settings.NAME_FORMAT_CHOICES, settings.get("nameFormat")))

		# Translators: Label of a choice in the settings panel.
		self.announceChoice = helper.addLabeledControl(
			_("&Announce changes found by background checks:"), wx.Choice,
			choices=[label for value, label in settings.ANNOUNCE_CHOICES],
		)
		self.announceChoice.SetSelection(self._indexOf(settings.ANNOUNCE_CHOICES, settings.get("announce")))

		# Translators: Label of a check box in the settings panel. The change is shown after the downloads,
		# like 12 (+3).
		self.changeCheck = helper.addItem(wx.CheckBox(self, label=_("Show the &change since last viewed, like 12 (+3)")))
		self.changeCheck.SetValue(settings.get("showChange"))

		# Translators: Label of a check box in the settings panel.
		self.seenCheck = helper.addItem(wx.CheckBox(self, label=_("Mark as &seen when the results window closes")))
		self.seenCheck.SetValue(settings.get("markSeenOnClose"))

		# Translators: Button in the settings panel that opens the window where repositories are managed.
		self.manageButton = helper.addItem(wx.Button(self, label=_("&Manage repositories...")))
		self.manageButton.Bind(wx.EVT_BUTTON, self.onManage)

	@staticmethod
	def _indexOf(choices, value):
		for index, (key, label) in enumerate(choices):
			if key == value:
				return index
		return 0

	def onManage(self, evt):
		if settings.runtime.openWindow:
			settings.runtime.openWindow(self)

	def onSave(self):
		conf = config.conf[settings.SECTION]
		interval = settings.INTERVAL_MINUTES[max(0, self.intervalChoice.GetSelection())]
		conf["interval"] = interval
		conf["mode"] = settings.MODE_CHOICES[max(0, self.modeChoice.GetSelection())][0]
		conf["listed"] = settings.LISTED_CHOICES[max(0, self.listedChoice.GetSelection())][0]
		conf["sort"] = settings.SORT_CHOICES[max(0, self.sortChoice.GetSelection())][0]
		conf["nameFormat"] = settings.NAME_FORMAT_CHOICES[max(0, self.nameChoice.GetSelection())][0]
		conf["announce"] = settings.ANNOUNCE_CHOICES[max(0, self.announceChoice.GetSelection())][0]
		conf["showChange"] = self.changeCheck.GetValue()
		conf["markSeenOnClose"] = self.seenCheck.GetValue()
		if settings.runtime.onChanged:
			settings.runtime.onChanged()
		store = settings.runtime.store
		repos = len(store.repos) if store is not None else 0
		if interval and repos * 60 / interval > 50:
			wx.MessageBox(
				# Translators: Warning shown after saving settings. {repos} is the number of repositories,
				# {interval} is the check interval such as "5 minutes", {requests} is a number of requests per hour.
				_(
					"With {repos} repositories checked every {interval}, about {requests} requests per hour "
					"would be sent. GitHub allows 60 requests per hour without signing in, so some checks "
					"may be refused. Choose a longer interval or fewer repositories."
				).format(
					repos=repos, interval=settings.intervalLabel(interval),
					requests=int(repos * 60 / interval),
				),
				# Translators: Title of a warning message.
				_("Warning"), wx.OK | wx.ICON_WARNING, self,
			)
