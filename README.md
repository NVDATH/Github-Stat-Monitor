# GitHub Stat Monitor

An NVDA add-on that keeps an eye on the download counts of GitHub releases. Add the repositories you care about, and the add-on checks them in the background and tells you which ones had new downloads or a new release since the last time you looked.

## Commands

No keyboard shortcuts are assigned by default. Assign them in NVDA menu > Preferences > Input gestures, category "GitHub Stat Monitor".

* **Checks GitHub now for the latest download counts**: fetches every repository right away. A short beep repeats while it works, and the result is spoken when it is done.
* **Shows the stored download counts**: opens the statistics window with the data fetched most recently. If nothing was fetched yet, it fetches first and then opens the window. When the settings list only the repositories that changed and none did, it says so instead. **Press it twice quickly** to open the window anyway, with every repository, for example to add or remove repositories.

## Settings

NVDA menu > Preferences > Settings > GitHub Stat Monitor.

* **Background check interval**: Off, or every 5, 10, 15, 20, 30, 45 minutes or 1, 2, 4, 6, 12, 24 hours. The first check is made about 30 seconds after NVDA starts.
* **Downloads shown**: the downloads of the latest release only, or the total of all releases.
* **Repositories listed**: all of them, or only those that changed since you last viewed the results.
* **Sort repositories**: as arranged in the list, most downloads first, fewest downloads first, or most new downloads first (the change since you last viewed).
* **Repository name format**: repository name, or owner and repository name. A name you give to a repository (see below) is used instead.
* **Announce changes found by background checks**: off, speak the names, or beep.
* **Show the change since last viewed, like 12 (+3)**: puts the new downloads after the count. Nothing is added when there are none, and a release that appeared since you last looked is marked "(New)".
* **Mark as seen when the results window closes**.
* **Manage repositories**: opens the statistics window, where repositories are managed.

## The statistics window

One list that works like folders. The title tells what is listed, for example "all repositories" or "changed only", and when the data was fetched.

* The list starts with the repositories. It shows the downloads of the latest release or the total of all releases, as chosen in the settings, and only the changed ones when so chosen.
* Press **Enter** or **Right arrow** on a repository to open it and see its releases, and on a release to see its files. **Left arrow** or **Backspace** goes back. The title of the window says where you are and the total downloads there, for example "yt-tts, total 12".
* **F5** fetches the repository of the focused row again, **Ctrl+F5** fetches all of them. The buttons "Refresh repository" and "Refresh all" do the same. Refreshing all is only possible at the top level.
* At the top level, **Add** adds a repository by `owner/name` or by its pasted address. On the focused repository, **F2** renames it, which sets the name shown instead of the name format of the settings (leave it empty to go back), **Delete** removes it after asking, and **Ctrl+Up arrow** and **Ctrl+Down arrow** move it in the list.
* The button "Show all repositories" or "Show only changed" switches what is listed, and **Sort** opens a menu for the order by downloads. The switch only applies to this window, while the order you choose is kept like the setting. Moving repositories needs every repository listed, in the order of the list. After a button or the menu, the focus goes back to the list.
* The status bar tells how many "GitHub requests" were used out of the allowed number, and when the count resets. It shows the state at the last request.
* **Copy** puts the visible rows on the clipboard as text. **Close** (or Escape) closes the window, and the repositories are then marked as seen if the settings say so.

## GitHub limits

Without signing in, GitHub allows 60 requests per hour from one internet address, and this add-on uses one request per repository for each check. With 5 repositories, a check every 5 minutes would reach the limit. The settings warn you when the chosen interval and number of repositories are likely to do that. When GitHub refuses a request, background checks pause until the time GitHub gives, and "check now" tells you when to try again.

## Data

The fetched data, the names you gave, the order and the "last viewed" counts are stored in `githubStatMonitor.json` in NVDA's configuration folder. Releases that are drafts are not visible without signing in, so they are not counted.
