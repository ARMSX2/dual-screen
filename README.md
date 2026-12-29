# ARMSX2 dual-screen games

[Browse the gallery](https://armsx2.github.io/dual-screen/) to see how PlayStation 2 games use a second display in ARMSX2 for Android.

Search by game, disc serial or program checksum. Choose **3.1** to see the discs supported in the [3.1 release](https://github.com/ARMSX2/ARMSX2/releases/tag/3.1). **After 3.1** shows the additional versions supported by the [emulator](https://github.com/ARMSX2/ARMSX2) since that release.

- Open a game to see its screenshots, regions, disc serials and program checksums. Select a screenshot to enlarge it.
- Some entries show a panel preview with sample values. In gameplay, the panel can also display artwork from your game.
- Use the arrow keys to switch scenes and Escape to close the viewer.
- Share a link using a disc serial, for example [Gran Turismo 4](https://armsx2.github.io/dual-screen/#SCUS-97328).
- On a dual-screen device, pause the game and select **Features → Second Screen**. RetroAchievements Hardcore mode disables game panels.

## Build a panel

Use the [contributor guide](panel-kit/README.md) to add a game or another disc revision to ARMSX2. The [panel kit](https://armsx2.github.io/dual-screen/#panel-kit) includes the guide, [game font examples](panel-kit/FONTS.md), and a [local MCP server](panel-kit/MCP.md) for the Android test app.

Run `bash package-kit.sh armsx2-panel-kit.zip` from the repository root to build the same download as Pages. The script reads the named files from the current commit. Update its list when adding a file to the kit.

To test the server without a device, run `uv run --no-project --python 3.12 --with mcp==1.27.1 python -B tests/test_panel_kit.py`.

## Site files

The site uses plain HTML, CSS and JavaScript. `catalog.js` records the emulator revision and the disc versions for each game. The screenshots and site media are part of the Pages deployment and stay outside Git.

Game images belong to their respective owners. [Inter](https://rsms.me/inter/) is distributed under the [SIL Open Font License](https://armsx2.github.io/dual-screen/Inter-OFL.txt).
