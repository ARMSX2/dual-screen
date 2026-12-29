# Build a second-screen panel for ARMSX2

A panel moves a game's gauges to a second Android display. Start with one value you can change on demand, such as ammunition. Keep the game's gauge visible until you can match it on the lower screen.

You will edit C++ and Kotlin in [ARMSX2](https://github.com/ARMSX2/ARMSX2). Panels ship with the app. Keep this folder beside your checkout. It contains these instructions and an optional [Model Context Protocol (MCP) server](MCP.md) for inspecting a game during play.

**Ship code only.** Use your own disc image, PlayStation 2 firmware, and saves. Keep them, screenshots, memory captures, and extracted artwork out of Git. Load icons, maps, and [game fonts](FONTS.md) from the player's running game or mounted disc.

## Choose a disc

Search the [game library](https://armsx2.github.io/dual-screen/) by serial. Check the running program's checksum (CRC) against [GamePanels.cpp](https://github.com/ARMSX2/ARMSX2/blob/master/pcsx2/GamePanels/GamePanels.cpp). Two copies with the same title can use different addresses.

- **New region or revision**. Start with the closest existing reader. Verify each address, picture, and display switch on your disc. If everything matches, reuse the panel. If addresses differ, give the new revision its own profile and reuse the Kotlin page.
- **New game**. Pick a gauge that matters during play. Then consider a menu the player keeps opening, such as the case in Resident Evil 4. Show only information already available to the player. Keep unexplored rooms and hidden enemy values hidden.

## Install a separate test app

Use a 64-bit ARM Android device with USB debugging. One display works if you enable **Simulate secondary displays** in Android's developer options. Turn the simulation off after testing.

On your computer, install Git, a Java 17 development kit, Python 3, Rust with `rustup`, and the Android SDK. Put `sdkmanager` and the Android Debug Bridge (`adb`) on your path. Follow the [Android build job](https://github.com/ARMSX2/ARMSX2/blob/master/.github/workflows/build-all.yml) if the tool versions change.

```sh
git clone --recurse-submodules https://github.com/ARMSX2/ARMSX2.git
cd ARMSX2
git switch -c my-panel origin/master
cd platforms/android
sdkmanager "platform-tools" "platforms;android-37" "ndk;29.0.14206865" "cmake;3.31.6"
python3 app/src/main/cpp/3rdparty/shaderc/utils/git-sync-deps
rustup target add aarch64-linux-android
adb devices
```

Allow USB debugging on the device. Replace `SERIAL` below with the device ID listed by `adb devices`. Run these commands in `platforms/android` after each code change.

```sh
./gradlew :app:assembleGithubDebug \
	-Parmsx2.applicationId=com.armsx2.paneltest \
	-Parmsx2.appLabel="Panel test" \
	-Parmsx2.pineDebugger=true
adb -s SERIAL install -r app/build/outputs/apk/github/debug/*.apk
```

1. Open **Panel test**. Choose **Internal** for the app data folder. Keep your normal app's saves and memory cards separate.
2. Select your firmware and game folders. Leave Extended RAM and RetroAchievements Hardcore mode off for development.
3. Enable **Second screen** during setup or pause the game and select **Features → Second Screen**. Try a supported disc if you have one. The corner button switches between gauges and quick controls. An unsupported game shows controls.

If you use a coding assistant, give it this folder and your checkout path. A first request can be as small as this one.

> Read README.md and MCP.md. Check my disc serial and program checksum against the public source. Help me verify one changing gauge across two starts before writing a reader. Use only Panel test and keep game data local.

## Find one reliable value

Record the visible number and game state at each stop. Use the [live debugger](MCP.md) to compare the same memory range before and after one change. You can also compare your own local save states. Keep a second set of observations for checking your answer.

1. Fire one round. Find counters that fell by one. Wait without firing and discard counters that changed.
2. Reload. Distinguish the rounds in the weapon from the reserve and from the animation that counts down to the new value.
3. Change weapons, enter another level, and restart the game from boot. If the address moves, find the pointer the game uses to reach the active object.
4. Check the title, cutscenes, death, loading, and menus. A plausible number often survives after gameplay stops. Find a separate indication that the gauge belongs on screen.
5. Play through the transitions. A page can hold its last valid reading for three seconds. Watch for a frozen number or a gauge flashing back on the upper screen.

For a worked example, follow [ReadKatamari](https://github.com/ARMSX2/ARMSX2/blob/master/pcsx2/GamePanels/Katamari.cpp) on `SLUS-21008`, CRC `FA7E3081`. It checks the level state and compares three copies of the ball's size. It publishes `Diameter` in hundredths of a millimetre. [KatamariGauges.kt](https://github.com/ARMSX2/ARMSX2/blob/master/platforms/android/app/src/main/java/com/armsx2/gamepanel/KatamariGauges.kt) divides by 100 for whole millimetres. [katamari_tests.cpp](https://github.com/ARMSX2/ARMSX2/blob/master/tests/ctest/core/katamari_tests.cpp) creates the numbers in memory for a 125 mm ball.

## Connect the reader to the page

The native files are in `pcsx2/GamePanels/`. The Android files are in `platforms/android/app/src/main/java/com/armsx2/gamepanel/`. The [Android bridge](https://github.com/ARMSX2/ARMSX2/blob/master/platforms/android/app/src/main/cpp/game_panels.cpp) already passes frames and pictures between them.

1. In `<Game>.cpp`, include `GamePanels/Panel.h`. Write a `bool` reader taking `const Memory&` and `Frame&`. Check the game state, pointers, counts, and ranges before publishing values. Use [Memory::Object and Memory::Read<T>](https://github.com/ARMSX2/ARMSX2/blob/master/pcsx2/GamePanels/GuestMemory.h). A failed read can return zero, which may also mean an empty weapon. Return `false` if the values disagree. [Sample](https://github.com/ARMSX2/ARMSX2/blob/master/pcsx2/GamePanels/GamePanels.cpp) handles `Id` and `Valid`.
2. Define a `constexpr Panel` for the reader and declare it as `extern const Panel` in [Panel.h](https://github.com/ARMSX2/ARMSX2/blob/master/pcsx2/GamePanels/Panel.h). Leave its `memory` span empty until you have pictures. Keep reads bounded. File access, texture searches, and decoding do not belong on the emulator thread.
3. Append the game to `Game` in [GamePanels.h](https://github.com/ARMSX2/ARMSX2/blob/master/pcsx2/GamePanels/GamePanels.h). Add the same entry to `PanelGame` in [GamePanelNative.kt](https://github.com/ARMSX2/ARMSX2/blob/master/platforms/android/app/src/main/java/com/armsx2/gamepanel/GamePanelNative.kt) with its page constructor. Keep both orders identical. Reuse fields with matching units. Add any new `Field` before `Points` on both sides. Document the layout of lists that use the 64 `Points` slots.
4. Add the serial, program CRC, game, and panel to `PROFILES` in [GamePanels.cpp](https://github.com/ARMSX2/ARMSX2/blob/master/pcsx2/GamePanels/GamePanels.cpp). A `Game` must resolve to one panel. For a translation or mod, [Copies.cpp](https://github.com/ARMSX2/ARMSX2/blob/master/pcsx2/GamePanels/Copies.cpp) can also match the same serial by a checksum of 16 verified instructions. Keep exact matching until you can verify that signature.
5. Derive `<Game>Gauges` from [GameGauges](https://github.com/ARMSX2/ARMSX2/blob/master/platforms/android/app/src/main/java/com/armsx2/gamepanel/GameGauges.kt). Define `bar` with `BarColours`. Fill the background in `Pen.ground()` and draw readings in `Pen.draw(v: GamePanelFrame)`. For example, read `v[Field.Clip]`. Keep `draws` empty while comparing the two screens.
6. List the reader in `pcsx2/CMakeLists.txt`, `pcsx2/pcsx2.vcxproj`, and `pcsx2/pcsx2.vcxproj.filters`. List the native test in `tests/ctest/core/CMakeLists.txt`.

## Fit the lower screen

Match the game's gauge shapes, colours, and [lettering](FONTS.md). Make the most frequently checked number the largest. Keep its right edge fixed when it goes from 9 to 10. Show an empty weapon slot distinctly from a weapon with zero rounds.

The drawing area starts with a centred 1280 × 800 coordinate system. Extend the background through `left`, `top`, `right`, and `bottom`, including behind the bar. Use `at` and `tall` to fill extra height. Use `high` or `pick` when the layout needs to change.

- Check a Retroid Pocket Duo at 1280 × 960 and an Ayn Thor at 1240 × 1080. Also check a wide display.
- Aim for 80 to 200 units for the main number, 32 or more for ordinary text, and at least 100 × 100 for touch targets.
- For scene changes, set `Scene` in the reader. Use `ofScene` and `stays` to reload only the pictures that change. Use `needed` for late pictures and `changing` with `painted` for a map that fills in during play.

## Move the original gauge last

Return only the items the page can replace now from `draws(pictures: Pictures)`. If the map is missing, leave `Item.Map` out. Keep aiming marks, subtitles, prompts, and any other information the page lacks on the game screen.

Implement `Panel.switches` with [Switch](https://github.com/ARMSX2/ARMSX2/blob/master/pcsx2/GamePanels/Panel.h) records for display-only words. Validate their addresses and values every time. Use `FixedSwitches` only for fixed words the game leaves alone. If a word affects several items, include every item in its mask. Include `Item.Other` if one must stay. Add any new `Item` before `Other` in both languages and keep the mask within 32 bits.

Let `OwnDisplay::Update` and `PutBack` make and undo the change. Never change gameplay state or a value the reader relies on. If you cannot separate the gauge from a prompt or game logic, leave it visible on both screens.

## Test and submit

Write native tests with `GamePanelTestSupport.h` and `GamePanelArtTestSupport.h` in `tests/ctest/core/`. Use synthetic memory. Test valid readings, bad pointers, a wrong revision, missing pictures, and restoration. Run the `core_test` target in a desktop test build. Add page tests under `app/src/test/java/com/armsx2/gamepanel/`. From `platforms/android`, run the panel tests, including `GamePanelFrameTest` for matching field order.

```sh
./gradlew :app:testGithubDebugUnitTest --tests 'com.armsx2.gamepanel.*'
```

On the device, compare both screens at the same point in play. Switch to controls, disconnect the display, save and reload, and restart from the title. The game must regain its gauges when the panel stops replacing them. Check that a save loaded without the panel has the original display. Hardcore mode must leave the game unchanged and show no gauges on the panel.

Open a [pull request against ARMSX2](https://github.com/ARMSX2/ARMSX2/pulls) with the code and tests. List the serial, CRC, scenes checked, devices, and anything you could not verify. Leave the kit and all game data out of the change.

Reviewed against [ARMSX2 8eb38b7168](https://github.com/ARMSX2/ARMSX2/tree/8eb38b7168cc6704c63cd407e450f3fa48420a79). The debugger source uses the [GNU General Public License, version 3 or later](COPYING).
