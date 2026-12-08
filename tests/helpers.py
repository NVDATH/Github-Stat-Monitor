# -*- coding: UTF-8 -*-
from githubStatMonitor.client import FetchResult


def asset(assetId, count, name=None):
	return {"id": assetId, "name": name or "file%d.nvda-addon" % assetId, "size": 1000, "count": count}


def release(releaseId, tag, assets, prerelease=False):
	return {
		"id": releaseId, "tag": tag, "published": "2026-01-01T00:00:00Z", "prerelease": prerelease,
		"url": "https://example.invalid/%s" % tag, "assets": assets,
	}


def okResult(releases, etag="W/\"abc\""):
	result = FetchResult("ok")
	result.releases = releases
	result.etag = etag
	return result
