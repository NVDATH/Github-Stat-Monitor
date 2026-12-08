# -*- coding: UTF-8 -*-
# GitHub Stat Monitor: results window, repository manager and settings panel.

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
		return _("GitHub requests: {limit} available, the count has been reset").format(limit=limit)
	remaining = max(0, rate["remaining"])
	# Translators: Status bar of the results window. {used} requests of {limit} allowed per hour were used,
	# {remaining} are left, and the count resets in {wait}, such as "12 min".
	return _("GitHub requests: {used} of {limit} used, {remaining} left, resets in {wait}").format(
		used=max(0, limit - remaining), limit=limit, remaining=remaining,
		wait=formatWait(rate["reset"] - now),
	)


def formatRow(row):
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
	return (_clip(name), _clip(downloads))


def levelTitle(view, path, nameStyle):
	"""Title of the results window for the level that path leads to."""
	info = levelInfo(view, path, nameStyle)
	if info is None:
		if view.lastCheck:
			age = formatAge(max(0, time.time() - view.lastCheck))
			# Translators: Title of the results window. {age} says how long ago the data was fetched.
			return _("GitHub Stat Monitor, checked {age}").format(age=age)
		# Translators: Title of the results window when nothing was fetched yet.
		return _("GitHub Stat Monitor, not checked yet")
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
	"""The results window: one list that works like folders, repositories, then releases, then files."""

	instance = None

	def __init__(self, parent, host, view, mode, onlyChanged, nameStyle, markSeen):
		super().__init__(parent, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
		self._closing = False
		self._host = host
		self._view = view
		self._mode = mode
		self._onlyChanged = onlyChanged
		self._nameStyle = nameStyle
		self._markSeen = markSeen
		self._path = ()
		self._cache = {}
		self.rows = buildRows(view, mode, onlyChanged, nameStyle, self._path)
		self.SetTitle(levelTitle(view, self._path, nameStyle))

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
		# Translators: Button in the results window that fetches again the repository of the focused row.
		self.refreshButton = wx.Button(self, label=_("&Refresh repository"))
		# Translators: Button in the results window that fetches again every repository.
		self.refreshAllButton = wx.Button(self, label=_("Refresh &all"))
		# Translators: Button in the results window that copies the visible rows as text.
		self.copyButton = wx.Button(self, label=_("&Copy"))
		# Translators: Button in the results window that closes it.
		self.closeButton = wx.Button(self, id=wx.ID_CLOSE, label=_("C&lose"))
		for button in (self.refreshButton, self.refreshAllButton, self.copyButton):
			buttons.Add(button, flag=wx.RIGHT, border=8)
		buttons.Add(self.closeButton)
		mainSizer.Add(buttons, flag=wx.ALIGN_RIGHT | wx.ALL, border=8)
		self.statusBar = wx.StatusBar(self)
		self.statusBar.SetFieldsCount(1)
		mainSizer.Add(self.statusBar, flag=wx.EXPAND)
		self.SetSizerAndFit(mainSizer)
		self.SetEscapeId(wx.ID_CLOSE)
		self._updateStatus()

		self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.onActivated)
		self.list.Bind(wx.EVT_KEY_DOWN, self.onKeyDown)
		self.Bind(wx.EVT_CHAR_HOOK, self.onCharHook)
		self.refreshButton.Bind(wx.EVT_BUTTON, lambda evt: self._refreshFocused())
		self.refreshAllButton.Bind(wx.EVT_BUTTON, lambda evt: self._refresh(None))
		self.copyButton.Bind(wx.EVT_BUTTON, self.onCopy)
		self.closeButton.Bind(wx.EVT_BUTTON, lambda evt: self.Close())
		self.Bind(wx.EVT_CLOSE, self.onClose)

		self.list.SetItemCount(len(self.rows))
		wx.CallAfter(self._initialFocus)

	# Data for the list

	def getCellText(self, item, column):
		try:
			cells = self._cache.get(item)
			if cells is None:
				cells = self._cache[item] = formatRow(self.rows[item])
			return cells[column]
		except (IndexError, KeyError):
			return ""

	def _focusedRow(self):
		index = self.list.GetFocusedItem()
		return self.rows[index] if 0 <= index < len(self.rows) else None

	def _render(self, focusKey=None):
		"""Show the rows of the current level again, focusing the row with focusKey, else the first."""
		self.rows = buildRows(self._view, self._mode, self._onlyChanged, self._nameStyle, self._path)
		if self._path and levelInfo(self._view, self._path, self._nameStyle) is None:
			# What this level showed does not exist any more.
			self._path = ()
			self.rows = buildRows(self._view, self._mode, self._onlyChanged, self._nameStyle, self._path)
		self._cache.clear()
		self.SetTitle(levelTitle(self._view, self._path, self._nameStyle))
		self.label.SetLabel(levelLabel(self._path))
		self.list.SetItemCount(len(self.rows))
		if not self.rows:
			# An emptied list cannot hold focus for NVDA, so move it to a button.
			self.closeButton.SetFocus()
			return
		self.list.RefreshItems(0, len(self.rows) - 1)
		index = 0
		for position, row in enumerate(self.rows):
			if row.key == focusKey:
				index = position
				break
		self._focusRow(index)

	def _focusRow(self, index):
		self.list.SetItemState(-1, 0, wx.LIST_STATE_SELECTED | wx.LIST_STATE_FOCUSED)
		self.list.Select(index)
		self.list.Focus(index)
		self.list.EnsureVisible(index)

	@_ignoreDeleted
	def _initialFocus(self):
		self.list.SetFocus()
		if self.rows:
			self._focusRow(0)

	def _updateStatus(self):
		self.statusBar.SetStatusText(rateText(self._view.rate, time.time()), 0)

	# Going into a repository or a release and back

	def _go(self, path, focusKey=None):
		self._path = path
		self._render(focusKey)
		# The title is the new place. NVDA does not say a changed title by itself.
		ui.message(levelTitle(self._view, self._path, self._nameStyle) if self._path else levelLabel(self._path).rstrip(":"))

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
		if evt.HasModifiers():
			evt.Skip()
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
			if evt.ControlDown():
				self._refresh(None)
			else:
				self._refreshFocused()
			return
		evt.Skip()

	# Refreshing

	def _refreshFocused(self):
		row = self._focusedRow()
		if row is not None:
			self._refresh([row.repo])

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

	# Buttons and closing

	def onCopy(self, evt):
		lines = [self.GetTitle()]
		for row in self.rows:
			lines.append("\t".join(formatRow(row)).rstrip())
		if api.copyToClip("\n".join(lines)):
			# Translators: Spoken after the rows of the results list were copied to the clipboard.
			ui.message(_("Copied"))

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
		gui.mainFrame.postPopup()
		self.Destroy()


class RepoManagerDialog(wx.Dialog):
	"""Add, edit, rename, reorder and remove repositories. The caller applies the result when accepted."""

	active = None

	def __init__(self, parent, entries):
		# Translators: Title of the dialog that manages the list of repositories.
		super().__init__(parent, title=_("Manage repositories"))
		self._entries = [[name, alias] for name, alias in entries]

		mainSizer = wx.BoxSizer(wx.VERTICAL)
		# Translators: Label of the list of repositories in the manage repositories dialog.
		label = wx.StaticText(self, label=_("Repositories (Ctrl+Up and Ctrl+Down change the order):"))
		mainSizer.Add(label, flag=wx.LEFT | wx.RIGHT | wx.TOP, border=8)
		self.list = _VirtualList(
			self, self,
			style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL,
			size=self.FromDIP(wx.Size(520, 240)),
		)
		# Translators: Column header of the list in the manage repositories dialog.
		self.list.InsertColumn(0, _("Repository"), width=self.FromDIP(300))
		# Translators: Column header of the list in the manage repositories dialog: the name shown instead
		# of the repository name, empty when there is none.
		self.list.InsertColumn(1, _("Name shown"), width=self.FromDIP(180))
		mainSizer.Add(self.list, proportion=1, flag=wx.EXPAND | wx.ALL, border=8)

		buttons = wx.BoxSizer(wx.HORIZONTAL)
		# Translators: Button in the manage repositories dialog.
		self.addButton = wx.Button(self, label=_("&Add..."))
		# Translators: Button in the manage repositories dialog.
		self.editButton = wx.Button(self, label=_("&Edit..."))
		# Translators: Button in the manage repositories dialog that changes the name shown for a repository.
		self.renameButton = wx.Button(self, label=_("Re&name..."))
		# Translators: Button in the manage repositories dialog.
		self.removeButton = wx.Button(self, label=_("&Remove"))
		for button in (self.addButton, self.editButton, self.renameButton, self.removeButton):
			buttons.Add(button, flag=wx.RIGHT, border=8)
		mainSizer.Add(buttons, flag=wx.LEFT | wx.RIGHT, border=8)
		mainSizer.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), flag=wx.EXPAND | wx.ALL, border=8)
		self.SetSizerAndFit(mainSizer)

		self.addButton.Bind(wx.EVT_BUTTON, self.onAdd)
		self.editButton.Bind(wx.EVT_BUTTON, self.onEdit)
		self.renameButton.Bind(wx.EVT_BUTTON, self.onRename)
		self.removeButton.Bind(wx.EVT_BUTTON, self.onRemove)
		self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.onEdit)
		self.list.Bind(wx.EVT_KEY_DOWN, self.onKeyDown)

		self._refresh(0 if self._entries else None)
		if self._entries:
			self.list.SetFocus()
		else:
			self.addButton.SetFocus()

	def getCellText(self, item, column):
		try:
			return self._entries[item][column]
		except IndexError:
			return ""

	def getEntries(self):
		return [(name, alias) for name, alias in self._entries]

	def _refresh(self, select=None):
		self.list.SetItemCount(len(self._entries))
		if self._entries:
			self.list.RefreshItems(0, len(self._entries) - 1)
		has = bool(self._entries)
		for button in (self.editButton, self.renameButton, self.removeButton):
			button.Enable(has)
		self.list.SetItemState(-1, 0, wx.LIST_STATE_SELECTED | wx.LIST_STATE_FOCUSED)
		if select is not None and has:
			select = max(0, min(select, len(self._entries) - 1))
			self.list.Select(select)
			self.list.Focus(select)
			self.list.EnsureVisible(select)

	def _selected(self):
		index = self.list.GetFirstSelected()
		return index if 0 <= index < len(self._entries) else -1

	def _ask(self, value=""):
		"""Ask for a repository until a valid one is entered. Returns None if cancelled."""
		# Translators: Prompt in the dialog that asks for a repository.
		prompt = _("Enter the repository as owner/name, or paste its GitHub address:")
		# Translators: Title of the dialog that asks for a repository.
		dialog = wx.TextEntryDialog(self, prompt, _("Repository"), value)
		try:
			while dialog.ShowModal() == wx.ID_OK:
				repo = parseRepo(dialog.GetValue())
				if repo is None:
					wx.MessageBox(
						# Translators: Error shown when the entered repository is not in a valid form.
						_("This is not a valid repository. Use the form owner/name."),
						# Translators: Title of an error message.
						_("Error"), wx.OK | wx.ICON_ERROR, self,
					)
					continue
				return repo
			return None
		finally:
			dialog.Destroy()

	def _isDuplicate(self, repo, ignoreIndex=None):
		return any(
			index != ignoreIndex and entry[0].lower() == repo.lower()
			for index, entry in enumerate(self._entries)
		)

	def onAdd(self, evt):
		repo = self._ask()
		if repo is None:
			return
		if self._isDuplicate(repo):
			# Translators: Error shown when the repository is already in the list.
			wx.MessageBox(_("This repository is already in the list."), _("Error"), wx.OK | wx.ICON_ERROR, self)
			return
		self._entries.append([repo, ""])
		self._refresh(len(self._entries) - 1)
		self.list.SetFocus()

	def onEdit(self, evt):
		index = self._selected()
		if index < 0:
			return
		repo = self._ask(self._entries[index][0])
		if repo is None:
			return
		if self._isDuplicate(repo, ignoreIndex=index):
			# Translators: Error shown when the repository is already in the list.
			wx.MessageBox(_("This repository is already in the list."), _("Error"), wx.OK | wx.ICON_ERROR, self)
			return
		self._entries[index][0] = repo
		self._refresh(index)
		self.list.SetFocus()

	def onRename(self, evt):
		index = self._selected()
		if index < 0:
			return
		name, alias = self._entries[index]
		# Translators: Prompt in the dialog that asks for the name shown for a repository. {repo} is the
		# repository, such as owner/name.
		prompt = _("Name to show for {repo}. Leave it empty to use the repository name format:").format(repo=name)
		# Translators: Title of the dialog that asks for the name shown for a repository.
		dialog = wx.TextEntryDialog(self, prompt, _("Rename"), alias)
		try:
			if dialog.ShowModal() != wx.ID_OK:
				return
			self._entries[index][1] = dialog.GetValue().strip()
		finally:
			dialog.Destroy()
		self._refresh(index)
		self.list.SetFocus()

	def onRemove(self, evt):
		index = self._selected()
		if index < 0:
			return
		del self._entries[index]
		self._refresh(index)
		if self._entries:
			self.list.SetFocus()
		else:
			# An emptied list cannot hold focus for NVDA, so move it to a button that is still enabled.
			self.addButton.SetFocus()

	def onKeyDown(self, evt):
		key = evt.GetKeyCode()
		if evt.ControlDown() and not evt.AltDown() and not evt.ShiftDown() and key in (wx.WXK_UP, wx.WXK_DOWN):
			self._move(-1 if key == wx.WXK_UP else 1)
			return
		evt.Skip()

	def _move(self, step):
		index = self._selected()
		target = index + step
		if index < 0 or not 0 <= target < len(self._entries):
			return
		self._entries[index], self._entries[target] = self._entries[target], self._entries[index]
		self._refresh(target)


def manageRepositories(parent, popup):
	"""Open the repository manager and apply what the user accepts.

	popup is True when it is opened from a gesture, which needs prePopup and postPopup.
	"""
	store = settings.runtime.store
	if store is None:
		return
	if RepoManagerDialog.active is not None:
		RepoManagerDialog.active.Raise()
		return
	if popup:
		gui.mainFrame.prePopup()
	dialog = RepoManagerDialog(parent, store.entries)
	RepoManagerDialog.active = dialog
	try:
		if dialog.ShowModal() == wx.ID_OK:
			store.setEntries(dialog.getEntries())
			try:
				store.save()
			except OSError:
				log.error("GithubStatMonitor: could not save the repository list", exc_info=True)
			if settings.runtime.onChanged:
				settings.runtime.onChanged()
	finally:
		RepoManagerDialog.active = None
		dialog.Destroy()
		if popup:
			gui.mainFrame.postPopup()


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

		# Translators: Label of a check box in the settings panel.
		self.seenCheck = helper.addItem(wx.CheckBox(self, label=_("Mark as &seen when the results window closes")))
		self.seenCheck.SetValue(settings.get("markSeenOnClose"))

		# Translators: Button in the settings panel that opens the dialog for the list of repositories.
		self.manageButton = helper.addItem(wx.Button(self, label=_("&Manage repositories...")))
		self.manageButton.Bind(wx.EVT_BUTTON, self.onManage)

	@staticmethod
	def _indexOf(choices, value):
		for index, (key, label) in enumerate(choices):
			if key == value:
				return index
		return 0

	def onManage(self, evt):
		manageRepositories(self, False)

	def onSave(self):
		conf = config.conf[settings.SECTION]
		interval = settings.INTERVAL_MINUTES[max(0, self.intervalChoice.GetSelection())]
		conf["interval"] = interval
		conf["mode"] = settings.MODE_CHOICES[max(0, self.modeChoice.GetSelection())][0]
		conf["listed"] = settings.LISTED_CHOICES[max(0, self.listedChoice.GetSelection())][0]
		conf["nameFormat"] = settings.NAME_FORMAT_CHOICES[max(0, self.nameChoice.GetSelection())][0]
		conf["announce"] = settings.ANNOUNCE_CHOICES[max(0, self.announceChoice.GetSelection())][0]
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
