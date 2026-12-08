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
from .rows import buildRows

addonHandler.initTranslation()

# A list cell holds about 511 UTF-16 units; stay below it.
_CELL_LIMIT = 500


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
	if isNew:
		if delta:
			# Translators: Change column of the results list for a release that appeared since last viewed.
			# {count} is the number of downloads it has had.
			return _("New, +{count}").format(count=delta)
		# Translators: Change column of the results list for a release that appeared since last viewed.
		return _("New")
	return "+%d" % delta if delta else "0"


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


def formatRow(row):
	"""The four cells (name, downloads, change, state) of a row."""
	indent = "  " * row.level
	if row.kind == "release":
		# Translators: Name cell of a release row in the results list. {tag} is the release tag, such as v1.2.
		name = _("Release {tag}").format(tag=row.name)
		if row.prerelease:
			# Translators: Added after the name of a release that is marked as a pre-release.
			name += " " + _("(pre-release)")
	elif row.kind == "asset":
		# Translators: Name cell of a downloadable file row in the results list. {name} is the file name.
		name = _("File {name}").format(name=row.name)
	else:
		name = row.name
	if row.kind == "error":
		downloads = errorText(row.errorKind, row.errorDetail)
		change = ""
	elif row.kind == "pending":
		# Translators: Shown in the results list for a repository that has not been checked yet.
		downloads = _("Not checked yet")
		change = ""
	else:
		if row.count is None:
			# Translators: Shown in the results list for a repository that has no releases.
			downloads = _("No releases")
		else:
			downloads = str(row.count)
		change = deltaText(row.delta, row.isNew) if row.count is not None else ""
	if row.expandable:
		# Translators: State cell of a results list row that can be opened to show its contents.
		state = _("expanded") if row.expanded else _("collapsed")
	else:
		state = ""
	return (_clip(indent + name), _clip(downloads), _clip(change), state)


class _VirtualList(wx.ListCtrl):
	"""A virtual list whose cells come from its owner (OnGetItemText must be on a ListCtrl subclass)."""

	def __init__(self, parent, owner, **kwargs):
		super().__init__(parent, **kwargs)
		self._owner = owner

	def OnGetItemText(self, item, column):
		return self._owner.getCellText(item, column)


class ResultsDialog(wx.Dialog):
	"""The results window: one list, repositories that open into releases and then files."""

	instance = None

	def __init__(self, parent, view, mode, onlyChanged, nameStyle, onSeen):
		super().__init__(parent, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
		self._closing = False
		self._view = view
		self._mode = mode
		self._onlyChanged = onlyChanged
		self._nameStyle = nameStyle
		self._onSeen = onSeen
		self._expanded = set()
		self._cache = {}
		self.rows = buildRows(view, mode, onlyChanged, nameStyle, self._expanded)
		if view.lastCheck:
			age = formatAge(max(0, time.time() - view.lastCheck))
			# Translators: Title of the results window. {age} says how long ago the data was fetched.
			title = _("GitHub Stat Monitor, checked {age}").format(age=age)
		else:
			# Translators: Title of the results window when nothing was fetched yet.
			title = _("GitHub Stat Monitor, not checked yet")
		self.SetTitle(title)

		mainSizer = wx.BoxSizer(wx.VERTICAL)
		# Translators: Label of the list in the results window.
		label = wx.StaticText(self, label=_("&Repositories:"))
		mainSizer.Add(label, flag=wx.LEFT | wx.RIGHT | wx.TOP, border=8)
		self.list = _VirtualList(
			self, self,
			style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL,
			size=self.FromDIP(wx.Size(720, 360)),
		)
		# Translators: Column header in the results list.
		self.list.InsertColumn(0, _("Name"), width=self.FromDIP(300))
		# Translators: Column header in the results list.
		self.list.InsertColumn(1, _("Downloads"), width=self.FromDIP(130))
		# Translators: Column header in the results list.
		self.list.InsertColumn(2, _("Change"), width=self.FromDIP(130))
		# Translators: Column header in the results list: whether a row is expanded or collapsed.
		self.list.InsertColumn(3, _("State"), width=self.FromDIP(100))
		mainSizer.Add(self.list, proportion=1, flag=wx.EXPAND | wx.ALL, border=8)

		buttons = wx.BoxSizer(wx.HORIZONTAL)
		# Translators: Button in the results window that copies the visible rows as text.
		self.copyButton = wx.Button(self, label=_("&Copy"))
		# Translators: Button in the results window that closes it.
		self.closeButton = wx.Button(self, id=wx.ID_CLOSE, label=_("C&lose"))
		buttons.Add(self.copyButton, flag=wx.RIGHT, border=8)
		buttons.Add(self.closeButton)
		mainSizer.Add(buttons, flag=wx.ALIGN_RIGHT | wx.ALL, border=8)
		self.SetSizerAndFit(mainSizer)
		self.SetEscapeId(wx.ID_CLOSE)

		self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.onActivated)
		self.list.Bind(wx.EVT_KEY_DOWN, self.onKeyDown)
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

	def _rebuild(self, focusKey):
		self.rows = buildRows(
			self._view, self._mode, self._onlyChanged, self._nameStyle, self._expanded,
		)
		self._cache.clear()
		self.list.SetItemCount(len(self.rows))
		if self.rows:
			self.list.RefreshItems(0, len(self.rows) - 1)
		for index, row in enumerate(self.rows):
			if row.key == focusKey:
				self._focusRow(index)
				break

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

	# Expand and collapse

	def _setExpanded(self, index, expand):
		if not 0 <= index < len(self.rows):
			return False
		row = self.rows[index]
		if not row.expandable or row.expanded == expand:
			return False
		if expand:
			self._expanded.add(row.key)
		else:
			self._expanded.discard(row.key)
			# Keep nothing open below a collapsed row, so opening it again starts compact.
			prefix = row.key + "#"
			self._expanded = {key for key in self._expanded if not key.startswith(prefix)}
		self._rebuild(row.key)
		if expand:
			# Translators: Spoken after a row of the results list was opened to show its contents.
			ui.message(_("Expanded"))
		else:
			# Translators: Spoken after a row of the results list was closed.
			ui.message(_("Collapsed"))
		return True

	def onActivated(self, evt):
		index = evt.GetIndex()
		if 0 <= index < len(self.rows):
			self._setExpanded(index, not self.rows[index].expanded)

	def onKeyDown(self, evt):
		key = evt.GetKeyCode()
		index = self.list.GetFocusedItem()
		if evt.HasModifiers() or index < 0 or index >= len(self.rows):
			evt.Skip()
			return
		row = self.rows[index]
		if key == wx.WXK_RIGHT and row.expandable and not row.expanded:
			self._setExpanded(index, True)
			return
		if key == wx.WXK_LEFT:
			if row.expanded:
				self._setExpanded(index, False)
				return
			if row.parentKey is not None:
				for parentIndex, other in enumerate(self.rows):
					if other.key == row.parentKey:
						self._focusRow(parentIndex)
						return
		evt.Skip()

	# Buttons and closing

	def onCopy(self, evt):
		lines = []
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
			if self._onSeen:
				self._onSeen(self._view.snapshots)
		except Exception:
			log.error("GithubStatMonitor: could not mark results as seen", exc_info=True)
		ResultsDialog.instance = None
		gui.mainFrame.postPopup()
		self.Destroy()


class RepoManagerDialog(wx.Dialog):
	"""Add, edit and remove repositories. The caller applies the result when it is accepted."""

	def __init__(self, parent, repos):
		# Translators: Title of the dialog that manages the list of repositories.
		super().__init__(parent, title=_("Manage repositories"))
		self._repos = list(repos)

		mainSizer = wx.BoxSizer(wx.VERTICAL)
		# Translators: Label of the list of repositories in the manage repositories dialog.
		label = wx.StaticText(self, label=_("&Repositories:"))
		mainSizer.Add(label, flag=wx.LEFT | wx.RIGHT | wx.TOP, border=8)
		self.list = _VirtualList(
			self, self,
			style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL,
			size=self.FromDIP(wx.Size(420, 220)),
		)
		# Translators: Column header of the list in the manage repositories dialog.
		self.list.InsertColumn(0, _("Repository"), width=self.FromDIP(380))
		mainSizer.Add(self.list, proportion=1, flag=wx.EXPAND | wx.ALL, border=8)

		buttons = wx.BoxSizer(wx.HORIZONTAL)
		# Translators: Button in the manage repositories dialog.
		self.addButton = wx.Button(self, label=_("&Add..."))
		# Translators: Button in the manage repositories dialog.
		self.editButton = wx.Button(self, label=_("&Edit..."))
		# Translators: Button in the manage repositories dialog.
		self.removeButton = wx.Button(self, label=_("&Remove"))
		for button in (self.addButton, self.editButton, self.removeButton):
			buttons.Add(button, flag=wx.RIGHT, border=8)
		mainSizer.Add(buttons, flag=wx.LEFT | wx.RIGHT, border=8)
		mainSizer.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), flag=wx.EXPAND | wx.ALL, border=8)
		self.SetSizerAndFit(mainSizer)

		self.addButton.Bind(wx.EVT_BUTTON, self.onAdd)
		self.editButton.Bind(wx.EVT_BUTTON, self.onEdit)
		self.removeButton.Bind(wx.EVT_BUTTON, self.onRemove)
		self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.onEdit)

		self._refresh(0 if self._repos else None)
		if self._repos:
			self.list.SetFocus()
		else:
			self.addButton.SetFocus()

	def getCellText(self, item, column):
		try:
			return self._repos[item]
		except IndexError:
			return ""

	def getRepos(self):
		return list(self._repos)

	def _refresh(self, select=None):
		self.list.SetItemCount(len(self._repos))
		if self._repos:
			self.list.RefreshItems(0, len(self._repos) - 1)
		has = bool(self._repos)
		self.editButton.Enable(has)
		self.removeButton.Enable(has)
		self.list.SetItemState(-1, 0, wx.LIST_STATE_SELECTED | wx.LIST_STATE_FOCUSED)
		if select is not None and has:
			select = max(0, min(select, len(self._repos) - 1))
			self.list.Select(select)
			self.list.Focus(select)
			self.list.EnsureVisible(select)

	def _ask(self, value=""):
		"""Ask for a repository until a valid, new one is entered. Returns None if cancelled."""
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
			index != ignoreIndex and existing.lower() == repo.lower()
			for index, existing in enumerate(self._repos)
		)

	def onAdd(self, evt):
		repo = self._ask()
		if repo is None:
			return
		if self._isDuplicate(repo):
			# Translators: Error shown when the repository is already in the list.
			wx.MessageBox(_("This repository is already in the list."), _("Error"), wx.OK | wx.ICON_ERROR, self)
			return
		self._repos.append(repo)
		self._refresh(len(self._repos) - 1)
		self.list.SetFocus()

	def onEdit(self, evt):
		index = self.list.GetFirstSelected()
		if index < 0 or index >= len(self._repos):
			return
		repo = self._ask(self._repos[index])
		if repo is None:
			return
		if self._isDuplicate(repo, ignoreIndex=index):
			# Translators: Error shown when the repository is already in the list.
			wx.MessageBox(_("This repository is already in the list."), _("Error"), wx.OK | wx.ICON_ERROR, self)
			return
		self._repos[index] = repo
		self._refresh(index)
		self.list.SetFocus()

	def onRemove(self, evt):
		index = self.list.GetFirstSelected()
		if index < 0 or index >= len(self._repos):
			return
		del self._repos[index]
		self._refresh(index)
		if self._repos:
			self.list.SetFocus()
		else:
			# An emptied list cannot hold focus for NVDA, so move it to a button that is still enabled.
			self.addButton.SetFocus()


class GithubStatMonitorSettingsPanel(gui.settingsDialogs.SettingsPanel):
	# Translators: Name of the settings category of the add-on.
	title = _("GitHub Stat Monitor")

	def makeSettings(self, settingsSizer):
		helper = guiHelper.BoxSizerHelper(self, sizer=settingsSizer)
		store = settings.runtime.store
		self._repos = list(store.repos) if store else []
		self._reposChanged = False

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
		dialog = RepoManagerDialog(self, self._repos)
		try:
			if dialog.ShowModal() == wx.ID_OK:
				self._repos = dialog.getRepos()
				self._reposChanged = True
		finally:
			dialog.Destroy()

	def onSave(self):
		conf = config.conf[settings.SECTION]
		interval = settings.INTERVAL_MINUTES[max(0, self.intervalChoice.GetSelection())]
		conf["interval"] = interval
		conf["mode"] = settings.MODE_CHOICES[max(0, self.modeChoice.GetSelection())][0]
		conf["listed"] = settings.LISTED_CHOICES[max(0, self.listedChoice.GetSelection())][0]
		conf["nameFormat"] = settings.NAME_FORMAT_CHOICES[max(0, self.nameChoice.GetSelection())][0]
		conf["announce"] = settings.ANNOUNCE_CHOICES[max(0, self.announceChoice.GetSelection())][0]
		conf["markSeenOnClose"] = self.seenCheck.GetValue()
		store = settings.runtime.store
		if store is not None and self._reposChanged:
			store.setRepos(self._repos)
			try:
				store.save()
			except OSError:
				log.error("GithubStatMonitor: could not save the repository list", exc_info=True)
		if settings.runtime.onChanged:
			settings.runtime.onChanged()
		if interval and len(self._repos) * 60 / interval > 50:
			wx.MessageBox(
				# Translators: Warning shown after saving settings. {repos} is the number of repositories,
				# {interval} is the check interval such as "5 minutes", {requests} is a number of requests per hour.
				_(
					"With {repos} repositories checked every {interval}, about {requests} requests per hour "
					"would be sent. GitHub allows 60 requests per hour without signing in, so some checks "
					"may be refused. Choose a longer interval or fewer repositories."
				).format(
					repos=len(self._repos), interval=settings.intervalLabel(interval),
					requests=int(len(self._repos) * 60 / interval),
				),
				# Translators: Title of a warning message.
				_("Warning"), wx.OK | wx.ICON_WARNING, self,
			)
