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


# aliases and rate limit state

def test_entriesAliasesAndOrder():
	store = makeStore()
	store.setEntries([("owner/beta-for-nvda", "beta"), ("Owner/alpha", ""), ("OWNER/ALPHA", "dup")])
	assert store.entries == [("owner/beta-for-nvda", "beta"), ("Owner/alpha", "")]
	assert store.repos == ["owner/beta-for-nvda", "Owner/alpha"]
	assert store.aliasOf("OWNER/beta-for-nvda") == "beta" and store.aliasOf("Owner/alpha") == ""
	# setRepos keeps the aliases of the repositories that stay
	store.setRepos(["Owner/alpha", "owner/beta-for-nvda"])
	assert store.entries == [("Owner/alpha", ""), ("owner/beta-for-nvda", "beta")]
	assert [view.alias for view in store.buildView().views] == ["", "beta"]
	store.setEntries([("Owner/alpha", "  A  ")])
	assert store.entries == [("Owner/alpha", "A")] and store.aliasOf("owner/beta-for-nvda") == ""


def test_aliasKeepsDataWhenReordered():
	store = makeStore()
	store.applyResult("Owner/alpha", okResult(v1()), 1)
	store.setEntries([("owner/beta-for-nvda", ""), ("Owner/alpha", "first")])
	assert store.buildView().views[1].hasData


def test_rateState(tmp_path):
	store = makeStore(tmp_path)
	assert store.rate is None and store.buildView().rate is None
	store.setRate(60, 52, 5000, 100.0)
	assert store.rate == {"limit": 60, "remaining": 52, "reset": 5000, "seen": 100.0}
	store.setRate(None, 51, 5000, 101.0)
	assert store.rate["limit"] == 60 and store.buildView().rate["remaining"] == 51
	store.setEntries([("Owner/alpha", "A")])
	store.save()
	copy = Store(store._path)
	copy.load()
	assert copy.rate == store.rate and copy.entries == [("Owner/alpha", "A")]


def test_damagedRateAndAliasesAreHandled(tmp_path):
	path = tmp_path / "s.json"
	path.write_text(json.dumps({"repos": ["a/b"], "data": {}, "rate": {"limit": "x"}, "aliases": {"A/B": "ab"}}),
		encoding="utf-8")
	store = Store(str(path))
	store.load()
	assert store.loadError is None and store.rate is None and store.entries == [("a/b", "ab")]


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


def test_displayNameAndShownName():
	assert rowsModule.displayName("o/r-for-nvda", "repo") == "r-for-nvda"
	assert rowsModule.displayName("o/r-for-nvda", "ownerRepo") == "o/r-for-nvda"
	assert rowsModule.displayName("noslash", "repo") == "noslash"
	assert rowsModule.shownName("o/r", "Mine", "ownerRepo") == "Mine"
	assert rowsModule.shownName("o/r", "", "ownerRepo") == "o/r"


def test_topLevelRowsAndOnlyChanged():
	view = twoRepoView()
	rows = rowsModule.buildRows(view, "latest", False, "repo")
	assert [r.name for r in rows] == ["alpha", "beta-for-nvda"]
	assert rows[0].count == 6 and rows[0].path == (repoKey("Owner/alpha"),) and rows[0].repo == "Owner/alpha"
	changedOnly = rowsModule.buildRows(view, "latest", True, "repo")
	assert [r.name for r in changedOnly] == ["alpha"]
	assert rowsModule.buildRows(view, "total", True, "repo")[0].count == 11


def test_aliasIsUsedAsName():
	store = makeStore()
	store.setEntries([("Owner/alpha", "My alpha"), ("owner/beta-for-nvda", "")])
	store.applyResult("Owner/alpha", okResult(v1()), 1)
	rows = rowsModule.buildRows(store.buildView(), "latest", False, "ownerRepo")
	assert [r.name for r in rows] == ["My alpha", "owner/beta-for-nvda"]


def test_levelsLikeFolders():
	view = twoRepoView()
	key = repoKey("Owner/alpha")
	releases = rowsModule.buildRows(view, "latest", True, "repo", (key,))
	assert [(r.kind, r.name, r.count) for r in releases] == [("release", "v1.1", 6), ("release", "v1.0", 5)]
	assert releases[0].path == (key, 11) and releases[0].key == "%s#11" % key
	files = rowsModule.buildRows(view, "latest", True, "repo", (key, 11))
	assert [(r.kind, r.name, r.count, r.path) for r in files] == [
		("asset", "a.addon", 4, None), ("asset", "b.addon", 2, None),
	]
	assert rowsModule.keyOfPath(()) is None and rowsModule.keyOfPath((key,)) == key
	assert rowsModule.keyOfPath((key, 11)) == releases[0].key


def test_levelInfoForTheTitle():
	view = twoRepoView()
	key = repoKey("Owner/alpha")
	assert rowsModule.levelInfo(view, (), "repo") is None
	assert rowsModule.levelInfo(view, (key,), "repo") == {"name": "alpha", "tag": None, "total": 11}
	assert rowsModule.levelInfo(view, (key, 11), "ownerRepo") == {"name": "Owner/alpha", "tag": "v1.1", "total": 6}
	assert rowsModule.levelInfo(view, (key, 999), "repo") is None
	assert rowsModule.levelInfo(view, ("nobody/none",), "repo") is None


def test_invalidPathFallsBackToTop():
	view = twoRepoView()
	rows = rowsModule.buildRows(view, "latest", False, "repo", ("gone/repo", 1))
	assert [r.kind for r in rows] == ["repo", "repo"]


def test_rowsErrorPendingNoReleases():
	store = makeStore()
	failed = FetchResult("error")
	failed.errorKind, failed.detail = "network", "x"
	store.applyResult("Owner/alpha", failed, 1)
	store.applyResult("owner/beta-for-nvda", okResult([]), 1)
	view = store.buildView()
	rows = rowsModule.buildRows(view, "latest", True, "repo")
	assert [r.kind for r in rows] == ["error"]  # a repository without changes is filtered, errors stay
	rows = rowsModule.buildRows(view, "latest", False, "repo")
	assert rows[1].count is None and rows[1].path is None
	assert rowsModule.levelInfo(view, (repoKey("owner/beta-for-nvda"),), "repo") is None


def test_changeIsKeptOnTheRowsForTheInlineText():
	view = twoRepoView()
	key = repoKey("Owner/alpha")
	top = rowsModule.buildRows(view, "latest", False, "repo")
	assert (top[0].delta, top[0].isNew) == (3, False) and (top[1].delta, top[1].isNew) == (0, False)
	assert rowsModule.buildRows(view, "total", False, "repo")[0].delta == 3
	releases = rowsModule.buildRows(view, "latest", False, "repo", (key,))
	assert [(r.delta, r.isNew) for r in releases] == [(3, False), (0, False)]
	files = rowsModule.buildRows(view, "latest", False, "repo", (key, 11))
	assert [f.delta for f in files] == [3, 0]


def test_newReleaseIsMarkedNewOnTheRow():
	store = makeStore()
	store.applyResult("Owner/alpha", okResult(v1()), 1)
	store.applyResult("Owner/alpha", okResult([release(11, "v1.1", [asset(110, 2)])] + v1()), 2)
	rows = rowsModule.buildRows(store.buildView(), "latest", False, "repo")
	assert rows[0].isNew and rows[0].count == 2


def test_sortByDownloads():
	store = Store(None)
	store.setRepos(["a/low", "a/high", "a/none", "a/mid", "a/err"])
	store.applyResult("a/low", okResult([release(1, "v", [asset(1, 1)])]), 1)
	store.applyResult("a/high", okResult([release(2, "v", [asset(2, 90)])]), 1)
	store.applyResult("a/none", okResult([]), 1)
	store.applyResult("a/mid", okResult([release(3, "v", [asset(3, 30)])]), 1)
	failed = FetchResult("error")
	failed.errorKind, failed.detail = "network", ""
	store.applyResult("a/err", failed, 1)
	view = store.buildView()
	names = lambda sort: [r.name for r in rowsModule.buildRows(view, "latest", False, "ownerRepo", (), sort)]
	assert names("manual") == ["a/low", "a/high", "a/none", "a/mid", "a/err"]
	assert names("mostFirst") == ["a/high", "a/mid", "a/low", "a/none", "a/err"]
	assert names("leastFirst") == ["a/low", "a/mid", "a/high", "a/none", "a/err"]
	# By the new downloads since last viewed: the most new ones first, the same amount keeps the order.
	store.applyResult("a/low", okResult([release(1, "v", [asset(1, 4)])]), 2)
	store.applyResult("a/mid", okResult([release(3, "v", [asset(3, 31)])]), 2)
	view = store.buildView()
	assert names("changeFirst") == ["a/low", "a/mid", "a/high", "a/none", "a/err"]
	store.applyResult("a/mid", okResult([release(3, "v", [asset(3, 40)])]), 3)
	view = store.buildView()
	assert names("changeFirst") == ["a/mid", "a/low", "a/high", "a/none", "a/err"]
	# The order only applies to the repositories; the releases keep GitHub's order.
	store2 = makeStore()
	store2.applyResult("Owner/alpha", okResult([release(2, "v2", [asset(1, 1)]), release(1, "v1", [asset(2, 50)])]), 1)
	key = repoKey("Owner/alpha")
	view2 = store2.buildView()
	assert [r.name for r in rowsModule.buildRows(view2, "latest", False, "repo", (key,), "mostFirst")] == ["v2", "v1"]


def test_removedRepositoryIsNotRevivedByALateResult():
	store = makeStore()
	store.setRepos(["owner/beta-for-nvda"])
	assert store.applyResult("Owner/alpha", okResult(v1()), 1) is False
	assert not store.hasAnyData()
