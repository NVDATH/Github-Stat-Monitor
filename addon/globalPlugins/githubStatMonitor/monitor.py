# -*- coding: UTF-8 -*-
# GitHub Stat Monitor: runs checks in the background and on demand.
# No NVDA imports. The owner supplies callbacks and does the thread hopping for the UI.

import logging
import threading
import time

from . import client

_log = logging.getLogger(__name__)

# Seconds after NVDA starts until the first background check, so that NVDA is done loading first.
STARTUP_DELAY = 30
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
		# (repository, release id, tag, pre-release) of the releases that were not there at the previous fetch.
		self.newReleases = []


class Monitor:
	def __init__(self, store, getInterval, onCycleDone, onError=None, fetch=None, clock=None,
			startupDelay=STARTUP_DELAY, onFetched=None):
		"""getInterval() returns seconds (0 = background checks off); onCycleDone(result) is called
		from a worker thread after every cycle that was not aborted. onFetched(fetched, manual), when given,
		is called from the worker thread after every request, with its result."""
		self._store = store
		self._getInterval = getInterval
		self._onCycleDone = onCycleDone
		self._onError = onError or (lambda exc: _log.exception("Check failed", exc_info=exc))
		self._fetch = fetch or client.fetchReleases
		self._clock = clock or time.time
		self._startupDelay = startupDelay
		self._onFetched = onFetched
		self._cycleLock = threading.Lock()
		self._stop = threading.Event()
		self._wake = threading.Event()
		self._thread = None
		self._startedAt = 0.0
		# Not the time of the last check: one check is made shortly after start, whenever the last one was.
		self._lastRun = 0.0
		self._blockedUntil = 0.0
		# Where the next round over every repository starts: the one that a limit of GitHub stopped the previous round at.
		self._resumeAt = None
		# A limit reached before NVDA was restarted still holds until GitHub's counter resets.
		rate = store.rate
		if rate and rate["remaining"] <= 0 and rate["reset"] > self._clock():
			self._blockedUntil = float(rate["reset"])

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

	def checkNow(self, names=None):
		"""Start a check in a worker thread, of every repository or only of names.

		Returns False if one is already running.
		"""
		if not self._cycleLock.acquire(False):
			return False
		threading.Thread(
			target=self._cycle, args=(True, True, names), name="GithubStatMonitorManual", daemon=True,
		).start()
		return True

	def _nextDue(self, interval):
		"""When the next background check is due, with an interval in seconds."""
		return max(self._lastRun + interval, self._startedAt + self._startupDelay, self._blockedUntil)

	def _loop(self):
		while not self._stop.is_set():
			interval = self._getInterval()
			if not interval or interval <= 0:
				self._wake.wait()
				self._wake.clear()
				continue
			timeout = self._nextDue(interval) - self._clock()
			if timeout > 0 and self._wake.wait(timeout):
				self._wake.clear()
				continue
			if self._stop.is_set():
				break
			if self._cycle(False) is None:
				# A manual check is running; look again shortly.
				if self._wake.wait(5):
					self._wake.clear()

	def _cycle(self, manual, locked=False, names=None):
		if not locked and not self._cycleLock.acquire(False):
			return None
		result = CycleResult(manual)
		try:
			try:
				self._runCycle(result, names)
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

	def _spentUntil(self, fetched, now):
		"""The time GitHub's counter resets when the response says that no request is left until then, else 0."""
		if fetched.rateRemaining == 0 and fetched.rateReset and fetched.rateReset > now:
			return max(float(fetched.rateReset), now + RATE_LIMIT_MIN_WAIT)
		return 0

	def _runCycle(self, result, names=None):
		now = self._clock()
		if now < self._blockedUntil:
			result.rateLimitedUntil = self._blockedUntil
			return
		repos = self._store.repos
		if names is not None:
			wanted = {name.lower() for name in names}
			repos = [name for name in repos if name.lower() in wanted]
		elif self._resumeAt is not None:
			# Carry on where the previous round was stopped, so the repositories at the end of the list are not left behind.
			keys = [name.lower() for name in repos]
			if self._resumeAt in keys:
				start = keys.index(self._resumeAt)
				repos = repos[start:] + repos[:start]
		if names is None:
			self._resumeAt = None
		for position, name in enumerate(repos):
			if self._stop.is_set():
				result.aborted = True
				break
			result.checked += 1
			known = self._store.releaseIds(name)
			fetched = self._fetch(name, etag=self._store.etag(name))
			if self._onFetched is not None:
				try:
					self._onFetched(fetched, result.manual)
				except Exception as error:
					self._onError(error)
			now = self._clock()
			changed = self._store.applyResult(name, fetched, now)
			if fetched.rateRemaining is not None and fetched.rateReset:
				self._store.setRate(fetched.rateLimit, fetched.rateRemaining, fetched.rateReset, now)
			if fetched.status in ("ok", "notModified"):
				result.ok += 1
				if changed:
					result.changed.append(name)
				# Data of the repository first fetched is only the starting point. A repository removed while it was
				# being fetched has no data any more.
				if (
					fetched.status == "ok" and known is not None and self._store.trackOf(name)[1]
					and self._store.releaseIds(name) is not None
				):
					for release in fetched.releases:
						if release["id"] not in known:
							result.newReleases.append((name, release["id"], release["tag"], release["prerelease"]))
				until = self._spentUntil(fetched, now)
				if until:
					# That was the last request GitHub allows for now: the next one would be refused.
					self._blockedUntil = until
					if position + 1 < len(repos):
						if names is None:
							self._resumeAt = repos[position + 1].lower()
						result.rateLimitedUntil = until
					break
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
				if names is None:
					self._resumeAt = name.lower()
				result.rateLimitedUntil = until
				break
		if result.ok:
			self._store.setLastCheck(self._clock())
		try:
			self._store.save()
		except OSError as error:
			result.saveError = error
