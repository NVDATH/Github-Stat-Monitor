# -*- coding: UTF-8 -*-
# GitHub Stat Monitor: GitHub releases client.
# Standard library only and no NVDA imports, so it can be tested without NVDA.

import json
import re
import urllib.error
import urllib.request

API_ROOT = "https://api.github.com"
USER_AGENT = "NVDA-GithubStatMonitor"
PER_PAGE = 100
MAX_PAGES = 5
TIMEOUT = 15

_OWNER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,38}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_URL_RE = re.compile(
	r"^(?:https?://)?(?:www\.)?github\.com/([^/\s]+)/([^/\s?#]+)",
	re.IGNORECASE,
)
_NEXT_RE = re.compile(r'<([^>]+)>\s*;\s*rel="next"')


def parseRepo(text):
	"""Return "owner/name" from "owner/name" or a github.com URL, or None if it is not valid."""
	text = (text or "").strip()
	match = _URL_RE.match(text)
	if match:
		owner, name = match.group(1), match.group(2)
	else:
		parts = text.strip("/").split("/")
		if len(parts) != 2:
			return None
		owner, name = parts
	if name.lower().endswith(".git"):
		name = name[:-4]
	if not _OWNER_RE.match(owner) or not _NAME_RE.match(name) or name in (".", ".."):
		return None
	return "%s/%s" % (owner, name)


class FetchResult:
	"""Outcome of one fetch.

	status: "ok", "notModified", "rateLimited" or "error".
	errorKind (when not ok): "notFound", "network", "badData", "http" or "rateLimited".
	"""

	def __init__(self, status="error"):
		self.status = status
		self.releases = []
		self.etag = None
		self.errorKind = None
		self.detail = ""
		self.rateLimit = None
		self.rateRemaining = None
		self.rateReset = None
		self.retryAfter = None
		self.truncated = False


def _toInt(value):
	try:
		return int(value)
	except (TypeError, ValueError):
		return None


def _readRate(result, headers):
	if headers is None:
		return
	result.rateLimit = _toInt(headers.get("X-RateLimit-Limit"))
	result.rateRemaining = _toInt(headers.get("X-RateLimit-Remaining"))
	result.rateReset = _toInt(headers.get("X-RateLimit-Reset"))
	result.retryAfter = _toInt(headers.get("Retry-After"))


def _nextLink(linkHeader):
	if not linkHeader:
		return None
	match = _NEXT_RE.search(linkHeader)
	if not match:
		return None
	url = match.group(1)
	# Never follow a link that leaves the GitHub API.
	return url if url.startswith(API_ROOT + "/") else None


def _simplify(item):
	"""Keep only what the add-on needs from one release. Drafts are skipped."""
	if not isinstance(item, dict) or item.get("draft"):
		return None
	try:
		releaseId = int(item["id"])
	except (KeyError, TypeError, ValueError):
		return None
	assets = []
	for asset in item.get("assets") or []:
		try:
			assets.append({
				"id": int(asset["id"]),
				"name": str(asset.get("name") or ""),
				"size": int(asset.get("size") or 0),
				"count": int(asset.get("download_count") or 0),
			})
		except (KeyError, TypeError, ValueError, AttributeError):
			continue
	return {
		"id": releaseId,
		"tag": str(item.get("tag_name") or item.get("name") or releaseId),
		"published": str(item.get("published_at") or ""),
		"prerelease": bool(item.get("prerelease")),
		"url": str(item.get("html_url") or ""),
		"assets": assets,
	}


def _failHttp(result, error):
	code = error.code
	_readRate(result, error.headers)
	if code == 304:
		result.status = "notModified"
		return
	limited = (
		code == 429
		or (code in (403, 429) and (result.rateRemaining == 0 or result.retryAfter is not None))
	)
	if limited:
		result.status = "rateLimited"
		result.errorKind = "rateLimited"
	elif code == 404:
		result.status = "error"
		result.errorKind = "notFound"
	else:
		result.status = "error"
		result.errorKind = "http"
	result.detail = str(code)


def fetchReleases(repo, etag=None, urlopen=None, timeout=TIMEOUT):
	"""Fetch the releases of "owner/name" (newest first, up to MAX_PAGES * PER_PAGE).

	One request returns both the latest release and every older one, so one request per repository
	is enough for both display modes. etag is sent as If-None-Match for the first page only.
	"""
	opener = urlopen or urllib.request.urlopen
	result = FetchResult()
	url = "%s/repos/%s/releases?per_page=%d" % (API_ROOT, repo, PER_PAGE)
	releases = []
	firstEtag = None
	pages = 0
	while url:
		headers = {
			"User-Agent": USER_AGENT,
			"Accept": "application/vnd.github+json",
			"X-GitHub-Api-Version": "2022-11-28",
		}
		if pages == 0 and etag:
			headers["If-None-Match"] = etag
		request = urllib.request.Request(url, headers=headers)
		try:
			with opener(request, timeout=timeout) as response:
				raw = response.read()
				responseHeaders = response.headers
		except urllib.error.HTTPError as error:
			_failHttp(result, error)
			return result
		except (urllib.error.URLError, OSError, ValueError) as error:
			result.status = "error"
			result.errorKind = "network"
			result.detail = str(getattr(error, "reason", error))
			return result
		_readRate(result, responseHeaders)
		try:
			data = json.loads(raw.decode("utf-8"))
		except (ValueError, UnicodeDecodeError):
			data = None
		if not isinstance(data, list):
			result.status = "error"
			result.errorKind = "badData"
			return result
		if pages == 0:
			firstEtag = responseHeaders.get("ETag")
		for item in data:
			release = _simplify(item)
			if release is not None:
				releases.append(release)
		pages += 1
		url = _nextLink(responseHeaders.get("Link"))
		if url and pages >= MAX_PAGES:
			result.truncated = True
			break
	result.status = "ok"
	result.releases = releases
	# An ETag only covers the first page, so it is useful only when there is one page.
	result.etag = firstEtag if (pages == 1 and not result.truncated) else None
	return result
