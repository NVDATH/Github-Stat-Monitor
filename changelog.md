# Changelog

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
