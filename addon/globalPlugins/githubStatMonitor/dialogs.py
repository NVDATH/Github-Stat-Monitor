# -*- coding: UTF-8 -*-
# GitHub Stat Monitor: the statistics window (results and repository management) and the settings panel.

import calendar
import functools
import os
import time
import urllib.parse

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
from .rows import buildRows, keyOfPath, levelInfo, shownName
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


def levelTitle(view, path, nameStyle):
	"""Title of the results window for the level that path leads to."""
	info = levelInfo(view, path, nameStyle)
	if info is None:
		if not view.views:
			# Translators: Title of the results window when no repository was added.
			return _("GitHub Stat Monitor, no repositories")
		if view.lastCheck:
			# Translators: Title of the results window. {age} says how long ago the data was fetched,
			# such as "5 min ago".
			return _("GitHub Stat Monitor, checked {age}").format(
				age=formatAge(max(0, time.time() - view.lastCheck)),
			)
		# Translators: Title of the results window when nothing was fetched yet.
		return _("GitHub Stat Monitor, not checked yet")
	if info["tag"] is None:
		# Translators: Title of the results window inside a repository. {name} is the repository,
		# {total} is the number of downloads of all its releases.
		return _("{name}, total {total}").format(name=info["name"], total=info["total"])
	# Translators: Title of the results window inside a release. {name} is the repository, {tag} is the
	# release such as v1.2, {total} is the number of downloads of all its files.
	return _("{name}, {tag}, total {total}").format(name=info["name"], tag=info["tag"], total=info["total"])


def levelLabel(path, onlyChanged=False):
	"""Label of the list for the level that path leads to. At the top it says which repositories are listed."""
	if not path:
		if onlyChanged:
			# Translators: Label of the list in the results window, at the top level, when only the
			# repositories that changed since they were last viewed are listed.
			return _("Changed repositories:")
		# Translators: Label of the list in the results window, at the top level, when every repository is listed.
		return _("All repositories:")
	if len(path) == 1:
		# Translators: Label of the list in the results window, inside a repository.
		return _("Releases:")
	# Translators: Label of the list in the results window, inside a release.
	return _("Files:")


def parsePublished(text):
	"""Seconds since the epoch of a time such as 2026-03-01T10:00:00Z, or None when it is not one."""
	try:
		return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ"))
	except (TypeError, ValueError):
		return None


def publishedText(text, now):
	"""A release time as "2026-03-01 10:00 UTC (12 d ago)", or "" when it is not known."""
	when = parsePublished(text)
	if when is None:
		return ""
	return "%s (%s)" % (
		time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(when)), formatAge(max(0, now - when)),
	)


def _dateOf(text):
	when = parsePublished(text)
	return "" if when is None else time.strftime("%Y-%m-%d", time.gmtime(when))


def formatSize(size):
	if size < 1024:
		# Translators: A file size. {count} is a number of bytes.
		return _("{count} bytes").format(count=size)
	value = float(size)
	for unit in ("KB", "MB", "GB"):
		value /= 1024
		if value < 1024 or unit == "GB":
			break
	return "%.1f %s" % (value, unit)


def countText(count, delta, isNew):
	"""Downloads with the change since last viewed, like "12 (+3)". The information window always shows it."""
	change = deltaText(delta, isNew)
	return "%d %s" % (count, change) if change else str(count)


def _field(label, value):
	# Translators: One line of the information window. {label} names a value, such as "Size", and {value} is the value.
	return _("{label}: {value}").format(label=label, value=value)


def _releaseName(release):
	if release.prerelease:
		return release.tag + " " + _("(pre-release)")
	return release.tag


def _releaseTitle(release, now):
	"""The release and when it was published, like "v1.2, 2026-03-01 10:00 UTC (12 d ago)"."""
	stamp = publishedText(release.published, now)
	return "%s, %s" % (_releaseName(release), stamp) if stamp else _releaseName(release)


def _releaseFields(release, now):
	"""The lines about when a release was published and where it is, when known."""
	lines = []
	stamp = publishedText(release.published, now)
	if stamp:
		# Translators: Label in the information window, before the time a release was published.
		lines.append(_field(_("Published"), stamp))
	if release.url:
		# Translators: Label in the information window, before the web address of a repository or a release.
		lines.append(_field(_("Address"), release.url))
	return lines


def _watchText(stats, releases):
	if stats and releases:
		# Translators: Shown in the information window of a repository: both its download statistics and its new releases are followed.
		return _("Download statistics and new releases")
	if stats:
		# Translators: Shown in the information window of a repository: only its download statistics are followed.
		return _("Download statistics only")
	if releases:
		# Translators: Shown in the information window of a repository: only its new releases are followed.
		return _("New releases only")
	# Translators: Shown in the information window of a repository: nothing is followed.
	return _("Nothing")


def _repoInfo(repo, now):
	lines = [
		# Translators: Label in the information window, before the name of a repository.
		_field(_("Repository"), repo.name),
		_field(_("Address"), "https://github.com/" + repo.name),
		# Translators: Label in the information window, before what is followed for a repository.
		_field(_("Watching"), _watchText(repo.watchStats, repo.watchReleases)),
	]
	if repo.error:
		# Translators: Label in the information window, before what went wrong at the last check.
		lines.append(_field(_("Last problem"), errorText(repo.error.get("kind"), repo.error.get("detail", ""))))
	if not repo.hasData:
		if not repo.error:
			lines.append(_("Not checked yet"))
		return lines
	if repo.fetched:
		# Translators: Label in the information window, before how long ago the repository was fetched.
		lines.append(_field(_("Last fetched"), formatAge(max(0, now - repo.fetched))))
	if not repo.releases:
		lines.append(_("No releases"))
		return lines
	# Translators: Label in the information window, before the number of releases of a repository.
	lines.append(_field(_("Releases"), str(len(repo.releases))))
	# Translators: Label in the information window, before the downloads of all releases together.
	lines.append(_field(_("Downloads of all releases"), countText(repo.total, repo.totalDelta, False)))
	latest = repo.latest
	if latest is not None:
		# Translators: Label in the information window, before the newest release that is not a pre-release.
		lines.append(_field(_("Latest release"), _releaseTitle(latest, now)))
		# Translators: Label in the information window, before the downloads of the latest release.
		lines.append(_field(
			_("Downloads of the latest release"), countText(latest.count, latest.delta, latest.isNew),
		))
	lines.append("")
	lines.append(_("Releases:"))
	for release in repo.releases:
		# Translators: One release in the list of the information window of a repository. {name} is the release
		# such as v1.2, {date} is when it was published such as 2026-03-01 ("?" when not known), {downloads} is the
		# number of downloads, which may be followed by the change since last viewed.
		lines.append(_("{name}, {date}, downloads: {downloads}").format(
			name=_releaseName(release), date=_dateOf(release.published) or "?",
			downloads=countText(release.count, release.delta, release.isNew),
		))
	return lines


def _releaseInfo(repo, release, now):
	lines = [
		_field(_("Repository"), repo.name),
		# Translators: Label in the information window, before the name of a release such as v1.2.
		_field(_("Release"), _releaseName(release)),
	]
	lines.extend(_releaseFields(release, now))
	lines.append(_field(_("Downloads"), countText(release.count, release.delta, release.isNew)))
	lines.append("")
	lines.append(_("Files:"))
	if not release.assets:
		# Translators: Shown in the information window of a release that has no files.
		lines.append(_("No files"))
	for asset in release.assets:
		# Translators: One file in the list of the information window of a release. {name} is the file name,
		# {size} is its size such as 1.2 MB, {downloads} is the number of downloads, which may be followed by
		# the change since last viewed.
		lines.append(_("{name}, {size}, downloads: {downloads}").format(
			name=asset.name, size=formatSize(asset.size), downloads=countText(asset.count, asset.delta, False),
		))
	return lines


def _assetInfo(repo, release, asset, now):
	lines = [
		_field(_("Repository"), repo.name),
		_field(_("Name"), asset.name),
		# Translators: Label in the information window, before the size of a file.
		_field(_("Size"), formatSize(asset.size)),
		_field(_("Downloads"), countText(asset.count, asset.delta, False)),
		_field(_("Release"), _releaseName(release)),
	]
	lines.extend(_releaseFields(release, now))
	return lines


GITHUB = "https://github.com/"


def _find(view, row):
	"""(repository, release, file) of a row of the results list, the last two None where the row has none.

	None when the data of the row is gone.
	"""
	repo = next((item for item in view.views if item.name == row.repo), None)
	if repo is None:
		return None
	release = None
	if row.releaseId is not None:
		release = next((item for item in repo.releases if item.id == row.releaseId), None)
	asset = None
	if row.kind == "asset" and release is not None:
		asset = next((item for item in release.assets if item.id == row.assetId), None)
	return repo, release, asset


def _releasePage(page, release):
	if release.url.startswith(GITHUB):
		return release.url
	return "%s/releases/tag/%s" % (page, urllib.parse.quote(release.tag, safe="/"))


def _downloadAddress(page, release, asset):
	return "%s/releases/download/%s/%s" % (
		page, urllib.parse.quote(release.tag, safe="/"), urllib.parse.quote(asset.name, safe=""),
	)


def infoFiles(view, row):
	"""The files of the release of a row, for the list in its information window.

	[(name, downloads, size, download address)], empty for anything but a release that has files.
	"""
	if row.kind != "release":
		return []
	found = _find(view, row)
	if found is None or found[1] is None:
		return []
	page = GITHUB + found[0].name
	return [
		(
			item.name, countText(item.count, item.delta, False), formatSize(item.size),
			_downloadAddress(page, found[1], item),
		)
		for item in found[1].assets
	]


def infoLinks(view, row):
	"""(address, download) of a row: its page on GitHub and, for a file, the address that downloads it.

	Built from what is stored, without a request. None where there is none.
	"""
	found = _find(view, row)
	if found is None:
		return (None, None)
	repo, release, asset = found
	page = GITHUB + repo.name
	if row.kind == "asset":
		if asset is None:
			return (None, None)
		return (_releasePage(page, release), _downloadAddress(page, release, asset))
	if row.kind == "release":
		if release is None:
			return (None, None)
		return (_releasePage(page, release), None)
	return (page, None)


def openAddress(address):
	"""Open a GitHub address in the default web browser. Anything else is refused: the address comes from stored data."""
	if not address or not address.startswith(GITHUB):
		return False
	try:
		os.startfile(address)
	except OSError:
		log.warning("GithubStatMonitor: could not open an address", exc_info=True)
		# Translators: Spoken when the web browser could not be started to open an address.
		ui.message(_("Could not open the address"))
		return False
	return True


def infoText(view, row, nameStyle, now):
	"""(title, text) about a row of the results list, from the data already fetched, or None when there is none."""
	found = _find(view, row)
	if found is None:
		return None
	repo, release, asset = found
	name = shownName(repo.name, repo.alias, nameStyle)
	if row.kind == "asset":
		if asset is None:
			return None
		subject, lines = asset.name, _assetInfo(repo, release, asset, now)
	elif row.kind == "release":
		if release is None:
			return None
		subject, lines = "%s, %s" % (name, release.tag), _releaseInfo(repo, release, now)
	else:
		subject, lines = name, _repoInfo(repo, now)
	# Translators: Title of the information window. {subject} is a repository, a release or a file.
	return (_("Information: {subject}").format(subject=subject), "\n".join(lines))


class InfoDialog(wx.Dialog):
	"""Read-only text about one row of the results list, with a button to copy it.

	A window of its own and not ui.browseableMessage: that one is not modal, so it could not be reached from
	the results window when this is opened modally from the settings, and it differs between NVDA versions.
	"""

	def __init__(self, parent, title, text, address=None, download=None, files=None):
		super().__init__(parent, title=title, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
		self._text = text
		self._address = address
		self._download = download
		# [(name, downloads, size, download address)] of a release; the file of a file row is in download.
		self._files = list(files or [])
		mainSizer = wx.BoxSizer(wx.VERTICAL)
		# Translators: Label of the read-only text in the information window.
		label = wx.StaticText(self, label=_("&Information:"))
		mainSizer.Add(label, flag=wx.LEFT | wx.RIGHT | wx.TOP, border=8)
		# With a list of files below it the text is shorter, so the window stays within the screen.
		textHeight = 200 if self._files else 320
		self.textCtrl = wx.TextCtrl(
			self, value=text, style=wx.TE_MULTILINE | wx.TE_READONLY, size=self.FromDIP(wx.Size(560, textHeight)),
		)
		mainSizer.Add(self.textCtrl, proportion=1, flag=wx.EXPAND | wx.ALL, border=8)
		if self._files:
			# Translators: Label of the list of the files of a release in the information window.
			mainSizer.Add(wx.StaticText(self, label=_("&Files:")), flag=wx.LEFT | wx.RIGHT, border=8)
			self.fileList = _VirtualList(
				self, self, style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL,
				size=self.FromDIP(wx.Size(560, 110)),
			)
			# Translators: Column header in the list of files of the information window.
			self.fileList.InsertColumn(0, _("Name"), width=self.FromDIP(300))
			# Translators: Column header in the list of files of the information window.
			self.fileList.InsertColumn(1, _("Downloads"), width=self.FromDIP(140))
			# Translators: Column header in the list of files of the information window.
			self.fileList.InsertColumn(2, _("Size"), width=self.FromDIP(110))
			mainSizer.Add(self.fileList, flag=wx.EXPAND | wx.ALL, border=8)
		buttons = wx.BoxSizer(wx.HORIZONTAL)
		if address:
			# Translators: Button in the information window that opens the page of what it is about on GitHub, in the web browser.
			self.webButton = wx.Button(self, label=_("Open on &GitHub"))
			self.webButton.Bind(wx.EVT_BUTTON, lambda evt: openAddress(self._address))
			buttons.Add(self.webButton, flag=wx.RIGHT, border=8)
		if download or self._files:
			# Translators: Button in the information window that starts the download of the file, in the web browser.
			self.downloadButton = wx.Button(self, label=_("&Download file"))
			self.downloadButton.Bind(wx.EVT_BUTTON, self.onDownload)
			buttons.Add(self.downloadButton, flag=wx.RIGHT, border=8)
		self.copyButton = wx.Button(self, label=_("&Copy"))
		self.closeButton = wx.Button(self, id=wx.ID_CLOSE, label=_("C&lose"))
		buttons.Add(self.copyButton, flag=wx.RIGHT, border=8)
		buttons.Add(self.closeButton)
		mainSizer.Add(buttons, flag=wx.ALIGN_RIGHT | wx.ALL, border=8)
		self.SetSizerAndFit(mainSizer)
		self.SetEscapeId(wx.ID_CLOSE)
		self.copyButton.Bind(wx.EVT_BUTTON, self.onCopy)
		self.closeButton.Bind(wx.EVT_BUTTON, lambda evt: self.EndModal(wx.ID_CLOSE))
		if self._files:
			self.fileList.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda evt: self._downloadFile(evt.GetIndex()))
			self.fileList.SetItemCount(len(self._files))
			# A file is selected before the window is shown, so the button has one to download.
			self.fileList.Select(0)
			self.fileList.Focus(0)
		# Focus is given once, before the window is shown.
		self.textCtrl.SetInsertionPoint(0)
		self.textCtrl.SetFocus()

	def getCellText(self, item, column):
		try:
			return self._files[item][column]
		except IndexError:
			return ""

	def _downloadFile(self, index):
		if 0 <= index < len(self._files):
			openAddress(self._files[index][3])

	def onDownload(self, evt):
		"""Download the focused file of the list, or the file the window is about."""
		if not self._files:
			openAddress(self._download)
			return
		index = self.fileList.GetFocusedItem()
		if index < 0:
			index = self.fileList.GetFirstSelected()
		self._downloadFile(index)

	def onCopy(self, evt):
		if api.copyToClip(self._text):
			ui.message(_("Copied"))
		self.textCtrl.SetFocus()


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
		self.label = wx.StaticText(self, label=levelLabel(self._path, self._onlyChanged))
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
		self.addButton = wx.Button(self, label=_("&Add..."))
		# Translators: Button in the results window that fetches again the repository of the focused row.
		self.refreshButton = wx.Button(self, label=_("&Refresh repository"))
		# Translators: Button in the results window that fetches again every repository.
		self.refreshAllButton = wx.Button(self, label=_("Re&fresh all"))
		# The label of this button says what it does now; see _updateControls.
		self.toggleButton = wx.Button(self)
		# Translators: Button in the results window that opens a menu to choose the order of the repositories.
		self.sortButton = wx.Button(self, label=_("Sor&t..."))
		# Translators: Button in the results window that shows what is known about the focused row.
		self.infoButton = wx.Button(self, label=_("&Info..."))
		# Translators: Button in the results window that opens the page of the focused row on GitHub, in the web browser.
		self.openButton = wx.Button(self, label=_("Open on &GitHub"))
		# Translators: Button in the results window that starts the download of the focused file, in the web browser.
		self.downloadButton = wx.Button(self, label=_("&Download file"))
		# Translators: Button in the results window that copies the visible rows as text.
		self.copyButton = wx.Button(self, label=_("&Copy"))
		# Translators: Button in the results window that opens the settings of the add-on.
		self.settingsButton = wx.Button(self, label=_("S&ettings..."))
		# Translators: Button in the results window that closes it.
		self.closeButton = wx.Button(self, id=wx.ID_CLOSE, label=_("C&lose"))
		for button in (
			self.addButton, self.refreshButton, self.refreshAllButton, self.toggleButton, self.sortButton,
			self.infoButton, self.openButton, self.downloadButton, self.copyButton, self.settingsButton,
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
		self.list.Bind(wx.EVT_CONTEXT_MENU, self.onContextMenu)
		self.Bind(wx.EVT_CHAR_HOOK, self.onCharHook)
		self.addButton.Bind(wx.EVT_BUTTON, lambda evt: self._afterButton(self._add))
		self.refreshButton.Bind(wx.EVT_BUTTON, lambda evt: self._afterButton(self._refreshFocused))
		self.refreshAllButton.Bind(wx.EVT_BUTTON, lambda evt: self._afterButton(self._refreshAll))
		self.toggleButton.Bind(wx.EVT_BUTTON, lambda evt: self._afterButton(self._toggleListed))
		self.sortButton.Bind(wx.EVT_BUTTON, self.onSort)
		self.infoButton.Bind(wx.EVT_BUTTON, lambda evt: self._afterButton(self._showInfo))
		self.openButton.Bind(wx.EVT_BUTTON, lambda evt: self._afterButton(self._openOnGitHub))
		self.downloadButton.Bind(wx.EVT_BUTTON, lambda evt: self._afterButton(self._downloadFile))
		self.copyButton.Bind(wx.EVT_BUTTON, self.onCopy)
		self.settingsButton.Bind(wx.EVT_BUTTON, lambda evt: self._openSettings())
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
		return levelTitle(self._view, self._path, self._nameStyle)

	def getCellText(self, item, column):
		try:
			if column == 2:
				return self._sizeText(self.rows[item])
			cells = self._cache.get(item)
			if cells is None:
				cells = self._cache[item] = formatRow(self.rows[item], self._showChange)
			return cells[column]
		except (IndexError, KeyError):
			return ""

	def _focusedRow(self):
		index = self.list.GetFocusedItem()
		return self.rows[index] if 0 <= index < len(self.rows) else None

	def _sizeText(self, row):
		return formatSize(row.size) if row.kind == "asset" else ""

	def _updateColumns(self):
		"""The list has a column for the size only where files are listed."""
		wanted = len(self._path) == 2
		if wanted and self.list.GetColumnCount() == 2:
			self.list.SetColumnWidth(0, self.FromDIP(300))
			self.list.SetColumnWidth(1, self.FromDIP(160))
			# Translators: Column header in the results list.
			self.list.InsertColumn(2, _("Size"), width=self.FromDIP(120))
		elif not wanted and self.list.GetColumnCount() > 2:
			self.list.DeleteColumn(2)
			self.list.SetColumnWidth(0, self.FromDIP(380))
			self.list.SetColumnWidth(1, self.FromDIP(200))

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
		self._updateColumns()
		self.SetTitle(self._title())
		self.label.SetLabel(levelLabel(self._path, self._onlyChanged))
		self._updateControls()
		self.list.SetItemCount(len(self.rows))
		if not self.rows:
			self._focusEmpty()
			ui.message(self._emptyText())
			return
		self.list.RefreshItems(0, len(self.rows) - 1)
		index = 0
		for position, row in enumerate(self.rows):
			if row.key == focusKey:
				index = position
				break
		self._focusRow(index)

	def _emptyText(self):
		"""What to say when nothing is listed."""
		if self._onlyChanged and self._view.views and not self._path:
			# Translators: Spoken when the results window lists only the changed repositories and none changed
			# since they were last viewed.
			return _("No changes since last viewed")
		return self.GetTitle()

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
		self.infoButton.Enable(bool(self.rows))
		self.openButton.Enable(bool(self.rows))
		# A window opened from the settings is modal: the settings are right behind it.
		self._setUsable(self.settingsButton, not self._modal)
		# Only the list of the files has files to download.
		self._setUsable(self.downloadButton, len(self._path) == 2 and bool(self.rows))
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
			ui.message(levelLabel(self._path, self._onlyChanged).rstrip(":"))

	def _open(self, row):
		if row is not None and row.path is not None:
			self._go(row.path)

	def _up(self):
		if self._path:
			self._go(self._path[:-1], keyOfPath(self._path))

	def onActivated(self, evt):
		index = evt.GetIndex()
		if 0 <= index < len(self.rows):
			row = self.rows[index]
			if row.kind == "asset":
				# The default action on a file is to download it.
				self._downloadRow(row)
			else:
				self._open(row)

	def onKeyDown(self, evt):
		key = evt.GetKeyCode()
		if evt.ControlDown() and not evt.AltDown() and not evt.ShiftDown() and key in (wx.WXK_UP, wx.WXK_DOWN):
			if not self._path:
				self._move(-1 if key == wx.WXK_UP else 1)
				return
			evt.Skip()
			return
		if evt.ControlDown() and not evt.AltDown() and not evt.ShiftDown() and key in (ord("O"), ord("D")):
			if key == ord("O"):
				self._openOnGitHub()
			else:
				self._downloadFile()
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
		if self.rows:
			# An empty list has said so already.
			ui.message(levelLabel(self._path, self._onlyChanged).rstrip(":"))

	def onSort(self, evt):
		if self._path:
			return
		entries = [
			(label, functools.partial(self.setSort, key, label), key == self._sort)
			for key, label in settings.SORT_CHOICES
		]
		position = self.sortButton.GetPosition()
		self._popupMenu(entries, wx.Point(position.x, position.y + self.sortButton.GetSize().height))
		self._returnFocus()

	def setSort(self, key, label):
		focused = self._focusedRow()
		self._sort = key
		# Kept like a choice made in the settings.
		settings.setValue("sort", key)
		self._render(focused.key if focused is not None else None)
		# The label of a menu item holds the marker of its access key.
		ui.message(settings.plainLabel(label))

	# Menus

	def _popupMenu(self, entries, point):
		"""Show a menu and run the action of the chosen item.

		entries are (label, action, checked), or None for a separator; checked is None for a plain item,
		True or False for a radio item, and ("check", True or False) for a check item. The handlers are removed afterwards: wx gives the ids of the items back
		when the menu is destroyed, so a later menu can get the same ones.
		"""
		menu = wx.Menu()
		ids = []
		try:
			for entry in entries:
				if entry is None:
					menu.AppendSeparator()
					continue
				label, action, checked = entry
				if checked is None:
					item = menu.Append(wx.ID_ANY, label)
				elif isinstance(checked, tuple):
					item = menu.AppendCheckItem(wx.ID_ANY, label)
					item.Check(checked[1])
				else:
					item = menu.AppendRadioItem(wx.ID_ANY, label)
					item.Check(checked)
				ids.append(item.GetId())
				self.Bind(wx.EVT_MENU, lambda evt, action=action: action(), id=item.GetId())
			self.PopupMenu(menu, point)
		finally:
			for itemId in ids:
				self.Unbind(wx.EVT_MENU, id=itemId)
			menu.Destroy()

	def onContextMenu(self, evt):
		position = evt.GetPosition()
		if position == wx.DefaultPosition:
			# From the keyboard (the Applications key or Shift+F10): open it under the focused row.
			index = self.list.GetFocusedItem()
			rect = self.list.GetItemRect(index) if index >= 0 else wx.Rect(0, 0, 0, 0)
			position = self.list.ClientToScreen(wx.Point(rect.x + 8, rect.y + rect.height))
		self._popupMenu(self._contextEntries(self._focusedRow()), self.ScreenToClient(position))
		self._returnFocus()

	def _moveOptions(self, row):
		"""(up, down): whether row can move. Moving needs every repository listed, in the manual order."""
		if self._path or self._onlyChanged or self._sort != "manual":
			return (False, False)
		entries = self._host.store.entries
		index = self._entryIndex(entries, row.repo)
		if index < 0:
			return (False, False)
		return (index > 0, index < len(entries) - 1)

	def _contextEntries(self, row):
		"""The items of the context menu of the list for the focused row, as _popupMenu wants them.

		The most used come first: what can be done with the focused item (on a file the download comes
		first, as it is what Enter does), then refreshing, then the changes to the list, then adding, and at
		the end going back. The key written after the tab of a label is only a reminder of the key that does
		the same; the code adds it.
		"""
		if row is None:
			return [] if self._path else [(_("&Add..."), self._add, None)]
		address, download = infoLinks(self._view, row)
		entries = []
		if download:
			# Translators: Item of the context menu of the results list that starts the download of the focused file, in the web browser.
			entries.append((_("&Download file") + "\tEnter", self._downloadFile, None))
		if row.path is not None:
			# Translators: Item of the context menu of the results list that opens the focused row.
			entries.append((_("&Open") + "\tEnter", lambda: self._open(row), None))
		entries.append((_("&Info..."), self._showInfo, None))
		if address:
			# Translators: Item of the context menu of the results list that opens the page of the focused repository, release or file on GitHub, in the web browser.
			entries.append((_("Open on &GitHub") + "\tCtrl+O", self._openOnGitHub, None))
		entries.append((_("&Refresh repository") + "\tF5", self._refreshFocused, None))
		entries.append(None)
		if self._path:
			# Translators: Item of the context menu of the results list that goes back one level.
			entries.append((_("&Back") + "\tLeft", self._up, None))
			return entries
		# Translators: Item of the context menu of the results list that renames the focused repository.
		entries.append((_("Re&name...") + "\tF2", self._rename, None))
		stats, releases = self._host.store.trackOf(row.repo)
		# Translators: Check item of the context menu of the results list: whether the download statistics of the focused repository are followed.
		entries.append((_("Watch download &statistics"), lambda: self._toggleWatch("stats"), ("check", stats)))
		# Translators: Check item of the context menu of the results list: whether the new releases of the focused repository are followed.
		entries.append((_("Watch new r&eleases"), lambda: self._toggleWatch("releases"), ("check", releases)))
		up, down = self._moveOptions(row)
		if up:
			# Translators: Item of the context menu of the results list that moves the focused repository up.
			entries.append((_("Move &up") + "\tCtrl+Up", lambda: self._move(-1), None))
		if down:
			# Translators: Item of the context menu of the results list that moves the focused repository down.
			entries.append((_("Move &down") + "\tCtrl+Down", lambda: self._move(1), None))
		# Translators: Item of the context menu of the results list that removes the focused repository.
		entries.append((_("Remo&ve...") + "\tDelete", self._remove, None))
		entries.append(None)
		entries.append((_("&Add..."), self._add, None))
		return entries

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

	def _clipboardRepository(self):
		"""The repository on the clipboard when it is not in the list yet, else "". It is offered when adding."""
		try:
			text = api.getClipData()
		except Exception:
			return ""
		repo = parseRepo(text[:500]) if isinstance(text, str) else None
		if repo is None or self._entryIndex(self._host.store.entries, repo) >= 0:
			return ""
		return repo

	def _add(self):
		if self._path:
			return
		value = self._clipboardRepository()
		while True:
			text = self._ask(
				# Translators: Title of the dialog that asks for a repository.
				_("Add repository"),
				# Translators: Prompt in the dialog that asks for a repository.
				_("Enter the repository as owner/name, or paste its GitHub address:"),
				value,
			)
			value = ""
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
			cells = formatRow(row, self._showChange)
			if len(self._path) == 2:
				cells += (self._sizeText(row),)
			lines.append("\t".join(cells).rstrip())
		if api.copyToClip("\n".join(lines)):
			# Translators: Spoken after the rows of the results list were copied to the clipboard.
			ui.message(_("Copied"))
		self._returnFocus()

	def _openOnGitHub(self):
		row = self._focusedRow()
		if row is not None:
			openAddress(infoLinks(self._view, row)[0])

	def _downloadRow(self, row):
		openAddress(infoLinks(self._view, row)[1])

	def _downloadFile(self):
		row = self._focusedRow()
		if row is not None:
			self._downloadRow(row)

	def _toggleWatch(self, what):
		"""Turn the following of the download statistics ("stats") or of the new releases of the focused repository on or off."""
		row = self._focusedRow()
		if row is None or self._path:
			return
		store = self._host.store
		stats, releases = store.trackOf(row.repo)
		if what == "stats":
			stats = not stats
		else:
			releases = not releases
		store.setTrack(row.repo, stats, releases)
		self._host.repositoriesChanged()
		self._view = store.buildView()
		self._render(row.key)
		self._updateStatus()
		if what == "stats":
			# Translators: Spoken after the download statistics of a repository were turned on or off in the context menu.
			ui.message(_("Watching download statistics") if stats else _("Not watching download statistics"))
		else:
			# Translators: Spoken after the new releases of a repository were turned on or off in the context menu.
			ui.message(_("Watching new releases") if releases else _("Not watching new releases"))

	def _openSettings(self):
		"""Open the settings of the add-on, in NVDA's settings window. The focus is left to that window."""
		gui.mainFrame.popupSettingsDialog(gui.settingsDialogs.NVDASettingsDialog, GithubStatMonitorSettingsPanel)

	def _showInfo(self):
		row = self._focusedRow()
		info = infoText(self._view, row, self._nameStyle, time.time()) if row is not None else None
		if info is None:
			return
		address, download = infoLinks(self._view, row)
		dialog = InfoDialog(self, info[0], info[1], address, download, infoFiles(self._view, row))
		try:
			dialog.ShowModal()
		finally:
			dialog.Destroy()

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
			_("Sor&t repositories:"), wx.Choice,
			choices=[settings.plainLabel(label) for value, label in settings.SORT_CHOICES],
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

		# Translators: Label of a choice in the settings panel.
		self.newReleaseChoice = helper.addLabeledControl(
			_("Al&ert for new releases:"), wx.Choice,
			choices=[label for value, label in settings.NEW_RELEASE_CHOICES],
		)
		self.newReleaseChoice.SetSelection(self._indexOf(settings.NEW_RELEASE_CHOICES, settings.get("newRelease")))

		# Translators: Label of a choice in the settings panel.
		self.kindChoice = helper.addLabeledControl(
			_("&Kind of releases to alert for:"), wx.Choice,
			choices=[label for value, label in settings.RELEASE_KIND_CHOICES],
		)
		self.kindChoice.SetSelection(self._indexOf(settings.RELEASE_KIND_CHOICES, settings.get("releaseKinds")))

		# Translators: Label of a check box in the settings panel. The change is shown after the downloads,
		# like 12 (+3).
		self.changeCheck = helper.addItem(wx.CheckBox(self, label=_("Show the change since last &viewed, like 12 (+3)")))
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
		conf["newRelease"] = settings.NEW_RELEASE_CHOICES[max(0, self.newReleaseChoice.GetSelection())][0]
		conf["releaseKinds"] = settings.RELEASE_KIND_CHOICES[max(0, self.kindChoice.GetSelection())][0]
		conf["showChange"] = self.changeCheck.GetValue()
		conf["markSeenOnClose"] = self.seenCheck.GetValue()
		store = settings.runtime.store
		repos = len(store.repos) if store is not None else 0
		self._checkRequestRate(conf, repos, interval)
		if settings.runtime.onChanged:
			settings.runtime.onChanged()

	def _checkRequestRate(self, conf, repos, interval):
		"""Warn when the checks would use too much of what GitHub allows, and offer an interval that fits.

		Accepting the offer changes the interval in the control and in the configuration.
		"""
		if not interval or settings.requestsPerHour(repos, interval) <= settings.SAFE_REQUESTS_PER_HOUR:
			return
		requests = int(settings.requestsPerHour(repos, interval))
		suggested = settings.suggestInterval(repos)
		if suggested is None:
			wx.MessageBox(
				# Translators: Warning shown after saving settings. {repos} is the number of repositories,
				# {interval} is the check interval such as "5 minutes", {requests} is a number of requests per hour.
				_(
					"With {repos} repositories checked every {interval}, about {requests} requests per hour "
					"would be sent. GitHub allows 60 requests per hour without signing in, so some checks "
					"may be refused. Choose a longer interval or fewer repositories."
				).format(repos=repos, interval=settings.intervalLabel(interval), requests=requests),
				# Translators: Title of a warning message.
				_("Warning"), wx.OK | wx.ICON_WARNING, self,
			)
			return
		dialog = wx.MessageDialog(
			self,
			# Translators: Question shown after saving settings when the check interval is too short for the number of
			# repositories. {repos} is the number of repositories, {interval} is the chosen interval such as "10 minutes",
			# {requests} is the number of requests per hour it would send, {suggested} is the interval offered such as
			# "15 minutes" and {suggestedRequests} is the number of requests per hour that one sends.
			_(
				"With {repos} repositories checked every {interval}, about {requests} requests per hour "
				"would be sent. GitHub allows 60 requests per hour without signing in, so some repositories "
				"would have to wait for their turn.\n\nChecking every {suggested} sends about "
				"{suggestedRequests} requests per hour, which leaves room for checks you ask for. "
				"Which do you want?"
			).format(
				repos=repos, interval=settings.intervalLabel(interval), requests=requests,
				suggested=settings.intervalLabel(suggested),
				suggestedRequests=int(settings.requestsPerHour(repos, suggested)),
			),
			# Translators: Title of a warning message.
			_("Warning"), wx.YES_NO | wx.YES_DEFAULT | wx.ICON_WARNING,
		)
		try:
			dialog.SetYesNoLabels(
				# Translators: Button of the question about a check interval that is too short: take the interval
				# offered. {interval} is such as "15 minutes". The & marks the access key.
				_("&Use {interval}").format(interval=settings.intervalLabel(suggested)),
				# Translators: Button of the question about a check interval that is too short: keep the chosen
				# interval. {interval} is such as "10 minutes". The & marks the access key.
				_("&Keep {interval}").format(interval=settings.intervalLabel(interval)),
			)
			answer = dialog.ShowModal()
		finally:
			dialog.Destroy()
		if answer == wx.ID_YES:
			conf["interval"] = suggested
			self.intervalChoice.SetSelection(settings.nearestInterval(suggested))
