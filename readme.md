# GitHub Stat Monitor

An NVDA add-on that keeps an eye on the download counts of GitHub releases. Add the repositories you care about, and the add-on checks them in the background and tells you which ones had new downloads or a new release since the last time you looked.

## Commands

No keyboard shortcuts are assigned by default. Assign them in NVDA menu > Preferences > Input gestures, category "GitHub Stat Monitor".

* **Checks GitHub now for the latest download counts**: fetches every repository right away. A short beep repeats while it works, beginning when GitHub has answered the first request, so nothing beeps when the check is refused because of the limit. The result is spoken when it is done.
* **Shows the stored download counts**: opens the statistics window with the data fetched most recently. If nothing was fetched yet, it fetches first and then opens the window. When the settings list only the repositories that changed and none did, it says so instead. **Press it twice quickly** to open the window anyway, with every repository, for example to add or remove repositories.
* **NVDA menu > Tools > GitHub Stat Monitor...** opens the statistics window with every repository, like pressing the second command twice quickly, so the window can be reached without assigning a gesture.

## Settings

NVDA menu > Preferences > Settings > GitHub Stat Monitor.

* **Background check interval**: Off, or every 5, 10, 15, 20, 30, 45 minutes or 1, 2, 4, 6, 12, 24 hours. The first check is made about 30 seconds after NVDA starts. When the interval is too short for the number of repositories, the settings tell you and offer the shortest one that fits (see GitHub limits below).
* **Downloads shown**: the downloads of the latest release only, or the total of all releases.
* **Repositories listed**: all of them, or only those that changed since you last viewed the results.
* **Sort repositories**: as arranged in the list, most downloads first, fewest downloads first, or most new downloads first (the change since you last viewed).
* **Repository name format**: repository name, or owner and repository name. A name you give to a repository (see below) is used instead.
* **Announce changes found by background checks**: off, speak the names, or beep.
* **Alert for new releases**: off, speak the repository and the release, or show a dialog that asks whether to see the details of the release, in the Info window. A release is new when it was not there at the previous check, so the first check of a repository only sets the starting point. The alerts come from the same checks and need no extra request to GitHub, so an alert comes no sooner than the next check. A repository can be left out of them with "Watch new releases" in the context menu of the statistics window.
* **Kind of releases to alert for**: all releases, stable releases only, or pre-releases only.
* **Show the change since last viewed, like 12 (+3)**: puts the new downloads after the count. Nothing is added when there are none, and a release that appeared since you last looked is marked "(New)".
* **Mark as seen when the results window closes**.
* **Manage repositories**: opens the statistics window, where repositories are managed.

## The statistics window

One list that works like folders. The title tells when the data was fetched, and the label of the list says whether every repository or only the changed ones are listed.

* The list starts with the repositories. It shows the downloads of the latest release or the total of all releases, as chosen in the settings, and only the changed ones when so chosen.
* Press **Enter** or **Right arrow** on a repository to open it and see its releases, and on a release to see its files. **Left arrow** or **Backspace** goes back. The title of the window says where you are and the total downloads there, for example "yt-tts, total 12". On a file, **Enter** downloads it in your web browser, and the list has a Size column.
* **F5** fetches the repository of the focused row again, **Ctrl+F5** fetches all of them. The buttons "Refresh repository" and "Refresh all" do the same. Refreshing all is only possible at the top level.
* At the top level, **Add** adds a repository by `owner/name` or by its pasted address; when what you copied is such a repository and it is not in the list yet, it is filled in for you. On the focused repository, **F2** renames it, which sets the name shown instead of the name format of the settings (leave it empty to go back), **Delete** removes it after asking, and **Ctrl+Up arrow** and **Ctrl+Down arrow** move it in the list.
* The **context menu** of the list (Applications key or Shift+F10) offers the actions for the focused row, the most used first: on a file download it, on a repository or a release open it; then info, open on GitHub, refresh; then the changes to the list: rename, the two watch items, move up and down, remove; then add. Items that make no sense for the row or the list are left out. Inside a repository or a release the menu ends with back.
* **Watch download statistics** and **Watch new releases**, two check items in that menu for a repository, choose what is followed for it. Both are on by default. Without the statistics, the repository is never listed as changed because of its downloads and shows no (+n). Without the new releases, it is never alerted for them and shows no (New). The data of the repository is still fetched in the same request, so this changes what you are told, not how many requests are sent.
* **Open on GitHub** (button, context menu, or **Ctrl+O**) opens the page of the focused repository, release or file in your web browser. **Download file** (button, context menu, **Ctrl+D**, or **Enter** on a file) starts the download of the focused file in the browser. The same two are buttons of the Info window. A download started this way counts in the statistics like any other.
* The **Info** button, or "Info..." in the context menu, opens a read-only window with what the add-on knows about the focused row, without sending any new request to GitHub. For a repository: its address, when it was last fetched, the number of releases, the downloads of all releases and of the latest one, and the list of its releases with their dates and downloads, which shows how regularly new ones come out. For a release: when it was published (in UTC), its address, its downloads, and the size and downloads of each file. For a file: its size, downloads and release. For a release the window also lists its files, with their downloads and sizes, and **Enter** or the **Download file** button on a file of that list starts its download in the web browser; this is also the window that the alert for a new release opens. The window has buttons to open the page on GitHub in the web browser, to start the download of a file, and to copy the text.
* The button "Show all repositories" or "Show only changed" switches what is listed, and **Sort** opens a menu for the order by downloads. The switch only applies to this window, while the order you choose is kept like the setting. Moving repositories needs every repository listed, in the order of the list. After a button or the menu, the focus goes back to the list.
* The status bar tells how many "GitHub requests" were used out of the allowed number, and when the count resets. It shows the state at the last request.
* The **Settings** button opens the settings of the add-on in NVDA's settings window. It is not there when the window was opened from those settings.
* **Copy** puts the visible rows on the clipboard as text. **Close** (or Escape) closes the window, and the repositories are then marked as seen if the settings say so.

## GitHub limits

Without signing in, GitHub allows 60 requests per hour from one internet address, and this add-on uses one request per repository for each check. What is followed for a repository, its download statistics, its new releases or both, does not change that cost. With 5 repositories, a check every 5 minutes would reach the limit, while 20 repositories checked every hour use 20 requests per hour. Other programs on the same internet connection that use GitHub without signing in share the same 60. The add-on does not use a GitHub token for now. The settings warn you when background checks would use more than 48 of the 60 requests per hour, and offer the shortest interval that fits the number of repositories; you can take it or keep your choice. If the limit is reached anyway, the add-on stops before sending a request that GitHub would refuse, and the next round of checks carries on with the repositories that were not reached, so none of them is left behind. Background checks wait until the time GitHub gives, also after NVDA was restarted, and "check now" tells you when to try again.

## Data

The fetched data, the names you gave, the order and the "last viewed" counts are stored in `githubStatMonitor.json` in NVDA's configuration folder. Releases that are drafts are not visible without signing in, so they are not counted. If this file cannot be read, for example because it was damaged, a copy of it is kept as `githubStatMonitor.json.bak` before the add-on starts again from an empty list, so the repositories can be recovered by hand.

## About this add-on

GitHub Stat Monitor is a collaboration between a person and an AI assistant. NVDA_TH has the ideas, decides how the add-on should work, and tests every version with NVDA in real use. The code, the tests and the documentation were written with the help of Claude, an AI assistant made by Anthropic, following those instructions and the results of that testing.

Problems and suggestions are welcome on the project page: https://github.com/NVDATH/github-stat-monitor
