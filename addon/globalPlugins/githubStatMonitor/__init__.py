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
from .rows import buildRows, shownName
from .store import Store

addonHandler.initTranslation()

PROGRESS_INTERVAL = 1.5
PROGRESS_PITCH = 600
PROGRESS_LENGTH = 40
# How long, after the statistics window changed its list, a repeated focus event for the same row is dropped.
FOCUS_GUARD_SECONDS = 0.6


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
		self._manualDone = None
		self._focusGuard = None
		self._intervalSeconds = 0
		settings.registerConfig()
		self.store = Store(os.path.join(globalVars.appArgs.configPath, "githubStatMonitor.json"))
		self.store.load()
		if self.store.loadError is not None:
			log.warning("GithubStatMonitor: could not read the stored data: %r" % (self.store.loadError,))
		settings.runtime.store = self.store
		settings.runtime.onChanged = self._applySettings
		settings.runtime.openWindow = self._openWindowFromSettings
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
