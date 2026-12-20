# -*- coding: UTF-8 -*-
# GitHub Stat Monitor: configuration spec, choices and shared runtime references.

from types import SimpleNamespace

import addonHandler
import config

addonHandler.initTranslation()

SECTION = "githubStatMonitor"

CONF_SPEC = {
	# Background check interval in minutes; 0 turns background checks off.
	"interval": "integer(default=60, min=0, max=1440)",
	"mode": 'option("latest", "total", default="latest")',
	"listed": 'option("all", "changed", default="all")',
	"nameFormat": 'option("repo", "ownerRepo", default="repo")',
	"announce": 'option("off", "speech", "beep", default="off")',
	"markSeenOnClose": "boolean(default=True)",
	"showChange": "boolean(default=False)",
	"sort": 'option("manual", "mostFirst", "leastFirst", "changeFirst", default="manual")',
	# How a release that was not there at the previous check is announced, and which kinds of release count.
	"newRelease": 'option("off", "speech", "dialog", default="off")',
	"releaseKinds": 'option("all", "stable", "prerelease", default="all")',
}

INTERVAL_MINUTES = (0, 5, 10, 15, 20, 30, 45, 60, 120, 240, 360, 720, 1440)

MODE_CHOICES = (
	# Translators: A choice for which download count is shown for each repository.
	("latest", _("Latest release only")),
	# Translators: A choice for which download count is shown for each repository.
	("total", _("All releases (total)")),
)

LISTED_CHOICES = (
	# Translators: A choice for which repositories are listed in the results window.
	("all", _("All repositories")),
	# Translators: A choice for which repositories are listed in the results window.
	("changed", _("Only repositories that changed since last viewed")),
)

NAME_FORMAT_CHOICES = (
	# Translators: A choice for how a repository is named in the results list.
	("repo", _("Repository name")),
	# Translators: A choice for how a repository is named in the results list.
	("ownerRepo", _("Owner and repository name")),
)

SORT_CHOICES = (
	# Translators: A choice for the order of the repositories in the results window. The & marks the access
	# key of the item in the sort menu; each item of that menu needs a different one.
	("manual", _("&As arranged in the list")),
	# Translators: A choice for the order of the repositories in the results window. The & marks the access
	# key of the item in the sort menu; each item of that menu needs a different one.
	("mostFirst", _("&Most downloads first")),
	# Translators: A choice for the order of the repositories in the results window. The & marks the access
	# key of the item in the sort menu; each item of that menu needs a different one.
	("leastFirst", _("&Fewest downloads first")),
	# Translators: A choice for the order of the repositories in the results window: those with the most
	# new downloads since they were last viewed come first. The & marks the access key of the item in the
	# sort menu; each item of that menu needs a different one.
	("changeFirst", _("Most &new downloads first")),
)

ANNOUNCE_CHOICES = (
	# Translators: A choice for how changes found by a background check are announced.
	("off", _("Off")),
	# Translators: A choice for how changes found by a background check are announced.
	("speech", _("Speak the names of the repositories")),
	# Translators: A choice for how changes found by a background check are announced.
	("beep", _("Beep")),
)

NEW_RELEASE_CHOICES = (
	# Translators: A choice for how a new release found by a check is announced.
	("off", _("Off")),
	# Translators: A choice for how a new release found by a check is announced.
	("speech", _("Speak the repository and the release")),
	# Translators: A choice for how a new release found by a check is announced.
	("dialog", _("Show a dialog and ask whether to see the details")),
)

RELEASE_KIND_CHOICES = (
	# Translators: A choice for which kinds of new release are announced.
	("all", _("All releases")),
	# Translators: A choice for which kinds of new release are announced.
	("stable", _("Stable releases only")),
	# Translators: A choice for which kinds of new release are announced.
	("prerelease", _("Pre-releases only")),
)

# Set by the global plugin; read by the settings panel.
runtime = SimpleNamespace(store=None, onChanged=None, openWindow=None)


def registerConfig():
	config.conf.spec[SECTION] = CONF_SPEC


def get(key):
	return config.conf[SECTION][key]


def setValue(key, value):
	"""Change a setting like the settings panel does: NVDA writes it to disk as it does all its settings."""
	config.conf[SECTION][key] = value


def isWantedRelease(kinds, prerelease):
	"""Whether a release is one of the kinds the "releaseKinds" setting asks to be told about."""
	if kinds == "stable":
		return not prerelease
	if kinds == "prerelease":
		return bool(prerelease)
	return True


def plainLabel(label):
	"""A label without the marker of its access key, for a control that has none ("&&" stays one "&")."""
	return label.replace("&&", "\0").replace("&", "").replace("\0", "&")


# The most requests per hour that background checks should use. GitHub allows 60 without signing in; the rest is
# left for checks asked for by hand and for other programs on the same internet connection.
SAFE_REQUESTS_PER_HOUR = 48


def requestsPerHour(repos, minutes):
	"""How many requests per hour a check of every repository at this interval sends (0 when checks are off)."""
	return repos * 60 / minutes if minutes else 0


def suggestInterval(repos):
	"""The shortest interval of INTERVAL_MINUTES whose checks stay within SAFE_REQUESTS_PER_HOUR, or None."""
	for minutes in INTERVAL_MINUTES:
		if minutes and requestsPerHour(repos, minutes) <= SAFE_REQUESTS_PER_HOUR:
			return minutes
	return None


def intervalLabel(minutes):
	if minutes == 0:
		# Translators: A choice for the background check interval: no background checks.
		return _("Off")
	if minutes < 60:
		# Translators: A choice for the background check interval. {minutes} is a number such as 5.
		return _("{minutes} minutes").format(minutes=minutes)
	hours = minutes // 60
	if hours == 1:
		# Translators: A choice for the background check interval.
		return _("1 hour")
	# Translators: A choice for the background check interval. {hours} is a number such as 2.
	return _("{hours} hours").format(hours=hours)


def nearestInterval(minutes):
	"""Index in INTERVAL_MINUTES of the value closest to minutes (a hand-edited config may hold any number)."""
	return min(range(len(INTERVAL_MINUTES)), key=lambda index: abs(INTERVAL_MINUTES[index] - minutes))
