# Changelog

## 1.0.1

* The settings warn you when the background checks would use more than 48 of the 60 requests per hour that GitHub allows without signing in, and offer the shortest interval that fits the number of repositories. You can take the offer or keep your choice.
* When GitHub's limit is reached in the middle of a round of checks, the next round carries on with the repository that was not reached, so the repositories at the end of the list are no longer left behind.
* Checks stop before a request that GitHub would refuse, and background checks still wait for the reset after NVDA is restarted.
* The Info window of a release lists its files, and a file can be downloaded from the list with Enter or the Download file button. The alert for a new release opens this window.
* The progress beep of a check you ask for begins when GitHub has answered the first request, so a check refused because of the limit makes no beep before it says when to try again.

## 1.0.0

* First release of GitHub Stat Monitor.
* Checks the download counts of the GitHub releases of the repositories you add, in the background or when you ask, and tells you which ones had new downloads or a new release since you last looked.
* One window that works like folders: repositories, their releases and their files. Refresh, add, rename, sort and reorder repositories there, see more about any row in an Info window, and open its page on GitHub or start a download in your web browser.
* Choose for each repository whether to follow its download statistics, its new releases, or both, and optionally get an alert when a new release appears.

## 0.8.0

* What is followed for a repository is chosen with two check items in the context menu, "Watch download statistics" and "Watch new releases", instead of a dialog.
* "Open on GitHub" has a button and the shortcut Ctrl+O. "Download file" has a button and the shortcut Ctrl+D, and Enter on a file downloads it.
* Add... fills in the repository you copied, when the clipboard holds a repository address or owner/name that is not in the list yet.
* The list of the files of a release has a Size column.
* NVDA menu > Tools > GitHub Stat Monitor... opens the statistics window with every repository.
* The statistics window has a Settings button that opens the settings of the add-on.

## 0.7.0

* Choose for each repository what to follow, with "Watch..." in the context menu: its download statistics, its new releases, or both, which is the default. A repository whose download statistics are not followed is never listed as changed because of its downloads, and one whose new releases are not followed is never alerted for them. The checks and the requests to GitHub stay the same.
* Open the page of a repository, a release or a file on GitHub in the web browser, and start the download of a file in the browser, from the context menu or from the Info window.
* The context menu is arranged by use: what can be done with the focused item first, then refreshing, then the changes to the list, then adding, and going back at the end.

## 0.6.0

* New alerts for new releases. When a check finds a release that was not there at the previous check, the add-on can speak it, or show a dialog that asks whether to see its details. It needs no extra request to GitHub, and you choose which kinds of release count: all, stable ones only, or pre-releases only.
* The details come from the new Info window, which can also be opened for any repository, release or file with a button or the context menu.
* The list of the statistics window has a context menu: open, refresh, rename, remove and move a repository, or add one.

## 0.5.0

* The title of the statistics window is shorter. The label of the list now says whether every repository or only the changed ones are listed.
* New context menu in the list (Applications key or Shift+F10): open, refresh, rename, remove and move a repository, or add one. Inside a repository or a release it offers open, refresh and back.
* New Info window, from a button or from the context menu. For the focused repository, release or file it shows what was already fetched but not listed: the date and address of a release, the size of a file, and for a repository when it was last fetched and a list of its releases with their dates and downloads.

## 0.4.0

* The first background check is made about 30 seconds after NVDA starts, whenever the last one was.
* The order chosen in the statistics window is kept, like a choice made in the settings.
* New order "Most new downloads first", by the new downloads since you last viewed.
* After a button or the sort menu of the statistics window, the focus goes back to the list.
* The status bar says what it shows: "GitHub requests: 7 of 60 used, resets in 12 min".
* NVDA no longer reads a row twice when you open a repository or a release, go back, or refresh.

## 0.3.0

* One window for the results and the repositories: add, rename (F2), remove (Delete) and move (Ctrl+Up and Ctrl+Down) repositories where the results are.
* Only two commands are left: check now and show the results. Press the second one twice quickly to open the window even when nothing changed.
* The title says whether every repository or only the changed ones are listed, and a button switches between them.
* Sort the repositories by downloads, from a menu in the window or in the settings.
* The change since last viewed can be shown after the downloads, like 12 (+3), when turned on in the settings.
* Refresh all is only available at the top level of the window.
* NVDA no longer reads the first row twice when the window opens.

## 0.2.0

* The results window works like folders: open a repository to see its releases and a release to see its files. The title shows where you are and the totals.
* Refresh one repository (F5) or all of them (Ctrl+F5) from the results window, and see in its status bar how many GitHub requests are left.
* Repositories can be renamed and put in the order you like.
* The beep of a running check repeats about every 1.5 seconds.

## 0.1.0

* First version.
* Background checks at a chosen interval, and a command to check now with a progress beep.
* A results window that works like folders: open a repository to see its releases, and a release to see its files.
* Refresh one repository or all of them from the results window, and see in its status bar how many GitHub requests are left.
* Settings for the interval, latest or total downloads, changed-only listing, name format and announcements.
* A repository manager, also available as a command, to add, edit, rename, reorder and remove repositories.
