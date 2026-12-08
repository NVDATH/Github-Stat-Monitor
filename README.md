# GitHub Stat Monitor

An NVDA add-on that keeps an eye on the download counts of GitHub releases. Add the repositories you care about, and the add-on checks them in the background and tells you which ones had new downloads or a new release since the last time you looked.

## Commands

No keyboard shortcuts are assigned by default. Assign them in NVDA menu > Preferences > Input gestures, category "GitHub Stat Monitor".

* **Checks GitHub now for the latest download counts**: fetches every repository right away. A short beep repeats about every 2 seconds while it works, and the result is spoken when it is done.
* **Shows the stored download counts**: opens the results window with the data fetched most recently. If nothing was fetched yet, it fetches first and then opens the window.
* **Shows the stored download counts of all repositories, even when only changed ones are listed**: the same window without the "changed only" filter.
* **Opens the list of repositories to add, rename, reorder and remove them**: the same list as the "Manage repositories" button of the settings.

## Settings

NVDA menu > Preferences > Settings > GitHub Stat Monitor.

* **Background check interval**: Off, or every 5, 10, 15, 20, 30, 45 minutes or 1, 2, 4, 6, 12, 24 hours.
* **Downloads shown**: the downloads of the latest release only, or the total of all releases.
* **Repositories listed**: all of them, or only those that changed since you last viewed the results.
* **Repository name format**: repository name, or owner and repository name. A name you give to a repository (see below) is used instead.
* **Announce changes found by background checks**: off, speak the names, or beep.
* **Mark as seen when the results window closes**.
* **Manage repositories**: opens the repository manager.

## Managing repositories

* **Add** and **Edit** take `owner/name` or the pasted address of the repository.
* **Rename** sets the name shown for a repository, for example to leave out a part of a long name. Leave it empty to go back to the name format of the settings.
* **Ctrl+Up arrow** and **Ctrl+Down arrow** move the focused repository in the list. The results window lists the repositories in the same order.
* Changes are applied when you press OK.

## The results window

One list that works like folders, with the columns Name and Downloads.

* The list starts with the repositories. With the downloads of the latest release or the total of all releases, as chosen in the settings, and only the changed ones when so chosen.
* Press **Enter** or **Right arrow** on a repository to open it and see its releases, and on a release to see its files. **Left arrow** or **Backspace** goes back. The title of the window says where you are and the total downloads there, for example "yt-tts, total 12".
* **F5** fetches the repository of the focused row again, **Ctrl+F5** fetches all of them. The buttons "Refresh repository" and "Refresh all" do the same.
* The status bar tells how many requests to GitHub were used and how many are left, and when the count resets. It shows the state at the last request.
* **Copy** puts the visible rows on the clipboard as text. **Close** (or Escape) closes the window, and the repositories are then marked as seen if the settings say so.

## GitHub limits

Without signing in, GitHub allows 60 requests per hour from one internet address, and this add-on uses one request per repository for each check. With 5 repositories, a check every 5 minutes would reach the limit. The settings warn you when the chosen interval and number of repositories are likely to do that. When GitHub refuses a request, background checks pause until the time GitHub gives, and "check now" tells you when to try again.

## Data

The fetched data, the names you gave and the "last viewed" counts are stored in `githubStatMonitor.json` in NVDA's configuration folder. Releases that are drafts are not visible without signing in, so they are not counted.
