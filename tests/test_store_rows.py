# -*- coding: UTF-8 -*-
import json
import os

from githubStatMonitor import rows as rowsModule
from githubStatMonitor.client import FetchResult
from githubStatMonitor.store import Store, latestOf, repoKey
from helpers import asset, okResult, release


def makeStore(tmp_path=None):
	store = Store(os.path.join(str(tmp_path), "s.json") if tmp_path else None)
	store.setRepos(["Owner/alpha", "owner/beta-for-nvda"])
	return store


def v1():
	return [release(10, "v1.0", [asset(100, 5), asset(101, 2)])]


def test_firstFetchIsBaseline():
	store = makeStore()
	assert store.applyResult("Owner/alpha", okResult(v1()), 1) is False
	view = store.buildView()
	repo = view.views[0]
	assert repo.hasData and repo.latest.count == 7 and repo.latest.delta == 0
	assert not repo.changedLatest and not repo.changedTotal
	assert not view.views[1].hasData


def test_deltaAfterMoreDownloads_andMarkSeen():
	store = makeStore()
	store.applyResult("Owner/alpha", okResult(v1()), 1)
	more = [release(10, "v1.0", [asset(100, 9), asset(101, 2)])]
	assert store.applyResult("Owner/alpha", okResult(more), 2) is True
	view = store.buildView()
	repo = view.views[0]
	assert repo.latest.delta == 4 and repo.changedLatest and repo.totalDelta == 4
	assert repo.latest.assets[0].delta == 4 and repo.latest.assets[1].delta == 0
	assert view.countChanged("latest") == 1
	store.markSeen(view.snapshots)
	assert store.buildView().views[0].latest.delta == 0
	assert store.buildView().countChanged("latest") == 0


def test_markSeenUsesSnapshotFromViewTime():
	store = makeStore()
	store.applyResult("Owner/alpha", okResult(v1()), 1)
	store.applyResult("Owner/alpha", okResult([release(10, "v1.0", [asset(100, 9), asset(101, 2)])]), 2)
	view = store.buildView()
	# More downloads arrive while the window is open.
	store.applyResult("Owner/alpha", okResult([release(10, "v1.0", [asset(100, 12), asset(101, 2)])]), 3)
	store.markSeen(view.snapshots)
	assert store.buildView().views[0].latest.delta == 3


def test_newReleaseAndModes():
	store = makeStore()
	store.applyResult("Owner/alpha", okResult(v1()), 1)
	newer = [release(11, "v1.1", [asset(110, 0)])] + v1()
	assert store.applyResult("Owner/alpha", okResult(newer), 2) is True
	repo = store.buildView().views[0]
	assert repo.latest.tag == "v1.1" and repo.latest.isNew and repo.changedLatest
	assert repo.changedTotal and repo.total == 7
	# Latest mode: an old release getting downloads does not count as a change of the latest.
	store2 = makeStore()
	two = [release(11, "v1.1", [asset(110, 1)]), release(10, "v1.0", [asset(100, 5)])]
	store2.applyResult("Owner/alpha", okResult(two), 1)
	grown = [release(11, "v1.1", [asset(110, 1)]), release(10, "v1.0", [asset(100, 8)])]
	store2.applyResult("Owner/alpha", okResult(grown), 2)
	repo2 = store2.buildView().views[0]
	assert not repo2.changedLatest and repo2.changedTotal and repo2.totalDelta == 3


def test_prereleaseNotLatestUnlessAlone():
	releases = [release(2, "v2-beta", [asset(1, 1)], prerelease=True), release(1, "v1", [asset(2, 1)])]
	assert latestOf(releases)["tag"] == "v1"
	assert latestOf(releases[:1])["tag"] == "v2-beta"
	assert latestOf([]) is None


def test_errorsAndNotModified():
	store = makeStore()
	failed = FetchResult("error")
	failed.errorKind, failed.detail = "notFound", "404"
	store.applyResult("Owner/alpha", failed, 1)
	repo = store.buildView().views[0]
	assert not repo.hasData and repo.error["kind"] == "notFound"
	store.applyResult("Owner/alpha", okResult(v1()), 2)
	store.applyResult("Owner/alpha", failed, 3)
	assert store.buildView().views[0].hasData  # stale data stays
	assert store.etag("Owner/alpha")
	assert store.applyResult("Owner/alpha", FetchResult("notModified"), 4) is False
	assert store.buildView().views[0].error is None


def test_setReposKeepsDataAndDedupes():
	store = makeStore()
	store.applyResult("Owner/alpha", okResult(v1()), 1)
	store.setRepos(["owner/ALPHA", "Owner/alpha", "x/y"])
	assert store.repos == ["owner/ALPHA", "x/y"]
	assert store.buildView().views[0].hasData
	store.setRepos(["x/y"])
	assert not store.hasAnyData()


def test_persistence(tmp_path):
	store = makeStore(tmp_path)
	store.applyResult("Owner/alpha", okResult(v1()), 1)
	store.setLastCheck(123.0)
	store.save()
	copy = Store(store._path)
	copy.load()
	assert copy.repos == store.repos and copy.lastCheck == 123.0
	assert copy.buildView().views[0].latest.count == 7
	assert not os.path.exists(store._path + ".tmp")


def test_corruptFileStartsEmpty(tmp_path):
	path = tmp_path / "s.json"
	path.write_text("{not json", encoding="utf-8")
	store = Store(str(path))
	store.load()
	assert store.repos == [] and store.loadError is not None
	path.write_text(json.dumps({"repos": ["a/b"], "data": []}), encoding="utf-8")
	store2 = Store(str(path))
	store2.load()
	assert store2.repos == [] and store2.loadError is not None


# rows

def twoRepoView():
	store = makeStore()
	releases = [release(11, "v1.1", [asset(110, 1, "a.addon"), asset(111, 2, "b.addon")]),
		release(10, "v1.0", [asset(100, 5)])]
	store.applyResult("Owner/alpha", okResult(releases), 1)
	store.applyResult("owner/beta-for-nvda", okResult(v1()), 1)
	grown = [release(11, "v1.1", [asset(110, 4, "a.addon"), asset(111, 2, "b.addon")]), releases[1]]
	store.applyResult("Owner/alpha", okResult(grown), 2)
	return store.buildView()


def test_displayName():
	assert rowsModule.displayName("o/r-for-nvda", "repo") == "r-for-nvda"
	assert rowsModule.displayName("o/r-for-nvda", "ownerRepo") == "o/r-for-nvda"
	assert rowsModule.displayName("o/r-for-nvda", "repoShort") == "r"
	assert rowsModule.displayName("o/-for-nvda", "repoShort") == "-for-nvda"


def test_rowsCollapsedAndOnlyChanged():
	view = twoRepoView()
	rows = rowsModule.buildRows(view, "latest", False, "repo", set())
	assert [r.name for r in rows] == ["alpha", "beta-for-nvda"]
	assert rows[0].count == 6 and rows[0].delta == 3 and rows[0].expandable and not rows[0].expanded
	changedOnly = rowsModule.buildRows(view, "latest", True, "repoShort", set())
	assert [r.name for r in changedOnly] == ["alpha"]
	assert rowsModule.buildRows(view, "total", True, "repo", set())[0].count == 11


def test_rowsExpandedNesting():
	view = twoRepoView()
	key = repoKey("Owner/alpha")
	rows = rowsModule.buildRows(view, "latest", True, "repo", {key})
	assert [(r.kind, r.level) for r in rows] == [("repo", 0), ("release", 1), ("release", 1)]
	assert rows[1].parentKey == key and rows[1].count == 6
	releaseKey = rows[1].key
	rows = rowsModule.buildRows(view, "latest", True, "repo", {key, releaseKey})
	assert [(r.kind, r.level) for r in rows] == [
		("repo", 0), ("release", 1), ("asset", 2), ("asset", 2), ("release", 1),
	]
	assert rows[2].name == "a.addon" and rows[2].delta == 3 and rows[2].parentKey == releaseKey


def test_rowsErrorPendingNoReleases():
	store = makeStore()
	failed = FetchResult("error")
	failed.errorKind, failed.detail = "network", "x"
	store.applyResult("Owner/alpha", failed, 1)
	store.applyResult("owner/beta-for-nvda", okResult([]), 1)
	view = store.buildView()
	rows = rowsModule.buildRows(view, "latest", True, "repo", set())
	assert [r.kind for r in rows] == ["error"]  # a repository without changes is filtered, errors stay
	rows = rowsModule.buildRows(view, "latest", False, "repo", set())
	assert rows[1].count is None and not rows[1].expandable
