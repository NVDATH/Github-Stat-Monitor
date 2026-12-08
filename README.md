# GitHub Stat Monitor

An NVDA add-on that keeps an eye on the download counts of GitHub releases. Add the repositories you care about, and the add-on checks them in the background and tells you which ones had new downloads or a new release since the last time you looked.

## Commands

No keyboard shortcuts are assigned by default. Assign them in NVDA menu > Preferences > Input gestures, category "GitHub Stat Monitor".

* **Checks GitHub now for the latest download counts**: fetches every repository right away. A short beep repeats about every 2 seconds while it works, and the result is spoken when it is done.
* **Shows the stored download counts**: opens the results window with the data fetched most recently. If nothing was fetched yet, it fetches first and then opens the window.
* **Shows the stored download counts of all repositories, even when only changed ones are listed**: the same window without the "changed only" filter.

## Settings

NVDA menu > Preferences > Settings > GitHub Stat Monitor.

* **Background check interval**: Off, or every 5, 10, 15, 20, 30, 45 minutes or 1, 2, 4, 6, 12, 24 hours.
* **Downloads shown**: the downloads of the latest release only, or the total of all releases.
* **Repositories listed**: all of them, or only those that changed since you last viewed the results.
* **Repository name format**: repository name, owner and repository name, or repository name without a trailing "-for-nvda".
* **Announce changes found by background checks**: off, speak the names, or beep.
* **Mark as seen when the results window closes**.
* **Manage repositories**: add, edit and remove repositories. Enter `owner/name` or paste the repository address.

## The results window

One list with the columns Name, Downloads, Change and State.

* **Change** is the difference since you last closed the results window. A release that appeared in the meantime is marked "New".
* Press **Enter** or **Right arrow** on a repository to open it and see its releases, and on a release to see its files. **Left arrow** closes a row, or moves to the row above it in the hierarchy. The State column says "expanded" or "collapsed".
* **Copy** puts the visible rows on the clipboard as text. **Close** (or Escape) closes the window.

## GitHub limits

Without signing in, GitHub allows 60 requests per hour from one internet address, and this add-on uses one request per repository for each check. With 5 repositories, a check every 5 minutes would reach the limit. The settings warn you when the chosen interval and number of repositories are likely to do that. When GitHub refuses a request, background checks pause until the time GitHub gives, and "check now" tells you when to try again.

## Data

The fetched data and the "last viewed" counts are stored in `githubStatMonitor.json` in NVDA's configuration folder. Releases that are drafts are not visible without signing in, so they are not counted.
