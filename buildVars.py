# -*- coding: UTF-8 -*-
# buildVars.py - variables used by SCons when building the addon.

def _(x):
    return x

# Add-on information variables
addon_info = {
    # The add-on ID. It cannot change after the first release: users would stop receiving updates.
    "addon_name": "GithubStatMonitor",
    "addon_version": "0.2.0",
    # Translators: Summary for this add-on
    "addon_summary": _("GitHub Stat Monitor"),
    # Translators: Long description to be shown for this add-on on add-on information from add-ons manager
    "addon_description": _("""GitHub Stat Monitor keeps an eye on the download counts of GitHub releases. Add the repositories you care about, and the add-on checks them in the background and tells you which ones had new downloads or a new release since you last looked.

Features:
• Background checks at an interval you choose, from every 5 minutes to every 24 hours, or off. The first one is made about 30 seconds after NVDA starts.
• Two commands without default shortcuts, to assign in the Input Gestures dialog: check now (with a progress beep) and show the results. Press the second one twice quickly to open the window even when nothing changed.
• One window for the results and for the repositories. It works like folders: open a repository to see its releases and a release to see its files. The title tells what is listed and shows totals, and the status bar shows how many GitHub requests were used.
• Show the downloads of the latest release or the total of all releases, list all repositories or only those that changed since you last viewed them, sort them by downloads or by new downloads, and optionally see the change as 12 (+3).
• Refresh one repository (F5) or all of them (Ctrl+F5) without leaving the window.
• Add repositories by owner/name or by pasting their address, rename them (F2), remove them (Delete) and put them in the order you like (Ctrl+Up and Ctrl+Down)."""),
    "addon_author": "NVDA_TH <nvdainth@gmail.com>, assisted by A.I.",
    "addon_url": "https://github.com/NVDATH/github-stat-monitor",
    "addon_docFileName": "readme.html",
    "addon_minimumNVDAVersion": "2024.1",
    "addon_lastTestedNVDAVersion": "2026.3",
    "addon_updateChannel": "stable",
    # Translators: What's new text for this add-on version, shown in NVDA's Add-on Store.
    # NOTE: content between the CHANGELOG markers below is auto-replaced by
    # scripts/sync_changelog.py using the latest "## " section of changelog.md.
    # Do not edit by hand; edit changelog.md instead and re-run the sync script.
    "addon_changelog": _(
        # CHANGELOG-START
        """* First version.
* Background checks at a chosen interval, and a command to check now with a progress beep.
* A results window that works like folders: open a repository to see its releases, and a release to see its files.
* Refresh one repository or all of them from the results window, and see in its status bar how many GitHub requests are left.
* Settings for the interval, latest or total downloads, changed-only listing, name format and announcements.
* A repository manager, also available as a command, to add, edit, rename, reorder and remove repositories."""
        # CHANGELOG-END
    ),
}

pythonSources = [
    "addon/globalPlugins",
]

i18nSources = [
    "buildVars.py",
    "addon/globalPlugins/githubStatMonitor/*.py",
]

docFiles = ["readme.html"]

tests = []
excludedFiles = []
baseLanguage = "en"
markdownExtensions = []
