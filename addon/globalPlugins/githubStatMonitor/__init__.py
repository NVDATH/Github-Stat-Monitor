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
import wx
from logHandler import log

from . import settings
from .dialogs import (
	GithubStatMonitorSettingsPanel, InfoDialog, ResultsDialog, errorText, infoFiles, infoLinks, infoText,
)
from .monitor import Monitor
from .rows import Row, buildRows, shownName
from .store import Store

addonHandler.initTranslation()

PROGRESS_INTERVAL = 1.5
PROGRESS_PITCH = 600
PROGRESS_LENGTH = 40
# How long, after the statistics window changed its list, a repeated focus event for the same row is dropped.
FOCUS_GUARD_SECONDS = 0.6


class _ProgressBeeper:
	"""Beeps every couple of seconds while a manual check runs, from the moment GitHub answers the first request.

	A check that is refused because of GitHub's limit makes no beep: either no request is sent or the answer is a
	refusal. The thread only decides when; the beep itself is queued to NVDA's main thread.
	"""

	def __init__(self):
		self._stop = threading.Event()
		self._answered = threading.Event()
		self._wasAnswered = False
		self._thread = threading.Thread(target=self._run, name="GithubStatMonitorBeeper", daemon=True)

	def start(self):
		self._thread.start()

	def answered(self):
		"""GitHub answered a request without refusing it: the beeping begins."""
		self._wasAnswered = True
		self._answered.set()

	def stop(self):
		self._stop.set()
		# Wakes the thread when no answer came.
		self._answered.set()

	def _run(self):
		self._answered.wait()
		if not self._wasAnswered:
			return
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
		self._manualDone = None
		self._focusGuard = None
		self._intervalSeconds = 0
		# Releases waiting for a dialog, and whether the dialogs are being shown.
		self._pendingAlerts = []
		self._alertOpen = False
		self._menuItem = None
		settings.registerConfig()
		self.store = Store(os.path.join(globalVars.appArgs.configPath, "githubStatMonitor.json"))
		self.store.load()
		if self.store.loadError is not None:
			log.warning(
				"GithubStatMonitor: could not read the stored data: %r (copy kept as: %s)"
				% (self.store.loadError, self.store.backupPath)
			)
		settings.runtime.store = self.store
		settings.runtime.onChanged = self._applySettings
		settings.runtime.openWindow = self._openWindowFromSettings
		self.monitor = Monitor(
			self.store, lambda: self._intervalSeconds, self._onCycleDone, onError=self._onMonitorError,
			onFetched=self._onFetched,
		)
		self._applySettings()
		gui.settingsDialogs.NVDASettingsDialog.categoryClasses.append(GithubStatMonitorSettingsPanel)
		self._addToolsMenuItem()
		config.post_configProfileSwitch.register(self._applySettings)
		self.monitor.start()

	def terminate(self):
		self._terminated = True
		self._pendingAlerts = []
		try:
			config.post_configProfileSwitch.unregister(self._applySettings)
		except Exception:
			log.debugWarning("GithubStatMonitor: could not unregister the profile switch handler", exc_info=True)
		try:
			gui.settingsDialogs.NVDASettingsDialog.categoryClasses.remove(GithubStatMonitorSettingsPanel)
		except ValueError:
			pass
		self.monitor.stop()
		self._removeToolsMenuItem()
		self._stopBeeper()
		dialog = ResultsDialog.instance
		if dialog is not None:
			try:
				dialog.Close(True)
			except RuntimeError:
				ResultsDialog.instance = None
		settings.runtime.store = None
		settings.runtime.onChanged = None
		settings.runtime.openWindow = None
		try:
			self.store.save()
		except OSError:
			log.warning("GithubStatMonitor: could not save the stored data", exc_info=True)
		super().terminate()

	# Focus

	def armFocusGuard(self, handle):
		"""Used by the statistics window before it changes its list while the list has the focus.

		After such a change NVDA gets a second focus event for the row that already has the focus and reads
		it again. For a short time the first event for a row is let through and a repeat of it is dropped.
		"""
		self._focusGuard = {"handle": handle, "until": time.time() + FOCUS_GUARD_SECONDS, "last": None}

	def event_gainFocus(self, obj, nextHandler):
		guard = self._focusGuard
		if guard is not None and time.time() < guard["until"]:
			if getattr(obj, "windowHandle", None) == guard["handle"]:
				row = getattr(obj, "IAccessibleChildID", None)
				if row is not None and row == guard["last"]:
					return
				guard["last"] = row
		nextHandler()

	# Tools menu

	def _addToolsMenuItem(self):
		try:
			trayIcon = gui.mainFrame.sysTrayIcon
			# Translators: Item of the Tools menu of NVDA that opens the statistics window with every repository.
			self._menuItem = trayIcon.toolsMenu.Append(wx.ID_ANY, _("GitHub Stat &Monitor..."))
			trayIcon.Bind(wx.EVT_MENU, self._onMenuItem, self._menuItem)
		except Exception:
			self._menuItem = None
			log.warning("GithubStatMonitor: could not add the item to the Tools menu", exc_info=True)

	def _removeToolsMenuItem(self):
		if self._menuItem is None:
			return
		try:
			trayIcon = gui.mainFrame.sysTrayIcon
			trayIcon.Unbind(wx.EVT_MENU, source=self._menuItem)
			trayIcon.toolsMenu.Remove(self._menuItem)
		except Exception:
			log.debugWarning("GithubStatMonitor: could not remove the item of the Tools menu", exc_info=True)
		self._menuItem = None

	def _onMenuItem(self, evt):
		self._showResults(force=True)

	# Settings

	def _applySettings(self, *args, **kwargs):
		self._intervalSeconds = settings.get("interval") * 60
		self.monitor.reschedule()

	def _onFetched(self, fetched, manual):
		"""Runs in a worker thread after every request: the progress beep begins with the first answer that is not a refusal."""
		beeper = self._beeper
		if manual and beeper is not None and fetched.status != "rateLimited":
			beeper.answered()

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
		description=_(
			"Shows the stored download counts. Press twice quickly to open the window "
			"with every repository, also when nothing changed"
		),
	)
	def script_showResults(self, gesture):
		self._showResults(force=scriptHandler.getLastScriptRepeatCount() >= 1)

	# Manual check

	def _startManualCheck(self, openAfter, names=None, onDone=None):
		"""Check names (every repository when None). onDone(result) may take over the spoken result."""
		if not self.store.repos:
			self._sayNoRepositories()
			return False
		# Start the beeper first: a very fast check could otherwise finish before it exists.
		self._stopBeeper()
		self._openAfterCheck = openAfter
		self._manualDone = onDone
		self._beeper = _ProgressBeeper()
		self._beeper.start()
		if not self.monitor.checkNow(names):
			self._stopBeeper()
			self._openAfterCheck = False
			self._manualDone = None
			# Translators: Spoken when a check is requested while another one is still running.
			ui.message(_("A check is already running"))
			return False
		return True

	def startRefresh(self, names, onDone):
		"""Used by the results window to fetch names again; the window gets the result in onDone."""
		return self._startManualCheck(openAfter=False, names=names, onDone=onDone)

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
			onDone, self._manualDone = self._manualDone, None
			if onDone is not None and onDone(result):
				return
			if openAfter and self.store.hasAnyData():
				self._showResults()
				return
			ui.message(self._manualSummary(result))
		elif result.changed:
			self._announceBackgroundChanges(result)
		self._alertNewReleases(result)

	def problemText(self, result):
		"""What to say when a check was refused or failed for every repository, else None."""
		if result.rateLimitedUntil:
			clock = time.strftime("%H:%M", time.localtime(result.rateLimitedUntil))
			# Translators: Spoken when GitHub refused requests because of its rate limit.
			# {time} is the time of day when checks can resume, such as 14:35.
			return _("GitHub rate limit reached. Try again after {time}.").format(time=clock)
		if result.checked and result.failed == result.checked:
			name, kind, detail = result.errors[0]
			# Translators: Spoken when every repository failed to update. {reason} says why.
			return _("Check failed: {reason}").format(reason=errorText(kind, detail))
		return None

	def _manualSummary(self, result):
		problem = self.problemText(result)
		if problem:
			return problem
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
			names = ", ".join(shownName(name, self.store.aliasOf(name), style) for name in result.changed)
			# Translators: Spoken when a background check found changes. {names} lists the repositories.
			ui.message(_("Download counts changed: {names}").format(names=names))
		elif how == "beep":
			tones.beep(880, 60)
			tones.beep(1100, 60)

	# New releases

	def _releaseText(self, item):
		"""A release of an alert, like "yt-tts v1.2" or "yt-tts v1.3-beta (pre-release)"."""
		name, releaseId, tag, prerelease = item
		text = "%s %s" % (shownName(name, self.store.aliasOf(name), settings.get("nameFormat")), tag)
		if prerelease:
			text += " " + _("(pre-release)")
		return text

	def _alertNewReleases(self, result):
		"""Tell about the releases that were not there at the previous fetch, as the settings say."""
		if not result.newReleases:
			return
		how = settings.get("newRelease")
		if how == "off":
			return
		kinds = settings.get("releaseKinds")
		items = [item for item in result.newReleases if settings.isWantedRelease(kinds, item[3])]
		if not items:
			return
		if how == "speech":
			# Translators: Spoken when a check found new releases. {releases} lists them, such as "yt-tts v1.2".
			ui.message(_("New release: {releases}").format(releases=", ".join(self._releaseText(item) for item in items)))
			return
		self._pendingAlerts.extend(items)
		if not self._alertOpen:
			# Not from the stack of the check: the dialogs are modal.
			wx.CallAfter(self._showNextAlert)

	def _showNextAlert(self):
		"""Ask about the waiting releases one after the other. Releases found meanwhile join the line."""
		if self._alertOpen or self._terminated:
			return
		self._alertOpen = True
		try:
			while self._pendingAlerts and not self._terminated:
				self._askAboutRelease(self._pendingAlerts.pop(0))
		finally:
			self._alertOpen = False

	def _askAboutRelease(self, item):
		gui.mainFrame.prePopup()
		try:
			dialog = wx.MessageDialog(
				gui.mainFrame,
				# Translators: Message of the dialog about a new release. {release} is the repository and the release,
				# such as "yt-tts v1.2". The answers are Yes and No.
				_("New release: {release}\n\nShow its details?").format(release=self._releaseText(item)),
				# Translators: Title of the dialog about a new release.
				_("GitHub Stat Monitor: new release"),
				wx.YES_NO | wx.YES_DEFAULT | wx.ICON_INFORMATION,
			)
			try:
				answer = dialog.ShowModal()
			finally:
				dialog.Destroy()
		finally:
			gui.mainFrame.postPopup()
		if answer == wx.ID_YES:
			self._showReleaseInfo(item[0], item[1])

	def _showReleaseInfo(self, name, releaseId):
		row = Row("release", "", name, "", releaseId=releaseId)
		view = self.store.buildView()
		info = infoText(view, row, settings.get("nameFormat"), time.time())
		if info is None:
			# Translators: Spoken when the details of a release are asked for but the add-on does not have them any more.
			ui.message(_("The details of this release are not available"))
			return
		gui.mainFrame.prePopup()
		try:
			address, download = infoLinks(view, row)
			dialog = InfoDialog(gui.mainFrame, info[0], info[1], address, download, infoFiles(view, row))
			try:
				dialog.ShowModal()
			finally:
				dialog.Destroy()
		finally:
			gui.mainFrame.postPopup()

	# Results

	def _showResults(self, force=False):
		"""Open the window. With force it lists every repository and opens even when nothing changed."""
		dialog = ResultsDialog.instance
		if dialog is not None:
			dialog.Raise()
			dialog.list.SetFocus()
			return
		if self.store.repos and not self.store.hasAnyData():
			# Nothing to show yet: fetch first, then open the window when the check is done.
			self._startManualCheck(openAfter=True)
			return
		mode = settings.get("mode")
		style = settings.get("nameFormat")
		# Without repositories the window is where they are added.
		onlyChanged = settings.get("listed") == "changed" and not force and bool(self.store.repos)
		if onlyChanged and not buildRows(self.store.buildView(), mode, True, style):
			# Translators: Spoken when the results window is requested but no repository changed since it
			# was last viewed.
			ui.message(_("No changes since last viewed"))
			return
		gui.mainFrame.prePopup()
		try:
			dialog = self._makeWindow(gui.mainFrame, onlyChanged, False)
			ResultsDialog.instance = dialog
			dialog.Show()
		except Exception:
			ResultsDialog.instance = None
			gui.mainFrame.postPopup()
			raise

	def _makeWindow(self, parent, onlyChanged, modal):
		onSeen = self._markSeen if settings.get("markSeenOnClose") else None
		return ResultsDialog(
			parent, self, self.store.buildView(), settings.get("mode"), onlyChanged,
			settings.get("nameFormat"), settings.get("showChange"), settings.get("sort"), onSeen, modal,
		)

	def _openWindowFromSettings(self, parent):
		"""The settings panel opens the same window. It is modal, as the settings dialog is."""
		if ResultsDialog.instance is not None:
			ResultsDialog.instance.Raise()
			return
		dialog = self._makeWindow(parent, False, True)
		ResultsDialog.instance = dialog
		try:
			dialog.ShowModal()
		finally:
			ResultsDialog.instance = None
			dialog.Destroy()

	def repositoriesChanged(self):
		"""Used by the results window after it added, renamed, removed or moved a repository."""
		try:
			self.store.save()
		except OSError:
			log.warning("GithubStatMonitor: could not save the repository list", exc_info=True)
		self.monitor.reschedule()

	def _markSeen(self, snapshots):
		self.store.markSeen(snapshots)
		try:
			self.store.save()
		except OSError:
			log.warning("GithubStatMonitor: could not save the stored data", exc_info=True)
