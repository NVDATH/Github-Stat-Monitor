# -*- coding: UTF-8 -*-
# GitHub Stat Monitor: turns a store View into the rows of the results list.
# No NVDA imports. Text is formatted (and translated) by the dialog, not here.
#
# The results list works like folders. A path says where the list is: () is the list of repositories,
# (repoKey,) is the releases of one repository and (repoKey, releaseId) is the files of one release.

from .store import repoKey


def displayName(repo, style):
	"""Name shown for "owner/name" according to the name format setting."""
	owner, sep, name = repo.partition("/")
	if not sep or style == "ownerRepo":
		return repo
	return name


def shownName(repo, alias, style):
	"""The name the user wants to see: the alias when there is one, else the name format."""
	return alias or displayName(repo, style)


def releaseKey(repoRowKey, releaseId):
	return "%s#%d" % (repoRowKey, releaseId)


def keyOfPath(path):
	"""Key of the row that opens path, so the list can focus it again after going back."""
	if not path:
		return None
	if len(path) == 1:
		return path[0]
	return releaseKey(path[0], path[1])


class Row:
	"""One visible row. kind: "repo", "release", "asset", "error" or "pending".

	repo is the "owner/name" the row belongs to. path is where the row leads when opened, or None.
	"""

	__slots__ = (
		"kind", "key", "repo", "name", "prerelease", "count", "delta", "isNew", "errorKind",
		"errorDetail", "path", "releaseId", "assetId", "size",
	)

	def __init__(self, kind, key, repo, name, prerelease=False, count=None, delta=0, isNew=False,
			errorKind=None, errorDetail="", path=None, releaseId=None, assetId=None, size=0):
		self.kind = kind
		self.key = key
		self.repo = repo
		self.name = name
		self.prerelease = prerelease
		self.count = count
		self.delta = delta
		self.isNew = isNew
		self.errorKind = errorKind
		self.errorDetail = errorDetail
		self.path = path
		self.releaseId = releaseId
		self.assetId = assetId
		self.size = size


def resolve(view, path):
	"""(repo view, release view or None) for a path, (None, None) for the top, None if it is not valid."""
	if not path:
		return (None, None)
	repo = next((item for item in view.views if repoKey(item.name) == path[0]), None)
	if repo is None or not repo.hasData or not repo.releases:
		return None
	if len(path) == 1:
		return (repo, None)
	release = next((item for item in repo.releases if item.id == path[1]), None)
	if release is None or not release.assets:
		return None
	return (repo, release)


def levelInfo(view, path, nameStyle):
	"""What the title of the window needs: None for the top, else name, tag and total of the open level."""
	resolved = resolve(view, path)
	if not resolved or resolved[0] is None:
		return None
	repo, release = resolved
	name = shownName(repo.name, repo.alias, nameStyle)
	if release is None:
		return {"name": name, "tag": None, "total": repo.total}
	return {"name": name, "tag": release.tag, "total": release.count}


def buildRows(view, mode, onlyChanged, nameStyle, path=(), sort="manual"):
	"""Flat list of the rows of one level.

	mode is "latest" or "total". At the top, with onlyChanged, repositories that have data but did not
	change since they were last viewed are left out; repositories without data always stay, so a failure
	is visible. A path that is not valid any more gives the top level. sort is "manual", "mostFirst",
	"leastFirst" (by downloads) or "changeFirst" (by the new downloads since last viewed).
	"""
	resolved = resolve(view, path)
	if resolved is None:
		resolved = (None, None)
	repo, release = resolved
	if repo is None:
		return _repoRows(view, mode, onlyChanged, nameStyle, sort)
	rowKey = repoKey(repo.name)
	if release is None:
		return [
			Row(
				"release", releaseKey(rowKey, item.id), repo.name, item.tag, prerelease=item.prerelease,
				count=item.count, delta=item.delta, isNew=item.isNew,
				path=(rowKey, item.id) if item.assets else None, releaseId=item.id,
			)
			for item in repo.releases
		]
	return [
		Row(
			"asset", "%s#%d" % (releaseKey(rowKey, release.id), asset.id), repo.name, asset.name,
			count=asset.count, delta=asset.delta, releaseId=release.id, assetId=asset.id, size=asset.size,
		)
		for asset in release.assets
	]


def _repoRows(view, mode, onlyChanged, nameStyle, sort="manual"):
	rows = []
	for repo in view.views:
		if onlyChanged and repo.hasData and not repo.changed(mode):
			continue
		rowKey = repoKey(repo.name)
		name = shownName(repo.name, repo.alias, nameStyle)
		if not repo.hasData:
			error = repo.error or {}
			rows.append(Row(
				"error" if repo.error else "pending", rowKey, repo.name, name,
				errorKind=error.get("kind"), errorDetail=error.get("detail", ""),
			))
			continue
		if mode == "latest":
			count = repo.latest.count if repo.latest else None
			delta = repo.latest.delta if repo.latest else 0
			isNew = bool(repo.latest and repo.latest.isNew)
		else:
			count = repo.total if repo.releases else None
			delta = repo.totalDelta
			isNew = False
		rows.append(Row(
			"repo", rowKey, repo.name, name, count=count, delta=delta, isNew=isNew,
			path=(rowKey,) if repo.releases else None,
		))
	# Stable, so repositories with the same value keep their order. Those without a count come last.
	if sort in ("mostFirst", "leastFirst"):
		sign = -1 if sort == "mostFirst" else 1
		rows.sort(key=lambda row: (1, 0) if row.count is None else (0, sign * row.count))
	elif sort == "changeFirst":
		rows.sort(key=lambda row: (1, 0) if row.count is None else (0, -row.delta))
	return rows
