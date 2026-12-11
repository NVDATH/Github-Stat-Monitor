# -*- coding: UTF-8 -*-
import threading

from githubStatMonitor.client import FetchResult
from githubStatMonitor.monitor import Monitor
from githubStatMonitor.store import Store
from helpers import asset, okResult, release


class Clock:
	def __init__(self, now=1000.0):
		self.now = now

	def __call__(self):
		return self.now


def makeMonitor(fetch, repos=("a/one", "a/two"), interval=600, clock=None):
	store = Store(None)
	store.setRepos(list(repos))
	done = []
	monitor = Monitor(
		store, lambda: interval, done.append, fetch=fetch, clock=clock or Clock(), startupDelay=0,
	)
	return store, monitor, done


def fetchOk(name, etag=None):
	return okResult([release(1, "v1", [asset(1, 5)])], etag="E")


def test_cycleStoresAndReports():
	store, monitor, done = makeMonitor(fetchOk)
	result = monitor._cycle(False)
	assert (result.checked, result.ok, result.failed) == (2, 2, 0)
	assert store.hasAnyData() and store.lastCheck == 1000.0
	assert done == [result]


def test_changeIsReportedOnSecondCycle():
	counts = {"n": 5}

	def fetch(name, etag=None):
		return okResult([release(1, "v1", [asset(1, counts["n"])])])
	store, monitor, done = makeMonitor(fetch, repos=("a/one",))
	monitor._cycle(False)
	counts["n"] = 8
	result = monitor._cycle(False)
	assert result.changed == ["a/one"]


def test_etagIsSentBack():
	seen = []

	def fetch(name, etag=None):
		seen.append(etag)
		return okResult([release(1, "v1", [asset(1, 5)])], etag="E1")
	store, monitor, done = makeMonitor(fetch, repos=("a/one",))
	monitor._cycle(False)
	monitor._cycle(False)
	assert seen == [None, "E1"]


def test_failureIsCountedAndOthersStillRun():
	def fetch(name, etag=None):
		if name == "a/one":
			result = FetchResult("error")
			result.errorKind, result.detail = "network", "down"
			return result
		return fetchOk(name)
	store, monitor, done = makeMonitor(fetch)
	result = monitor._cycle(False)
	assert (result.ok, result.failed) == (1, 1)
	assert result.errors == [("a/one", "network", "down")]


def test_rateLimitStopsCycleAndBlocks():
	clock = Clock(1000.0)
	calls = []

	def fetch(name, etag=None):
		calls.append(name)
		result = FetchResult("rateLimited")
		result.errorKind = "rateLimited"
		result.rateReset = 5000
		return result
	store, monitor, done = makeMonitor(fetch, clock=clock)
	first = monitor._cycle(True)
	assert first.rateLimitedUntil == 5000 and calls == ["a/one"]
	second = monitor._cycle(True)
	assert second.rateLimitedUntil == 5000 and calls == ["a/one"]  # no new request while blocked
	clock.now = 5001
	monitor._cycle(True)
	assert len(calls) == 2


def test_rateResetInThePastStillWaits():
	clock = Clock(1000.0)

	def fetch(name, etag=None):
		result = FetchResult("rateLimited")
		result.errorKind = "rateLimited"
		result.rateReset = 10
		return result
	store, monitor, done = makeMonitor(fetch, clock=clock)
	assert monitor._cycle(True).rateLimitedUntil >= 1060


def test_checkNowRunsInThreadAndRefusesSecond():
	release_ = threading.Event()
	finished = threading.Event()

	def fetch(name, etag=None):
		release_.wait(5)
		return fetchOk(name)
	store = Store(None)
	store.setRepos(["a/one"])
	monitor = Monitor(store, lambda: 0, lambda result: finished.set(), fetch=fetch)
	assert monitor.checkNow() is True
	assert monitor.busy
	assert monitor.checkNow() is False
	release_.set()
	assert finished.wait(5)
	assert not monitor.busy


def test_stopAbortsWithoutCallback():
	store, monitor, done = makeMonitor(fetchOk)
	monitor.stop()
	result = monitor._cycle(False)
	assert result.aborted and done == []


def test_exceptionInFetchIsContained():
	errors = []

	def fetch(name, etag=None):
		raise RuntimeError("boom")
	store = Store(None)
	store.setRepos(["a/one"])
	done = []
	monitor = Monitor(store, lambda: 0, done.append, onError=errors.append, fetch=fetch)
	result = monitor._cycle(False)
	assert errors and result.failed == 1 and done == [result]
	assert not monitor.busy


def test_schedulerRunsDueCycleAndStops():
	ran = threading.Event()

	def fetch(name, etag=None):
		ran.set()
		return fetchOk(name)
	store = Store(None)
	store.setRepos(["a/one"])
	monitor = Monitor(store, lambda: 1, lambda result: None, fetch=fetch, startupDelay=0)
	# lastRun starts at 0, interval 1 s: due immediately.
	monitor.start()
	assert ran.wait(5)
	monitor.stop()
	monitor._thread.join(5)
	assert not monitor._thread.is_alive()


def test_intervalOffNeverRunsAndWakes():
	calls = []
	store = Store(None)
	store.setRepos(["a/one"])
	interval = {"v": 0}
	monitor = Monitor(
		store, lambda: interval["v"], lambda result: None,
		fetch=lambda name, etag=None: calls.append(name) or fetchOk(name), startupDelay=0,
	)
	monitor.start()
	monitor._thread.join(0.3)
	assert calls == []
	monitor.stop()
	monitor._thread.join(5)
	assert not monitor._thread.is_alive()


def test_checkOnlyTheNamedRepositories():
	calls = []

	def fetch(name, etag=None):
		calls.append(name)
		return fetchOk(name)
	store, monitor, done = makeMonitor(fetch, repos=("a/one", "a/two", "a/three"))
	result = monitor._cycle(True, False, ["A/TWO", "x/unknown"])
	assert calls == ["a/two"] and (result.checked, result.ok) == (1, 1)
	assert store.buildView().views[0].hasData is False and store.buildView().views[1].hasData


def test_rateStateIsStoredFromResponses():
	def fetch(name, etag=None):
		result = fetchOk(name)
		result.rateLimit, result.rateRemaining, result.rateReset = 60, 47, 9000
		return result
	store, monitor, done = makeMonitor(fetch, repos=("a/one",))
	assert store.rate is None
	monitor._cycle(False)
	assert store.rate == {"limit": 60, "remaining": 47, "reset": 9000, "seen": 1000.0}


def test_checkNowPassesNames():
	seen = []
	finished = threading.Event()

	def fetch(name, etag=None):
		seen.append(name)
		return fetchOk(name)
	store = Store(None)
	store.setRepos(["a/one", "a/two"])
	monitor = Monitor(store, lambda: 0, lambda result: finished.set(), fetch=fetch)
	assert monitor.checkNow(["a/two"]) is True
	assert finished.wait(5)
	assert seen == ["a/two"]


def test_firstCheckComesShortlyAfterStartWhateverTheLastCheckWas():
	clock = Clock(5000.0)
	store = Store(None)
	store.setRepos(["a/one"])
	store.setLastCheck(4990.0)  # checked ten seconds before NVDA was started again
	monitor = Monitor(store, lambda: 3600, lambda result: None, fetch=fetchOk, clock=clock)
	monitor._startedAt = 5000.0
	assert monitor._startupDelay == 30
	assert monitor._nextDue(3600) == 5030.0
	monitor._cycle(False)
	assert monitor._nextDue(3600) == 5000.0 + 3600  # after that the interval counts from the check


def test_newReleasesAreFoundByComparingWithThePreviousFetch():
	state = {"releases": [release(1, "v1", [asset(1, 5)])]}

	def fetch(name, etag=None):
		return okResult(list(state["releases"]))
	store, monitor, done = makeMonitor(fetch, repos=("a/one",))
	assert monitor._cycle(False).newReleases == []  # the first data is only the starting point
	state["releases"] = [
		release(3, "v3-beta", [asset(3, 0)], prerelease=True), release(2, "v2", [asset(2, 0)]),
		release(1, "v1", [asset(1, 5)]),
	]
	second = monitor._cycle(False)
	assert second.newReleases == [("a/one", 3, "v3-beta", True), ("a/one", 2, "v2", False)]
	assert monitor._cycle(False).newReleases == []  # told once


def test_aPrereleaseWithoutDownloadsIsStillNew():
	state = {"n": 1}

	def fetch(name, etag=None):
		releases = [release(1, "v1", [asset(1, 5)])]
		if state["n"] == 2:
			releases.insert(0, release(2, "v2-beta", [asset(2, 0)], prerelease=True))
		return okResult(releases)
	store, monitor, done = makeMonitor(fetch, repos=("a/one",))
	monitor._cycle(False)
	state["n"] = 2
	result = monitor._cycle(False)
	assert result.changed == [] and result.newReleases == [("a/one", 2, "v2-beta", True)]


def test_aRepositoryRemovedDuringTheFetchGivesNoNewRelease():
	box = []
	state = {"n": 1}

	def fetch(name, etag=None):
		if state["n"] == 2:
			box[0].setRepos([])
		return okResult([release(i, "v%d" % i, [asset(i, 1)]) for i in range(state["n"], 0, -1)])
	store, monitor, done = makeMonitor(fetch, repos=("a/one",))
	box.append(store)
	monitor._cycle(False)
	state["n"] = 2
	assert monitor._cycle(False).newReleases == []


def test_notModifiedAndFailuresGiveNoNewRelease():
	state = {"mode": "ok"}

	def fetch(name, etag=None):
		if state["mode"] == "notModified":
			return FetchResult("notModified")
		if state["mode"] == "error":
			result = FetchResult("error")
			result.errorKind = "network"
			return result
		return fetchOk(name)
	store, monitor, done = makeMonitor(fetch, repos=("a/one",))
	monitor._cycle(False)
	for mode in ("notModified", "error"):
		state["mode"] = mode
		assert monitor._cycle(False).newReleases == []


def test_noNewReleaseIsFoundForARepositoryWhoseReleasesAreNotFollowed():
	state = {"n": 1}

	def fetch(name, etag=None):
		return okResult([release(i, "v%d" % i, [asset(i, 1)]) for i in range(state["n"], 0, -1)])
	store, monitor, done = makeMonitor(fetch, repos=("a/one", "a/two"))
	store.setTrack("a/two", True, False)
	monitor._cycle(False)
	state["n"] = 2
	result = monitor._cycle(False)
	assert [item[0] for item in result.newReleases] == ["a/one"]


def test_changesAreReportedOnlyForWhatIsFollowed():
	counts = {"n": 5}

	def fetch(name, etag=None):
		return okResult([release(1, "v1", [asset(1, counts["n"])])])
	store, monitor, done = makeMonitor(fetch, repos=("a/one", "a/two"))
	store.setTrack("a/two", False, True)
	monitor._cycle(False)
	counts["n"] = 8
	assert monitor._cycle(False).changed == ["a/one"]
