# -*- coding: UTF-8 -*-
# buildVars.py - variables used by SCons when building the addon.

def _(x):
    return x

# Add-on information variables
addon_info = {
    # The add-on ID. It cannot change after the first release: users would stop receiving updates.
    "addon_name": "GithubStatMonitor",
    "addon_version": "1.0.1",
    # Translators: Summary for this add-on
    "addon_summary": _("GitHub Stat Monitor"),
    # Translators: Long description to be shown for this add-on on add-on information from add-ons manager
    "addon_description": _("""GitHub Stat Monitor keeps an eye on the download counts of GitHub releases. Add the repositories you care about, and the add-on checks them in the background and tells you which ones had new downloads or a new release since you last looked.

Features:
• Background checks at an interval you choose, from every 5 minutes to every 24 hours, or off. The first one is made about 30 seconds after NVDA starts. GitHub allows 60 requests per hour without signing in, so the settings suggest an interval that fits the number of repositories, and a round of checks that reaches the limit carries on where it stopped.
• Two commands without default shortcuts, to assign in the Input Gestures dialog: check now (with a progress beep) and show the results. Press the second one twice quickly to open the window even when nothing changed. The window is also in the Tools menu of NVDA, and it has a Settings button.
• One window for the results and for the repositories. It works like folders: open a repository to see its releases and a release to see its files. The title shows when the data was fetched or the totals, the label of the list says what is listed, and the status bar shows how many GitHub requests were used.
• Show the downloads of the latest release or the total of all releases, list all repositories or only those that changed since you last viewed them, sort them by downloads or by new downloads, and optionally see the change as 12 (+3).
• Refresh one repository (F5) or all of them (Ctrl+F5) without leaving the window.
• Add repositories by owner/name or by pasting their address, rename them (F2), remove them (Delete) and put them in the order you like (Ctrl+Up and Ctrl+Down).
• The same actions, the most used first, are in the context menu of the list (Applications key or Shift+F10), with two check items to choose for each repository whether to follow its download statistics, its new releases, or both.
• An Info window for the focused repository, release or file: when a release was published and where, the size of a file, when a repository was last fetched, and the list of its releases with their dates and downloads. The Info window of a release lists its files, and a file can be downloaded from there.
• Optional alerts for new releases of your repositories, spoken or as a dialog that asks whether to see the details, for all releases, stable ones only or pre-releases only. They use the same checks, so they need no extra request to GitHub.
• Open the GitHub page of a repository, a release or a file in your web browser (Ctrl+O), and start the download of a file there (Ctrl+D, or Enter on a file), from buttons, the context menu or the Info window.
• Add fills in the repository you copied, when the clipboard holds one, and the list of files shows their sizes."""),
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
        """* The settings warn you when the background checks would use more than 48 of the 60 requests per hour that GitHub allows without signing in, and offer the shortest interval that fits the number of repositories. You can take the offer or keep your choice.
* When GitHub's limit is reached in the middle of a round of checks, the next round carries on with the repository that was not reached, so the repositories at the end of the list are no longer left behind.
* Checks stop before a request that GitHub would refuse, and background checks still wait for the reset after NVDA is restarted.
* The Info window of a release lists its files, and a file can be downloaded from the list with Enter or the Download file button. The alert for a new release opens this window.
* The progress beep of a check you ask for begins when GitHub has answered the first request, so a check refused because of the limit makes no beep before it says when to try again."""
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
