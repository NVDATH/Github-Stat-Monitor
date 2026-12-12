# -*- coding: UTF-8 -*-
# GitHub Stat Monitor: stored data, the "seen" baseline and the differences shown to the user.
# No NVDA imports, so it can be tested without NVDA.

import json
import os
import shutil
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
	__slots__ = ("id", "name", "count", "delta", "size")

	def __init__(self, assetId, name, count, delta, size=0):
		self.id = assetId
		self.name = name
		self.count = count
		self.delta = delta
		self.size = size


class ReleaseView:
	__slots__ = ("id", "tag", "prerelease", "count", "delta", "isNew", "assets", "published", "url")

	def __init__(self, releaseId, tag, prerelease, count, delta, isNew, assets, published="", url=""):
		self.id = releaseId
		self.tag = tag
		self.prerelease = prerelease
		self.count = count
		self.delta = delta
		self.isNew = isNew
		self.assets = assets
		self.published = published
		self.url = url


class RepoView:
	"""One repository with counts and differences since the baseline (the last time it was viewed)."""

	def __init__(
			self, name, hasData=False, error=None, releases=None, latest=None, alias="", fetched=0,
			watchStats=True, watchReleases=True):
		self.name = name
		self.alias = alias
		self.fetched = fetched
		# What is followed for the repository: its download statistics, its new releases.
		self.watchStats = watchStats
		self.watchReleases = watchReleases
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
	def __init__(self, views, snapshots, lastCheck, rate=None):
		self.views = views
		self.snapshots = snapshots
		self.lastCheck = lastCheck
		self.rate = rate

	def countChanged(self, mode):
		return sum(1 for repo in self.views if repo.hasData and repo.changed(mode))


def _makeRepoView(name, entry, alias="", watchStats=True, watchReleases=True):
	if entry is None or entry["releases"] is None:
		return RepoView(
			name, hasData=False, error=entry["error"] if entry else None, alias=alias,
			watchStats=watchStats, watchReleases=watchReleases,
		)
	baseline = entry["baseline"] or {}
	releases = []
	for release in entry["releases"]:
		known = baseline.get(str(release["id"]))
		# What is not followed is left out of the changes shown.
		isNew = known is None and watchReleases
		known = known or {}
		assets = []
		for asset in release["assets"]:
			delta = max(0, asset["count"] - known.get(str(asset["id"]), 0)) if watchStats else 0
			assets.append(AssetView(asset["id"], asset["name"], asset["count"], delta, asset.get("size", 0)))
		releases.append(ReleaseView(
			release["id"], release["tag"], release["prerelease"],
			sum(asset.count for asset in assets), sum(asset.delta for asset in assets),
			isNew, assets, release.get("published", ""), release.get("url", ""),
		))
	latestSource = latestOf(entry["releases"])
	latest = None
	if latestSource is not None:
		latest = next(release for release in releases if release.id == latestSource["id"])
	return RepoView(
		name, hasData=True, error=entry["error"], releases=releases, latest=latest, alias=alias,
		fetched=entry.get("fetched", 0), watchStats=watchStats, watchReleases=watchReleases,
	)


def _cleanRate(rate):
	"""The stored rate limit state, or None when it is missing or damaged."""
	try:
		return {
			"limit": int(rate["limit"]), "remaining": int(rate["remaining"]),
			"reset": int(rate["reset"]), "seen": float(rate["seen"]),
		}
	except (KeyError, TypeError, ValueError):
		return None


def _cleanTrack(track):
	"""The stored watch choices as {repository key: (statistics, releases)}. Damaged entries are left out."""
	cleaned = {}
	if not isinstance(track, dict):
		return cleaned
	for key, value in track.items():
		if not isinstance(value, dict):
			continue
		stats, releases = value.get("stats", True), value.get("releases", True)
		if isinstance(stats, bool) and isinstance(releases, bool) and not (stats and releases):
			cleaned[repoKey(str(key))] = (stats, releases)
	return cleaned


class Store:
	def __init__(self, path=None):
		self._path = path
		self._lock = threading.RLock()
		self._repos = []
		self._data = {}
		self._aliases = {}
		# Only the repositories that are not followed in both ways: {repository key: (statistics, releases)}.
		self._track = {}
		self._rate = None
		self._lastCheck = 0.0
		self.loadError = None
		# Where a copy of a file that could not be read was kept, or None.
		self.backupPath = None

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
			aliases = raw.get("aliases", {})
			if not isinstance(data, dict) or not isinstance(aliases, dict):
				raise ValueError("data is not a dictionary")
			aliases = {repoKey(str(key)): str(value) for key, value in aliases.items() if value}
			rate = _cleanRate(raw.get("rate"))
			track = _cleanTrack(raw.get("track"))
		except (OSError, ValueError, AttributeError, TypeError) as error:
			self.loadError = error
			self.backupPath = self._keepCopy()
			return
		with self._lock:
			self._repos = repos
			self._data = data
			self._aliases = aliases
			self._rate = rate
			self._track = track
			self._lastCheck = lastCheck

	def _keepCopy(self):
		"""Copy a file that could not be read to <file>.bak, because the next save replaces it. Returns the path or None."""
		backup = self._path + ".bak"
		try:
			shutil.copy2(self._path, backup)
		except OSError:
			return None
		return backup

	def save(self):
		"""Write the file atomically. Raises OSError when it cannot."""
		if not self._path:
			return
		with self._lock:
			payload = {
				"version": STORE_VERSION,
				"lastCheck": self._lastCheck,
				"repos": list(self._repos),
				"aliases": dict(self._aliases),
				"track": {key: {"stats": value[0], "releases": value[1]} for key, value in self._track.items()},
				"rate": self._rate,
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

	@property
	def entries(self):
		"""[(repository, alias)] in the order shown to the user. The alias is "" when there is none."""
		with self._lock:
			return [(name, self._aliases.get(repoKey(name), "")) for name in self._repos]

	def aliasOf(self, name):
		with self._lock:
			return self._aliases.get(repoKey(name), "")

	def trackOf(self, name):
		"""(download statistics, new releases): what is followed for a repository. Both by default."""
		with self._lock:
			return self._track.get(repoKey(name), (True, True))

	def setTrack(self, name, stats, releases):
		with self._lock:
			key = repoKey(name)
			if stats and releases:
				self._track.pop(key, None)
			else:
				self._track[key] = (bool(stats), bool(releases))

	def setEntries(self, entries):
		"""Replace the list with [(repository, alias)]. Data of repositories that stay is kept, the rest is dropped."""
		with self._lock:
			seen = set()
			cleaned = []
			aliases = {}
			for name, alias in entries:
				key = repoKey(name)
				if key in seen:
					continue
				seen.add(key)
				cleaned.append(name)
				alias = (alias or "").strip()
				if alias:
					aliases[key] = alias
			self._repos = cleaned
			self._aliases = aliases
			self._track = {key: value for key, value in self._track.items() if key in seen}
			self._data = {key: value for key, value in self._data.items() if key in seen}

	def setRepos(self, names):
		"""Replace the list of repositories, keeping the alias of those that stay."""
		with self._lock:
			self.setEntries([(name, self._aliases.get(repoKey(name), "")) for name in names])

	@property
	def lastCheck(self):
		with self._lock:
			return self._lastCheck

	def setLastCheck(self, when):
		with self._lock:
			self._lastCheck = when

	@property
	def rate(self):
		"""The rate limit state seen in the last response of GitHub, or None."""
		with self._lock:
			return dict(self._rate) if self._rate else None

	def setRate(self, limit, remaining, reset, now):
		with self._lock:
			if limit is None:
				limit = self._rate["limit"] if self._rate else 60
			self._rate = {"limit": limit, "remaining": remaining, "reset": reset, "seen": now}

	def etag(self, name):
		with self._lock:
			entry = self._data.get(repoKey(name))
			return entry["etag"] if entry and entry["releases"] is not None else None

	def hasAnyData(self):
		with self._lock:
			return any(entry["releases"] is not None for entry in self._data.values())

	def releaseIds(self, name):
		"""The ids of the releases stored for a repository, or None when it has no data."""
		with self._lock:
			entry = self._data.get(repoKey(name))
			if entry is None or entry["releases"] is None:
				return None
			return {release["id"] for release in entry["releases"]}

	# Updating

	def applyResult(self, name, result, now):
		"""Store one fetch result. Returns True when a repository that already had data changed."""
		with self._lock:
			key = repoKey(name)
			if all(repoKey(repo) != key for repo in self._repos):
				# The repository was removed while it was being fetched.
				return False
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
				if before is None:
					return False
				after = signatureOf(result.releases)
				stats, releases = self._track.get(key, (True, True))
				# The id of the latest release changes with a new release, the other two are download counts.
				return bool((stats and before[1:] != after[1:]) or (releases and before[0] != after[0]))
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
				stats, releases = self._track.get(key, (True, True))
				views.append(_makeRepoView(name, entry, self._aliases.get(key, ""), stats, releases))
				if entry is not None and entry["releases"] is not None:
					snapshots[key] = snapshotOf(entry["releases"])
			return View(views, snapshots, self._lastCheck, dict(self._rate) if self._rate else None)
