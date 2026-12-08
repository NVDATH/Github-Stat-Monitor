# -*- coding: UTF-8 -*-
import io
import json
import urllib.error

from githubStatMonitor import client


class FakeResponse:
	def __init__(self, body, headers=None):
		self._body = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
		self.headers = headers or {}

	def read(self):
		return self._body

	def __enter__(self):
		return self

	def __exit__(self, *args):
		return False


def rawRelease(releaseId, tag, counts, **extra):
	data = {
		"id": releaseId, "tag_name": tag, "draft": False, "prerelease": False,
		"published_at": "2026-01-01T00:00:00Z", "html_url": "https://github.com/x/y/releases/tag/" + tag,
		"assets": [
			{"id": releaseId * 10 + index, "name": "f%d" % index, "size": 5, "download_count": count}
			for index, count in enumerate(counts)
		],
	}
	data.update(extra)
	return data


def opener(*responses):
	queue = list(responses)
	calls = []

	def urlopen(request, timeout=None):
		calls.append(request)
		item = queue.pop(0)
		if isinstance(item, Exception):
			raise item
		return item
	urlopen.calls = calls
	return urlopen


def httpError(code, headers=None):
	return urllib.error.HTTPError("u", code, "msg", headers or {}, io.BytesIO(b""))


def test_parseRepo():
	assert client.parseRepo("NVDATH/yt-tts") == "NVDATH/yt-tts"
	assert client.parseRepo("  https://github.com/NVDATH/yt-tts/releases/tag/v1 ") == "NVDATH/yt-tts"
	assert client.parseRepo("github.com/a/b.git") == "a/b"
	assert client.parseRepo("a/b/c") is None
	assert client.parseRepo("nope") is None
	assert client.parseRepo("a b/c") is None
	assert client.parseRepo("") is None
	assert client.parseRepo(None) is None
	assert client.parseRepo("owner/..") is None


def test_okParsesAndSkipsDrafts():
	body = [rawRelease(2, "v2", [3, 4]), rawRelease(1, "v1", [1], draft=True), rawRelease(0, "v0", [])]
	result = client.fetchReleases("a/b", urlopen=opener(FakeResponse(body, {"ETag": "W/\"1\""})))
	assert result.status == "ok"
	assert [r["tag"] for r in result.releases] == ["v2", "v0"]
	assert [a["count"] for a in result.releases[0]["assets"]] == [3, 4]
	assert result.etag == "W/\"1\""


def test_sendsEtagAndHandles304():
	urlopen = opener(httpError(304, {"X-RateLimit-Limit": "60", "X-RateLimit-Remaining": "50"}))
	result = client.fetchReleases("a/b", etag="W/\"1\"", urlopen=urlopen)
	assert result.status == "notModified"
	assert (result.rateLimit, result.rateRemaining) == (60, 50)
	assert urlopen.calls[0].get_header("If-none-match") == "W/\"1\""
	assert urlopen.calls[0].get_header("User-agent")


def test_notFoundAndHttp():
	assert client.fetchReleases("a/b", urlopen=opener(httpError(404))).errorKind == "notFound"
	result = client.fetchReleases("a/b", urlopen=opener(httpError(500)))
	assert (result.status, result.errorKind, result.detail) == ("error", "http", "500")


def test_rateLimit():
	result = client.fetchReleases(
		"a/b", urlopen=opener(httpError(403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1800000000"})),
	)
	assert result.status == "rateLimited"
	assert result.rateReset == 1800000000
	assert client.fetchReleases("a/b", urlopen=opener(httpError(429))).status == "rateLimited"
	secondary = client.fetchReleases("a/b", urlopen=opener(httpError(403, {"Retry-After": "60"})))
	assert secondary.status == "rateLimited" and secondary.retryAfter == 60
	plain403 = client.fetchReleases("a/b", urlopen=opener(httpError(403, {"X-RateLimit-Remaining": "10"})))
	assert plain403.status == "error"


def test_networkAndBadData():
	result = client.fetchReleases("a/b", urlopen=opener(urllib.error.URLError("no route")))
	assert (result.status, result.errorKind) == ("error", "network")
	assert client.fetchReleases("a/b", urlopen=opener(OSError("timed out"))).errorKind == "network"
	assert client.fetchReleases("a/b", urlopen=opener(FakeResponse(b"<html>"))).errorKind == "badData"
	assert client.fetchReleases("a/b", urlopen=opener(FakeResponse({"message": "x"}))).errorKind == "badData"


def test_paginationAndEtag():
	link = '<https://api.github.com/repositories/1/releases?page=2>; rel="next"'
	first = FakeResponse([rawRelease(2, "v2", [1])], {"Link": link, "ETag": "E1"})
	second = FakeResponse([rawRelease(1, "v1", [1])], {"ETag": "E2"})
	urlopen = opener(first, second)
	result = client.fetchReleases("a/b", etag="old", urlopen=urlopen)
	assert [r["tag"] for r in result.releases] == ["v2", "v1"]
	assert result.etag is None  # multi-page: the ETag would not cover page 2
	assert urlopen.calls[1].get_header("If-none-match") is None


def test_foreignNextLinkIsNotFollowed():
	link = '<https://evil.example/releases?page=2>; rel="next"'
	urlopen = opener(FakeResponse([rawRelease(1, "v1", [1])], {"Link": link}))
	result = client.fetchReleases("a/b", urlopen=urlopen)
	assert len(urlopen.calls) == 1 and result.status == "ok"


def test_pageCap():
	link = '<https://api.github.com/x?page=9>; rel="next"'
	responses = [FakeResponse([rawRelease(i, "v%d" % i, [1])], {"Link": link}) for i in range(1, 10)]
	urlopen = opener(*responses)
	result = client.fetchReleases("a/b", urlopen=urlopen)
	assert len(urlopen.calls) == client.MAX_PAGES
	assert result.truncated and result.etag is None
