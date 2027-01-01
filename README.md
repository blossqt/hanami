# Hanami

The suite's launcher and installer, and the one tray icon its apps share:
Keytap, Dropshift, Grabbit, Homework Hub, Keyglow and Dockline. The name (花見) is Japanese for
cherry-blossom viewing.

## Getting started

Download [Hanami Setup for Windows](https://github.com/blossqt/hanami/releases/latest/download/Hanami-Setup.exe)
and run it. Open Hanami from the Start menu. Its window lists every suite app:
click **Install** on the ones you want. On its first start Hanami adds itself
to the Start menu.

## Hanami Drop

Open **Hanami Drop** from the paper plane on Home or the edge panel's Apps
page. You can also use the tray menu or Ctrl+K.
Use Tailscale for Windows on this PC and connect the destination to the same
personal Tailscale account. Select **Refresh** to update online and offline
devices. Select a device card or use **All devices** for a longer list.

- **Quick Drop.** Enable [Taildrop](https://tailscale.com/kb/1106/taildrop) on
  your network. Drag files onto Hanami's edge tab or open edge panel. Your
  available devices appear as icons. Check the highlighted name and address,
  then release on that icon to send immediately. Move away to cancel the drag.
  The receiving phone or computer needs Tailscale. Hanami is optional there.
- **Review before sending.** Drop local files on the launcher or Hanami Drop,
  or use **Choose files**. Check the device and files, then select **Send files**.
  Use regular files with distinct names. Folders and links are unsupported.
  The blossom opens as Taildrop reads the files. Hanami then waits for
  confirmation. If nothing moves for two minutes, Hanami stops waiting.
  Tailscale may still deliver the file after a timeout or cancellation.
  Check the receiving device before retrying or switching to LocalSend.
  On Android, open Tailscale and select a writable folder under
  **Permissions → Taildrop directory** if prompted or if delivery stalls.
  Dragging another file while a transfer is running shows the chooser again.
  Finish or cancel the current transfer before starting another.
- **LocalSend.** In the main Drop window, choose **LocalSend** instead of
  Taildrop. Open LocalSend on the receiving device with HTTPS enabled on
  port 53317. Enter its PIN if required, select **Send files**, then accept
  the request on the other device. Accept the entire selection or choose
  fewer files in Hanami. This uses [LocalSend v2](https://github.com/localsend/protocol)
  over the selected device's Tailscale address. Hanami does not scan your LAN,
  open a receiving port for files or automatically retry with a different method.
  Quick Drop at the screen edge always uses Taildrop.
- **Clipboard sync.** Run a version of Hanami with Drop on both Windows PCs.
  Select the other PC on each one. For screenshots, turn on **Include images**
  on both PCs before selecting **Start sync** on each. If either PC leaves
  images off, only plain text can sync. The two
  PCs must be able to communicate over Tailscale on TCP port 47839. Hanami
  listens only on the lower of the two Tailscale IPv4 addresses and checks the
  selected device identity. It does not change firewall rules.

Sync is off by default. Once connected, newly copied plain text up to 64 KiB
replaces the other PC's clipboard. Optional images are limited to 16,777,216
pixels and 8,192 pixels per side. File lists, earlier copies and items marked
private by apps such as Keytap are skipped. Screenshots and ordinary text can
contain passwords. Stop sync before copying sensitive information. Closing the
window leaves sync running. Choose **Stop sync** in Hanami Drop or **Stop
clipboard sync** in the tray menu, or quit Hanami to end the session.

## Installing and updating

Hanami installs each app from its newest GitHub release into a folder of its
own under `%LOCALAPPDATA%\Programs`, adds it to the Start menu, and starts it.
It doesn't need an administrator.

### Windows installers

For a standalone installation, choose **Download Setup for Windows** at the top of the
app's release notes. The installer adds a Start menu shortcut and an entry in Windows
Settings under **Apps > Installed apps**. Close any running copy before installing.
Existing Hanami users can update directly in Hanami. Setup contains the same files the
updater reads. It verifies the signed manifest before staging the download.

Every release carries a `latest.json` naming its file, size and SHA-256, signed
with that app's release key. Hanami installs a download only if all of these
hold:

- the signature matches the key Hanami carries for that app (`catalog.py`);
- the file is the size and SHA-256 the signed manifest gives;
- the program in it is the version promised;
- it starts (`--self-test`).

So a broken or tampered download never replaces a copy that works.

Hanami checks for newer releases when it starts, twice a day, and when its
window opens. When an app it installed has an update, the blossom says so and
the app's card shows **Update to …**. Updating quits the app, swaps the new
version in and starts it again. If anything fails part-way, the old version is
put back.

Updating and removing touch only the files a release put in the app's folder.
Anything else kept there stays where it is, and so does each app's own data
and settings. Apps found elsewhere, like a build in `Documents` or a copy you
pointed Hanami to, are started and quit but never changed. Grabbit and Homework
Hub keep updating themselves too.

Hanami updates itself, in the folder it runs from (Settings > Updates > **Update
Hanami by itself**, on unless turned off; or **update** at the foot of its
window). The new version is downloaded and checked as above, unpacked beside its
folder as `Hanami.new`. Once Hanami's windows and panel are closed, and never
during a game, Hanami starts the new version from there and quits. The new
version waits for it to go, copies itself into the folder, and starts there. If
a file is in use, the old version is put back and starts again instead.

## The tray

While Hanami runs, the suite's apps don't put icons of their own in the tray.
Each one's menu becomes a submenu of Hanami's cherry blossom, so the tray
holds one icon however many of them are running:

    Keytap        ▸  Locked · Unlock… · Sync now · Pop up in login boxes · …
    Dropshift     ▸  Settings… · How it works · Pause · Quit Dropshift
    Grabbit       ▸  Show Grabbit · Add link… · Exit
    Homework Hub  ▸  Open dashboard · Copy pairing token · …
    Start         ▸  the suite apps that aren't running
    Copy text from the screen   Ctrl+Alt+T
    Open Hanami
    Quit Hanami

Their news shows as cards in the corner of the screen, with the app's icon, in one
stack; a click on a card goes back to the app. Cards wait while a full-screen game
is in front. Quit Hanami (or don't start it)
and each app shows its own icon again; start Hanami later and they fold back in.

Keytap and Dropshift can also leave the tray altogether: untick **Show … in
the tray** in their settings. Opening the app again - from Start, or Hanami's
**Open** - brings up its settings, which then have Lock/Sync/Pause/Quit.

## The window

Click the blossom (or open Hanami from Start) for every suite app on one page:

- whether it's installed and running;
- **Install**, **Start** / **Open**, **Update to …**, and **Quit** for those in
  the blossom;
- under **⋯**: its release notes, **Find it on this PC…** for a copy Hanami
  doesn't know about, and **Uninstall** for one Hanami installed.

**Start Hanami when I sign in to Windows:** one sign-in entry for the whole
suite. **Start with Hanami:** whenever Hanami starts - at sign-in or opened
by hand - it starts the apps ticked there that aren't running yet, in the
background.

Behind the cards is a Somei Yoshino blossom in pixel art, up close and moving gently, with petals
falling past. It moves only while the window is the one in use and the PC is on mains power. Each app has a blossom of its own; their drawings are made by
`build\blossoms` (`python build\blossoms\pack.py hanami app\hanami\ui\blossom.bloom`, which needs
numpy; no part of an app's build).

## Copy text from the screen

Like Circle to Search on an Android phone: press **Ctrl+Alt+T** (or choose it in the tray) and
every screen stays as it is, a little darker, with a pink glow round its edge while Windows reads
the text on it. Then:

- **draw round** what you want - a circle, a scribble, a box - and the words inside are chosen;
  a stroke along a line of text chooses the words it crosses;
- or **press on a word and drag**, as in a document. A click chooses one word, a double-click its
  line, **Ctrl+A** all the text on that screen.

**Copy** (or Enter, or Ctrl+C) puts it on the clipboard and closes; **Search** looks it up on
Google. **Esc** or a right-click closes without copying.

It reads any text you can see - pictures, videos, apps that won't let you select - with Windows'
own text recognition, on this PC: nothing is sent anywhere, and nothing read is kept. Windows
reads the languages set up in Settings, Time & language; with Chinese, Japanese or Korean set up
as well as English, both are read and put together. Settings > Screen text changes the keyboard
shortcut or turns it off.

## The edge panel

A thin tab at the screen's edge: rest the pointer on it, or click it, and a pane of glass slides
out. Its pages turn with the scroll wheel, round from the last to the first, the dots along its
bottom showing which is in sight:

- **Hanami suite**: the suite's apps, a dot under those running;
- **Shortcuts**: programs, files, folders and websites, pinned in Settings > Edge panel;
- **Stats**: the processor and memory, and, with an NVIDIA graphics card, its load, memory and
  temperature (read from NVIDIA's own `nvml.dll`), once a second while the page is in sight.

Under every page, a sliders button that drops down the sound's volume and a slider for each
monitor that has DDC/CI on (set over the cable, as the monitor's own buttons would), then the sound output switch and a
button muting the microphone. Settings > Edge panel chooses its edge, its pages, the sliders, its tab, and the
shortcuts. The panel, its tab and Quick Drop hide during fullscreen video,
games and active Moonlight streams. Fullscreen video on the panel's display
keeps the tab hidden when you switch to another monitor.

**The processor's temperature** comes from **Hanami Sensors** (`sensors\`): Windows gives no
program a processor's temperature on most PCs; it takes a driver to read. Hanami Sensors is a
small Windows service that reads it through [PawnIO](https://pawnio.eu), the driver FanControl and
LibreHardwareMonitor use, with LibreHardwareMonitor's library, and lays it in shared memory that
signed-in users may read but not write. Nothing listens: no port, no pipe. Hanami asks for a
reading while the stats page is in sight, and the service stops itself after a minute unasked.

**Install** in Settings > Edge panel > CPU temperature puts it in `Program Files\Hanami Sensors`.
Windows asks for administrator permission first. Its setup checks every file against the SHA-256
built into it before copying, so nothing changed since the build gets in. It needs PawnIO and
Microsoft's .NET 10 Runtime.

## Colours

The suite is blossom pink. Every app's icon is a `#ffd1dc` tile with a deep
rose `#c2255c` mark, and every window uses the same pink for its buttons,
ticks and highlights, never Windows' accent colour, which here follows the
wallpaper.

## How the apps talk to it

Hanami listens on a named pipe, `\\.\pipe\hanami-tray-<user>`, open to this
Windows user only. Each app connects with `suitelink.py`, sending one JSON
object per line:

- its name and icon;
- its menu, as data;
- notifications.

Hanami sends back which menu item was clicked. The Qt apps use `suitetray.py`
on top, which also keeps their own tray icon for when Hanami isn't there.

These files, and the release kit, are written here and copied into each app.
`tests/check_copies.py` says whether the copies match, and `--sync` copies them
over.

| App | Its copies |
|-----|------------|
| Keytap | `app/keytap/suitelink.py`, `suitetray.py`; `build/release.py`, `release.ps1`, `ed25519.py` |
| Dropshift | `app/dropshift/suitelink.py`, `suitetray.py`; `build/release.py`, `release.ps1`, `ed25519.py` |
| Grabbit | `app/grabbit/suitelink.py`, `suitetray.py` (its own release process) |
| Homework Hub | `suitelink.py` (pystray, no Qt; its own release process) |

## Adding an app

[docs/adding-an-app.md](docs/adding-an-app.md) walks through it:

- the icon and colours;
- the build;
- joining the blossom;
- signing releases;
- the catalog entry;
- publishing.

## Building and releasing

```
powershell -ExecutionPolicy Bypass -File build\bootstrap.ps1
powershell -ExecutionPolicy Bypass -File build\build_app.ps1
$env:ISCC = (Get-Command ISCC.exe).Source
powershell -ExecutionPolicy Bypass -File build\release.ps1 --notes "What's new"
```

`build_app.ps1` also builds Hanami Sensors (`sensors\build.ps1`), which needs the .NET 10 SDK.

`release.ps1` builds, checks and zips Hanami, signs its `latest.json` with the
key in `~\.hanami\release\`, and publishes the release on GitHub. The top of
`build\release.py` describes each step. **Back up the keys** in
`~\.hanami\`, `~\.keytap\` and `~\.dropshift\`: installed copies only accept
releases signed with them.

For Hanami, Keytap, Dropshift, Keyglow, Grabbit and Dockline, use Inno Setup 6.7.
Set ISCC to the absolute path of ISCC.exe if it is not on PATH. The standard release
script builds one offline Windows installer. It checks an isolated installation
against the source files, verifies the update reader sees those same bytes, then
signs the manifest for the EXE. The local ZIP stays on the build machine. Retain
the signed manifest, signature and range index for automatic updates.

The separate windows_setup.py and publish_setup.py tools are for adding an installer
to a legacy release whose original signed download must remain available. Homework Hub
has its own single-file update protocol. Never substitute an installer for its running
application binary.

Tests, none of which show anything on screen or touch a real Hanami (they use
pipe and instance names of their own):

- `tests\test_link.py` - the pipe protocol: joining, menus, clicks, leaving, rejoining
- `tests\test_suitetray.py` - the Qt tray: folding in and out, hiding, falling back
- `tests\test_apps.py` - Keytap and Dropshift from source, folding into Hanami
- `tests\test_install.py` - checking, installing, updating and removing, against a
  stand-in GitHub on this PC with releases signed by a test key
- `tests\test_stats.py` - Hanami Sensors' shared memory, the built service run as the user
  with a made-up reading, and its setup refusing a changed file (none of it needs
  administrator rights or installs anything)
