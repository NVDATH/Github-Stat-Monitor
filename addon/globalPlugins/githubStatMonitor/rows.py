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
