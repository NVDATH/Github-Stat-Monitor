## File: client.py
`py
# -*- coding: UTF-8 -*-
# GitHub Stat Monitor: GitHub releases client.
# Standard library only and no NVDA imports, so it can be tested without NVDA.

import json
import re
import urllib.error
import urllib.request

API_ROOT = "https://api.github.com"
USER_AGENT = "NVDA-GithubStatMonitor"
PER_PAGE = 100
MAX_PAGES = 5
TIMEOUT = 15

_OWNER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,38}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_URL_RE = re.compile(
	r"^(?:https?://)?(?:www\.)?github\.com/([^/\s]+)/([^/\s?#]+)",
	re.IGNORECASE,
)
_NEXT_RE = re.compile(r'<([^>]+)>\s*;\s*rel="next"')


def parseRepo(text):
	"""Return "owner/name" from "owner/name" or a github.com URL, or None if it is not valid."""
	text = (text or "").strip()
	match = _URL_RE.match(text)
	if match:
		owner, name = match.group(1), match.group(2)
	else:
		parts = text.strip("/").split("/")
		if len(parts) != 2:
			return None
		owner, name = parts
	if name.lower().endswith(".git"):
		name = name[:-4]
	if not _OWNER_RE.match(owner) or not _NAME_RE.match(name) or name in (".", ".."):
		return None
	return "%s/%s" % (owner, name)


class FetchResult:
	"""Outcome of one fetch.

	status: "ok", "notModified", "rateLimited" or "error".
	errorKind (when not ok): "notFound", "network", "badData", "http" or "rateLimited".
	"""

	def __init__(self, status="error"):
		self.status = status
		self.releases = []
		self.etag = None
		self.errorKind = None
		self.detail = ""
		self.rateRemaining = None
		self.rateReset = None
		self.retryAfter = None
		self.truncated = False


def _toInt(value):
	try:
		return int(value)
	except (TypeError, ValueError):
		return None


def _readRate(result, headers):
	if headers is None:
		return
	result.rateRemaining = _toInt(headers.get("X-RateLimit-Remaining"))
	result.rateReset = _toInt(headers.get("X-RateLimit-Reset"))
	result.retryAfter = _toInt(headers.get("Retry-After"))


def _nextLink(linkHeader):
	if not linkHeader:
		return None
	match = _NEXT_RE.search(linkHeader)
	if not match:
		return None
	url = match.group(1)
	# Never follow a link that leaves the GitHub API.
	return url if url.startswith(API_ROOT + "/") else None


def _simplify(item):
	"""Keep only what the add-on needs from one release. Drafts are skipped."""
	if not isinstance(item, dict) or item.get("draft"):
		return None
	try:
		releaseId = int(item["id"])
	except (KeyError, TypeError, ValueError):
		return None
	assets = []
	for asset in item.get("assets") or []:
		try:
			assets.append({
				"id": int(asset["id"]),
				"name": str(asset.get("name") or ""),
				"size": int(asset.get("size") or 0),
				"count": int(asset.get("download_count") or 0),
			})
		except (KeyError, TypeError, ValueError, AttributeError):
			continue
	return {
		"id": releaseId,
		"tag": str(item.get("tag_name") or item.get("name") or releaseId),
		"published": str(item.get("published_at") or ""),
		"prerelease": bool(item.get("prerelease")),
		"url": str(item.get("html_url") or ""),
		"assets": assets,
	}


def _failHttp(result, error):
	code = error.code
	_readRate(result, error.headers)
	if code == 304:
		result.status = "notModified"
		return
	limited = (
		code == 429
		or (code in (403, 429) and (result.rateRemaining == 0 or result.retryAfter is not None))
	)
	if limited:
		result.status = "rateLimited"
		result.errorKind = "rateLimited"
	elif code == 404:
		result.status = "error"
		result.errorKind = "notFound"
	else:
		result.status = "error"
		result.errorKind = "http"
	result.detail = str(code)


def fetchReleases(repo, etag=None, urlopen=None, timeout=TIMEOUT):
	"""Fetch the releases of "owner/name" (newest first, up to MAX_PAGES * PER_PAGE).

	One request returns both the latest release and every older one, so one request per repository
	is enough for both display modes. etag is sent as If-None-Match for the first page only.
	"""
	opener = urlopen or urllib.request.urlopen
	result = FetchResult()
	url = "%s/repos/%s/releases?per_page=%d" % (API_ROOT, repo, PER_PAGE)
	releases = []
	firstEtag = None
	pages = 0
	while url:
		headers = {
			"User-Agent": USER_AGENT,
			"Accept": "application/vnd.github+json",
			"X-GitHub-Api-Version": "2022-11-28",
		}
		if pages == 0 and etag:
			headers["If-None-Match"] = etag
		request = urllib.request.Request(url, headers=headers)
		try:
			with opener(request, timeout=timeout) as response:
				raw = response.read()
				responseHeaders = response.headers
		except urllib.error.HTTPError as error:
			_failHttp(result, error)
			return result
		except (urllib.error.URLError, OSError, ValueError) as error:
			result.status = "error"
			result.errorKind = "network"
			result.detail = str(getattr(error, "reason", error))
			return result
		_readRate(result, responseHeaders)
		try:
			data = json.loads(raw.decode("utf-8"))
		except (ValueError, UnicodeDecodeError):
			data = None
		if not isinstance(data, list):
			result.status = "error"
			result.errorKind = "badData"
			return result
		if pages == 0:
			firstEtag = responseHeaders.get("ETag")
		for item in data:
			release = _simplify(item)
			if release is not None:
				releases.append(release)
		pages += 1
		url = _nextLink(responseHeaders.get("Link"))
		if url and pages >= MAX_PAGES:
			result.truncated = True
			break
	result.status = "ok"
	result.releases = releases
	# An ETag only covers the first page, so it is useful only when there is one page.
	result.etag = firstEtag if (pages == 1 and not result.truncated) else None
	return result

``n
## File: dialogs.py
`py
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

``n
## File: monitor.py
`py
# -*- coding: UTF-8 -*-
# GitHub Stat Monitor: runs checks in the background and on demand.
# No NVDA imports. The owner supplies callbacks and does the thread hopping for the UI.

import logging
import threading
import time

from . import client

_log = logging.getLogger(__name__)

STARTUP_DELAY = 20
RATE_LIMIT_DEFAULT_WAIT = 900
RATE_LIMIT_MIN_WAIT = 60


class CycleResult:
	def __init__(self, manual):
		self.manual = manual
		self.checked = 0
		self.ok = 0
		self.failed = 0
		self.changed = []
		self.errors = []
		self.rateLimitedUntil = None
		self.aborted = False
		self.saveError = None


class Monitor:
	def __init__(self, store, getInterval, onCycleDone, onError=None, fetch=None, clock=None,
			startupDelay=STARTUP_DELAY):
		"""getInterval() returns seconds (0 = background checks off); onCycleDone(result) is called
		from a worker thread after every cycle that was not aborted."""
		self._store = store
		self._getInterval = getInterval
		self._onCycleDone = onCycleDone
		self._onError = onError or (lambda exc: _log.exception("Check failed", exc_info=exc))
		self._fetch = fetch or client.fetchReleases
		self._clock = clock or time.time
		self._startupDelay = startupDelay
		self._cycleLock = threading.Lock()
		self._stop = threading.Event()
		self._wake = threading.Event()
		self._thread = None
		self._startedAt = 0.0
		self._lastRun = store.lastCheck
		self._blockedUntil = 0.0

	def start(self):
		self._startedAt = self._clock()
		self._thread = threading.Thread(target=self._loop, name="GithubStatMonitor", daemon=True)
		self._thread.start()

	def stop(self):
		self._stop.set()
		self._wake.set()

	def reschedule(self):
		"""Call after the interval or the repository list changed."""
		self._wake.set()

	@property
	def busy(self):
		return self._cycleLock.locked()

	def checkNow(self):
		"""Start a check in a worker thread. Returns False if one is already running."""
		if not self._cycleLock.acquire(False):
			return False
		threading.Thread(
			target=self._cycle, args=(True, True), name="GithubStatMonitorManual", daemon=True,
		).start()
		return True

	def _loop(self):
		while not self._stop.is_set():
			interval = self._getInterval()
			if not interval or interval <= 0:
				self._wake.wait()
				self._wake.clear()
				continue
			due = max(self._lastRun + interval, self._startedAt + self._startupDelay, self._blockedUntil)
			timeout = due - self._clock()
			if timeout > 0 and self._wake.wait(timeout):
				self._wake.clear()
				continue
			if self._stop.is_set():
				break
			if self._cycle(False) is None:
				# A manual check is running; look again shortly.
				if self._wake.wait(5):
					self._wake.clear()

	def _cycle(self, manual, locked=False):
		if not locked and not self._cycleLock.acquire(False):
			return None
		result = CycleResult(manual)
		try:
			try:
				self._runCycle(result)
			except Exception as error:
				self._onError(error)
				result.failed += 1
		finally:
			self._lastRun = self._clock()
			self._cycleLock.release()
		self._wake.set()
		if not result.aborted:
			try:
				self._onCycleDone(result)
			except Exception as error:
				self._onError(error)
		return result

	def _runCycle(self, result):
		now = self._clock()
		if now < self._blockedUntil:
			result.rateLimitedUntil = self._blockedUntil
			return
		for name in self._store.repos:
			if self._stop.is_set():
				result.aborted = True
				break
			result.checked += 1
			fetched = self._fetch(name, etag=self._store.etag(name))
			now = self._clock()
			changed = self._store.applyResult(name, fetched, now)
			if fetched.status in ("ok", "notModified"):
				result.ok += 1
				if changed:
					result.changed.append(name)
				continue
			result.failed += 1
			result.errors.append((name, fetched.errorKind, fetched.detail))
			if fetched.status == "rateLimited":
				if fetched.rateReset:
					until = fetched.rateReset
				else:
					until = now + (fetched.retryAfter or RATE_LIMIT_DEFAULT_WAIT)
				until = max(until, now + RATE_LIMIT_MIN_WAIT)
				self._blockedUntil = until
				result.rateLimitedUntil = until
				break
		if result.ok:
			self._store.setLastCheck(self._clock())
		try:
			self._store.save()
		except OSError as error:
			result.saveError = error

``n
## File: rows.py
`py
# -*- coding: UTF-8 -*-
# GitHub Stat Monitor: turns a store View into the rows of the results list.
# No NVDA imports. Text is formatted (and translated) by the dialog, not here.

from .store import repoKey

_SUFFIX = "-for-nvda"


def displayName(repo, style):
	"""Name shown for "owner/name" according to the name format setting."""
	owner, sep, name = repo.partition("/")
	if not sep:
		return repo
	if style == "ownerRepo":
		return repo
	if style == "repoShort" and name.lower().endswith(_SUFFIX) and len(name) > len(_SUFFIX):
		return name[:-len(_SUFFIX)]
	return name


class Row:
	"""One visible row. kind: "repo", "release", "asset", "error" or "pending"."""

	__slots__ = (
		"kind", "key", "parentKey", "level", "name", "prerelease", "count", "delta",
		"isNew", "errorKind", "errorDetail", "expandable", "expanded",
	)

	def __init__(self, kind, key, level, name, parentKey=None, prerelease=False, count=None,
			delta=0, isNew=False, errorKind=None, errorDetail="", expandable=False, expanded=False):
		self.kind = kind
		self.key = key
		self.parentKey = parentKey
		self.level = level
		self.name = name
		self.prerelease = prerelease
		self.count = count
		self.delta = delta
		self.isNew = isNew
		self.errorKind = errorKind
		self.errorDetail = errorDetail
		self.expandable = expandable
		self.expanded = expanded


def buildRows(view, mode, onlyChanged, nameStyle, expanded):
	"""Flat list of the visible rows.

	mode is "latest" or "total". With onlyChanged, repositories that have data but did not change since
	they were last viewed are left out; repositories without data always stay, so a failure is visible.
	expanded is a set of row keys.
	"""
	rows = []
	for repo in view.views:
		if onlyChanged and repo.hasData and not repo.changed(mode):
			continue
		repoRowKey = repoKey(repo.name)
		name = displayName(repo.name, nameStyle)
		if not repo.hasData:
			error = repo.error or {}
			rows.append(Row(
				"error" if repo.error else "pending", repoRowKey, 0, name,
				errorKind=error.get("kind"), errorDetail=error.get("detail", ""),
			))
			continue
		if mode == "latest":
			latest = repo.latest
			count = latest.count if latest else None
			delta = latest.delta if latest else 0
			isNew = bool(latest and latest.isNew)
		else:
			count = repo.total if repo.releases else None
			delta = repo.totalDelta
			isNew = False
		isExpanded = repoRowKey in expanded and bool(repo.releases)
		rows.append(Row(
			"repo", repoRowKey, 0, name, count=count, delta=delta, isNew=isNew,
			expandable=bool(repo.releases), expanded=isExpanded,
		))
		if not isExpanded:
			continue
		for release in repo.releases:
			releaseKey = "%s#%d" % (repoRowKey, release.id)
			releaseExpanded = releaseKey in expanded and bool(release.assets)
			rows.append(Row(
				"release", releaseKey, 1, release.tag, parentKey=repoRowKey,
				prerelease=release.prerelease, count=release.count, delta=release.delta,
				isNew=release.isNew, expandable=bool(release.assets), expanded=releaseExpanded,
			))
			if not releaseExpanded:
				continue
			for asset in release.assets:
				rows.append(Row(
					"asset", "%s#%d" % (releaseKey, asset.id), 2, asset.name, parentKey=releaseKey,
					count=asset.count, delta=asset.delta,
				))
	return rows

``n
## File: settings.py
`py
# -*- coding: UTF-8 -*-
# GitHub Stat Monitor: configuration spec, choices and shared runtime references.

from types import SimpleNamespace

import addonHandler
import config

addonHandler.initTranslation()

SECTION = "githubStatMonitor"

CONF_SPEC = {
	# Background check interval in minutes; 0 turns background checks off.
	"interval": "integer(default=60, min=0, max=1440)",
	"mode": 'option("latest", "total", default="latest")',
	"listed": 'option("all", "changed", default="all")',
	"nameFormat": 'option("repo", "ownerRepo", "repoShort", default="repo")',
	"announce": 'option("off", "speech", "beep", default="off")',
	"markSeenOnClose": "boolean(default=True)",
}

INTERVAL_MINUTES = (0, 5, 10, 15, 20, 30, 45, 60, 120, 240, 360, 720, 1440)

MODE_CHOICES = (
	# Translators: A choice for which download count is shown for each repository.
	("latest", _("Latest release only")),
	# Translators: A choice for which download count is shown for each repository.
	("total", _("All releases (total)")),
)

LISTED_CHOICES = (
	# Translators: A choice for which repositories are listed in the results window.
	("all", _("All repositories")),
	# Translators: A choice for which repositories are listed in the results window.
	("changed", _("Only repositories that changed since last viewed")),
)

NAME_FORMAT_CHOICES = (
	# Translators: A choice for how a repository is named in the results list.
	("repo", _("Repository name")),
	# Translators: A choice for how a repository is named in the results list.
	("ownerRepo", _("Owner and repository name")),
	# Translators: A choice for how a repository is named in the results list.
	# Repository names of NVDA add-ons often end with "-for-nvda"; this choice leaves that part out.
	("repoShort", _("Repository name without the \"-for-nvda\" ending")),
)

ANNOUNCE_CHOICES = (
	# Translators: A choice for how changes found by a background check are announced.
	("off", _("Off")),
	# Translators: A choice for how changes found by a background check are announced.
	("speech", _("Speak the names of the repositories")),
	# Translators: A choice for how changes found by a background check are announced.
	("beep", _("Beep")),
)

# Set by the global plugin; read by the settings panel.
runtime = SimpleNamespace(store=None, onChanged=None)


def registerConfig():
	config.conf.spec[SECTION] = CONF_SPEC


def get(key):
	return config.conf[SECTION][key]


def intervalLabel(minutes):
	if minutes == 0:
		# Translators: A choice for the background check interval: no background checks.
		return _("Off")
	if minutes < 60:
		# Translators: A choice for the background check interval. {minutes} is a number such as 5.
		return _("{minutes} minutes").format(minutes=minutes)
	hours = minutes // 60
	if hours == 1:
		# Translators: A choice for the background check interval.
		return _("1 hour")
	# Translators: A choice for the background check interval. {hours} is a number such as 2.
	return _("{hours} hours").format(hours=hours)


def nearestInterval(minutes):
	"""Index in INTERVAL_MINUTES of the value closest to minutes (a hand-edited config may hold any number)."""
	return min(range(len(INTERVAL_MINUTES)), key=lambda index: abs(INTERVAL_MINUTES[index] - minutes))

``n
## File: store.py
`py
# -*- coding: UTF-8 -*-
# GitHub Stat Monitor: stored data, the "seen" baseline and the differences shown to the user.
# No NVDA imports, so it can be tested without NVDA.

import json
import os
import threading

STORE_VERSION = 1


def repoKey(name):
	"""GitHub names are case-insensitive, so data is keyed by the lower-case name."""
	return name.lower()


def releaseCount(release):
	return sum(asset["count"] for asset in release["assets"])


def latestOf(releases):
	"""The newest release that is not a pre-release; if there is none, the newest release."""
	for release in releases:
		if not release["prerelease"]:
			return release
	return releases[0] if releases else None


def snapshotOf(releases):
	"""{release id: {asset id: download count}} with string keys (JSON friendly)."""
	return {
		str(release["id"]): {str(asset["id"]): asset["count"] for asset in release["assets"]}
		for release in releases
	}


def signatureOf(releases):
	"""What a background check compares to decide that something changed."""
	latest = latestOf(releases)
	return (
		latest["id"] if latest else None,
		releaseCount(latest) if latest else 0,
		sum(releaseCount(release) for release in releases),
	)


class AssetView:
	__slots__ = ("id", "name", "count", "delta")

	def __init__(self, assetId, name, count, delta):
		self.id = assetId
		self.name = name
		self.count = count
		self.delta = delta


class ReleaseView:
	__slots__ = ("id", "tag", "prerelease", "count", "delta", "isNew", "assets")

	def __init__(self, releaseId, tag, prerelease, count, delta, isNew, assets):
		self.id = releaseId
		self.tag = tag
		self.prerelease = prerelease
		self.count = count
		self.delta = delta
		self.isNew = isNew
		self.assets = assets


class RepoView:
	"""One repository with counts and differences since the baseline (the last time it was viewed)."""

	def __init__(self, name, hasData=False, error=None, releases=None, latest=None):
		self.name = name
		self.hasData = hasData
		self.error = error
		self.releases = releases or []
		self.latest = latest
		self.total = sum(release.count for release in self.releases)
		self.totalDelta = sum(release.delta for release in self.releases)

	@property
	def changedLatest(self):
		return bool(self.latest and (self.latest.isNew or self.latest.delta > 0))

	@property
	def changedTotal(self):
		return any(release.isNew for release in self.releases) or self.totalDelta > 0

	def changed(self, mode):
		return self.changedLatest if mode == "latest" else self.changedTotal


class View:
	def __init__(self, views, snapshots, lastCheck):
		self.views = views
		self.snapshots = snapshots
		self.lastCheck = lastCheck

	def countChanged(self, mode):
		return sum(1 for repo in self.views if repo.hasData and repo.changed(mode))


def _makeRepoView(name, entry):
	if entry is None or entry["releases"] is None:
		return RepoView(name, hasData=False, error=entry["error"] if entry else None)
	baseline = entry["baseline"] or {}
	releases = []
	for release in entry["releases"]:
		known = baseline.get(str(release["id"]))
		isNew = known is None
		known = known or {}
		assets = []
		for asset in release["assets"]:
			delta = max(0, asset["count"] - known.get(str(asset["id"]), 0))
			assets.append(AssetView(asset["id"], asset["name"], asset["count"], delta))
		releases.append(ReleaseView(
			release["id"], release["tag"], release["prerelease"],
			sum(asset.count for asset in assets), sum(asset.delta for asset in assets),
			isNew, assets,
		))
	latestSource = latestOf(entry["releases"])
	latest = None
	if latestSource is not None:
		latest = next(release for release in releases if release.id == latestSource["id"])
	return RepoView(name, hasData=True, error=entry["error"], releases=releases, latest=latest)


class Store:
	def __init__(self, path=None):
		self._path = path
		self._lock = threading.RLock()
		self._repos = []
		self._data = {}
		self._lastCheck = 0.0
		self.loadError = None

	# Persistence

	def load(self):
		if not self._path or not os.path.isfile(self._path):
			return
		try:
			with open(self._path, "r", encoding="utf-8") as stream:
				raw = json.load(stream)
			repos = [str(name) for name in raw.get("repos", [])]
			data = raw.get("data", {})
			lastCheck = float(raw.get("lastCheck", 0))
			if not isinstance(data, dict):
				raise ValueError("data is not a dictionary")
		except (OSError, ValueError, AttributeError, TypeError) as error:
			self.loadError = error
			return
		with self._lock:
			self._repos = repos
			self._data = data
			self._lastCheck = lastCheck

	def save(self):
		"""Write the file atomically. Raises OSError when it cannot."""
		if not self._path:
			return
		with self._lock:
			payload = {
				"version": STORE_VERSION,
				"lastCheck": self._lastCheck,
				"repos": list(self._repos),
				"data": self._data,
			}
			text = json.dumps(payload, ensure_ascii=False)
		temporary = self._path + ".tmp"
		with open(temporary, "w", encoding="utf-8") as stream:
			stream.write(text)
		os.replace(temporary, self._path)

	# Repositories

	@property
	def repos(self):
		with self._lock:
			return list(self._repos)

	def setRepos(self, names):
		"""Replace the list. Data of repositories that stay is kept, the rest is dropped."""
		with self._lock:
			seen = set()
			cleaned = []
			for name in names:
				key = repoKey(name)
				if key not in seen:
					seen.add(key)
					cleaned.append(name)
			self._repos = cleaned
			self._data = {key: value for key, value in self._data.items() if key in seen}

	@property
	def lastCheck(self):
		with self._lock:
			return self._lastCheck

	def setLastCheck(self, when):
		with self._lock:
			self._lastCheck = when

	def etag(self, name):
		with self._lock:
			entry = self._data.get(repoKey(name))
			return entry["etag"] if entry and entry["releases"] is not None else None

	def hasAnyData(self):
		with self._lock:
			return any(entry["releases"] is not None for entry in self._data.values())

	# Updating

	def applyResult(self, name, result, now):
		"""Store one fetch result. Returns True when a repository that already had data changed."""
		with self._lock:
			key = repoKey(name)
			entry = self._data.get(key)
			if entry is None:
				entry = self._data[key] = {
					"etag": None, "fetched": 0, "releases": None, "baseline": None, "error": None,
				}
			if result.status == "ok":
				before = signatureOf(entry["releases"]) if entry["releases"] is not None else None
				entry["releases"] = result.releases
				entry["etag"] = result.etag
				entry["fetched"] = now
				entry["error"] = None
				if entry["baseline"] is None:
					# First data of a repository: it starts as seen, so it does not count as a change.
					entry["baseline"] = snapshotOf(result.releases)
				return before is not None and before != signatureOf(result.releases)
			if result.status == "notModified":
				entry["fetched"] = now
				entry["error"] = None
				return False
			entry["error"] = {"kind": result.errorKind or "http", "detail": result.detail}
			return False

	def markSeen(self, snapshots):
		"""Make the given snapshots (taken when the view was built) the new baseline."""
		with self._lock:
			for key, snapshot in snapshots.items():
				entry = self._data.get(key)
				if entry is not None and entry["releases"] is not None:
					entry["baseline"] = snapshot

	# Reading

	def buildView(self):
		with self._lock:
			views = []
			snapshots = {}
			for name in self._repos:
				key = repoKey(name)
				entry = self._data.get(key)
				views.append(_makeRepoView(name, entry))
				if entry is not None and entry["releases"] is not None:
					snapshots[key] = snapshotOf(entry["releases"])
			return View(views, snapshots, self._lastCheck)

``n
## File: __init__.py
`py
# -*- coding: UTF-8 -*-
# GitHub Stat Monitor: NVDA global plugin.
# Watches the download counts of GitHub releases, in the background and on demand.

import os
import threading
import time

import addonHandler
import config
import globalPluginHandler
import globalVars
import gui
import gui.settingsDialogs
import queueHandler
import scriptHandler
import tones
import ui
from logHandler import log

from . import settings
from .dialogs import GithubStatMonitorSettingsPanel, ResultsDialog, errorText
from .monitor import Monitor
from .rows import buildRows, displayName
from .store import Store

addonHandler.initTranslation()

PROGRESS_INTERVAL = 2.0
PROGRESS_PITCH = 600
PROGRESS_LENGTH = 40


class _ProgressBeeper:
	"""Beeps every couple of seconds while a manual check runs.

	The thread only decides when; the beep itself is queued to NVDA's main thread.
	"""

	def __init__(self):
		self._stop = threading.Event()
		self._thread = threading.Thread(target=self._run, name="GithubStatMonitorBeeper", daemon=True)

	def start(self):
		self._thread.start()

	def stop(self):
		self._stop.set()

	def _run(self):
		while True:
			queueHandler.queueFunction(queueHandler.eventQueue, tones.beep, PROGRESS_PITCH, PROGRESS_LENGTH)
			if self._stop.wait(PROGRESS_INTERVAL):
				break


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	# Translators: Category of the add-on's commands in the Input Gestures dialog.
	scriptCategory = _("GitHub Stat Monitor")

	def __init__(self):
		super().__init__()
		self._terminated = False
		self._beeper = None
		self._openAfterCheck = False
		self._intervalSeconds = 0
		settings.registerConfig()
		self.store = Store(os.path.join(globalVars.appArgs.configPath, "githubStatMonitor.json"))
		self.store.load()
		if self.store.loadError is not None:
			log.warning("GithubStatMonitor: could not read the stored data: %r" % (self.store.loadError,))
		settings.runtime.store = self.store
		settings.runtime.onChanged = self._applySettings
		self.monitor = Monitor(
			self.store, lambda: self._intervalSeconds, self._onCycleDone, onError=self._onMonitorError,
		)
		self._applySettings()
		gui.settingsDialogs.NVDASettingsDialog.categoryClasses.append(GithubStatMonitorSettingsPanel)
		config.post_configProfileSwitch.register(self._applySettings)
		self.monitor.start()

	def terminate(self):
		self._terminated = True
		try:
			config.post_configProfileSwitch.unregister(self._applySettings)
		except Exception:
			log.debugWarning("GithubStatMonitor: could not unregister the profile switch handler", exc_info=True)
		try:
			gui.settingsDialogs.NVDASettingsDialog.categoryClasses.remove(GithubStatMonitorSettingsPanel)
		except ValueError:
			pass
		self.monitor.stop()
		self._stopBeeper()
		dialog = ResultsDialog.instance
		if dialog is not None:
			try:
				dialog.Close(True)
			except RuntimeError:
				ResultsDialog.instance = None
		settings.runtime.store = None
		settings.runtime.onChanged = None
		try:
			self.store.save()
		except OSError:
			log.warning("GithubStatMonitor: could not save the stored data", exc_info=True)
		super().terminate()

	# Settings

	def _applySettings(self, *args, **kwargs):
		self._intervalSeconds = settings.get("interval") * 60
		self.monitor.reschedule()

	def _onMonitorError(self, error):
		log.error("GithubStatMonitor: check failed", exc_info=error)

	# Scripts

	@scriptHandler.script(
		# Translators: Description of a command in the Input Gestures dialog.
		description=_("Checks GitHub now for the latest download counts"),
	)
	def script_checkNow(self, gesture):
		self._startManualCheck(openAfter=False)

	@scriptHandler.script(
		# Translators: Description of a command in the Input Gestures dialog.
		description=_("Shows the stored download counts"),
	)
	def script_showResults(self, gesture):
		self._showResults(forceAll=False)

	@scriptHandler.script(
		# Translators: Description of a command in the Input Gestures dialog.
		description=_("Shows the stored download counts of all repositories, even when only changed ones are listed"),
	)
	def script_showAllResults(self, gesture):
		self._showResults(forceAll=True)

	# Manual check

	def _startManualCheck(self, openAfter):
		if not self.store.repos:
			self._sayNoRepositories()
			return False
		# Start the beeper first: a very fast check could otherwise finish before it exists.
		self._stopBeeper()
		self._openAfterCheck = openAfter
		self._beeper = _ProgressBeeper()
		self._beeper.start()
		if not self.monitor.checkNow():
			self._stopBeeper()
			self._openAfterCheck = False
			# Translators: Spoken when a check is requested while another one is still running.
			ui.message(_("A check is already running"))
			return False
		return True

	def _sayNoRepositories(self):
		# Translators: Spoken when a command needs repositories but none were added.
		ui.message(_("No repositories. Add some in the GitHub Stat Monitor category of NVDA settings."))

	def _stopBeeper(self):
		if self._beeper is not None:
			self._beeper.stop()
			self._beeper = None

	def _onCycleDone(self, result):
		# Runs in a worker thread: hand over to NVDA's main thread.
		queueHandler.queueFunction(queueHandler.eventQueue, self._handleCycleDone, result)

	def _handleCycleDone(self, result):
		if self._terminated:
			return
		if result.saveError is not None:
			log.warning("GithubStatMonitor: could not save the stored data: %r" % (result.saveError,))
		if result.manual:
			self._stopBeeper()
			openAfter = self._openAfterCheck
			self._openAfterCheck = False
			if openAfter and self.store.hasAnyData():
				self._showResults(forceAll=False)
				return
			ui.message(self._manualSummary(result))
		elif result.changed:
			self._announceBackgroundChanges(result)

	def _manualSummary(self, result):
		if result.rateLimitedUntil:
			clock = time.strftime("%H:%M", time.localtime(result.rateLimitedUntil))
			# Translators: Spoken when GitHub refused requests because of its rate limit.
			# {time} is the time of day when checks can resume, such as 14:35.
			return _("GitHub rate limit reached. Try again after {time}.").format(time=clock)
		if result.checked and result.failed == result.checked:
			name, kind, detail = result.errors[0]
			# Translators: Spoken when every repository failed to update. {reason} says why.
			return _("Check failed: {reason}").format(reason=errorText(kind, detail))
		view = self.store.buildView()
		changed = view.countChanged(settings.get("mode"))
		if changed:
			# Translators: Spoken after a check. {changed} is the number of repositories with changes
			# since the results were last viewed, {total} is the number of repositories.
			text = _("Changed since last viewed: {changed} of {total}").format(
				changed=changed, total=len(view.views),
			)
		else:
			# Translators: Spoken after a check when no repository changed since it was last viewed.
			text = _("No changes since last viewed")
		if result.failed:
			# Translators: Added to the spoken result of a check. {failed} is the number of repositories that failed.
			text += ". " + _("Failed: {failed}").format(failed=result.failed)
		return text

	def _announceBackgroundChanges(self, result):
		how = settings.get("announce")
		if how == "speech":
			style = settings.get("nameFormat")
			names = ", ".join(displayName(name, style) for name in result.changed)
			# Translators: Spoken when a background check found changes. {names} lists the repositories.
			ui.message(_("Download counts changed: {names}").format(names=names))
		elif how == "beep":
			tones.beep(880, 60)
			tones.beep(1100, 60)

	# Results

	def _showResults(self, forceAll):
		if not self.store.repos:
			self._sayNoRepositories()
			return
		dialog = ResultsDialog.instance
		if dialog is not None:
			dialog.Raise()
			dialog.list.SetFocus()
			return
		if not self.store.hasAnyData():
			# Nothing to show yet: fetch first, then open the window when the check is done.
			self._startManualCheck(openAfter=True)
			return
		mode = settings.get("mode")
		onlyChanged = settings.get("listed") == "changed" and not forceAll
		style = settings.get("nameFormat")
		view = self.store.buildView()
		if not buildRows(view, mode, onlyChanged, style, set()):
			# Translators: Spoken when the results window is requested but no repository changed since it
			# was last viewed.
			ui.message(_("No changes since last viewed"))
			return
		onSeen = self._markSeen if settings.get("markSeenOnClose") else None
		gui.mainFrame.prePopup()
		try:
			dialog = ResultsDialog(gui.mainFrame, view, mode, onlyChanged, style, onSeen)
			ResultsDialog.instance = dialog
			dialog.Show()
		except Exception:
			ResultsDialog.instance = None
			gui.mainFrame.postPopup()
			raise

	def _markSeen(self, snapshots):
		self.store.markSeen(snapshots)
		try:
			self.store.save()
		except OSError:
			log.warning("GithubStatMonitor: could not save the stored data", exc_info=True)

``n
