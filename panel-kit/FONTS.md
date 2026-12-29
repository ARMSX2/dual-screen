# Use the game's lettering

Start with the number the player checks most. Compare one line on both screens at the same moment in play. Look at the baseline, spacing, outline, and shape of the digits. A larger copy of the game's own gauge usually reads better than a new design.

## Find the picture and its measurements

1. Compare your own saves from gameplay, a menu with text, and another level. Look for a texture containing several familiar characters together. A menu may use a different font.
2. If the texture moves in graphics memory, trace the upload to the copy in main memory. Check the pixel format, row stride, palette, and address across two cold starts. Use a validated pointer when the address moves.
3. For uneven letters, look for a table near the pixels or near the pointer to them. Compare a narrow letter like I, a wide W, and a digit. Check positions and advances against a word the game draws. Include spaces and any left overhang.
4. Verify the source revision with checksums. Reject mismatched pictures, palettes, or tables. Keep your working images private.

## Supply the letters at runtime

For a regular sheet, describe its pixels and palette with [Texture](https://github.com/ARMSX2/ARMSX2/blob/master/pcsx2/GamePanels/GamePanelArt.h). Use `Panel.memory` for live textures, `pictures` for fixed disc extents, or `disc` for scene-specific files on the mounted disc. Use `Place` or `Texture::find` for a location that changes. Check the layout against the comments in `GamePanelArt.h`.

For a font with a table, follow `GatherFonts` and `DrawFonts` in [RatchetClank3.cpp](https://github.com/ARMSX2/ARMSX2/blob/master/pcsx2/GamePanels/RatchetClank3.cpp). The `Drawing` gathers bounded data from the owning thread and returns false when the font is absent. The picture worker checks and decodes the copy. Build a [Letter](https://github.com/ARMSX2/ARMSX2/blob/master/pcsx2/GamePanels/Panel.h) for each glyph using its Unicode value, source rectangle, horizontal and vertical offsets, and advance (`room`).

```cpp
return PublishLetters(publish, "wide", width, height, image, letters);
```

[PublishLetters](https://github.com/ARMSX2/ARMSX2/blob/master/pcsx2/GamePanels/GamePanelArt.cpp) publishes the picture as `wide` and the metrics as `wide letters`. Those two names must match the Kotlin declaration. Ship the code that finds and decodes them. Never embed or distribute font files, pixels, palettes, glyph masks, traced outlines, or transformed copies.

## Choose the placement rule

Use [GameFont](https://github.com/ARMSX2/ARMSX2/blob/master/platforms/android/app/src/main/java/com/armsx2/gamepanel/GameFont.kt) and [Pen.label](https://github.com/ARMSX2/ARMSX2/blob/master/platforms/android/app/src/main/java/com/armsx2/gamepanel/GameGauges.kt) for new pages. Older pages may use `Sheet` or draw text one character at a time.

| How the game stores letters | Kotlin placement |
| --- | --- |
| Equal cells | `GameFont.Grid(characters, columns, width, height)` measures the ink in each cell. See [The Godfather](https://github.com/ARMSX2/ARMSX2/blob/master/platforms/android/app/src/main/java/com/armsx2/gamepanel/GodfatherGauges.kt). |
| Uneven cells in known rows | `GameFont.Rows(height, …)` uses `GameFont.Row(top, characters, …)` with a pair of horizontal edges for each character. The second edge is exclusive. |
| A table of rectangles and advances | `GameFont.Table("wide letters")` uses the metrics published with `wide`. See [Ratchet & Clank](https://github.com/ARMSX2/ARMSX2/blob/master/platforms/android/app/src/main/java/com/armsx2/gamepanel/RatchetGauges.kt). |

Measure `capital` and `base` in source pixels. The first is the height of a capital. The second is the distance down to the baseline. Define the font once. This example uses Ratchet's wide font measurements and a fixed right edge for a counter.

```kotlin
override val gameFont = GameFont(
	"wide", GameFont.Table("wide letters"),
	capital = 11f, base = 14f, gap = 1, stretch = 1.09f, steady = true,
)

override fun Pen.draw(v: GamePanelFrame) {
	label(v[Field.Clip].toString(), 1160f, at(420f), GameFont.size(96f),
		color = 0xffffffff.toInt(), align = Pen.RIGHT, width = 320f)
}
```

- `y` is the baseline. `GameFont.size(96f)` requests a capital 96 drawing units high. `steady` gives each digit the same advance.
- Pass `font =` to choose another face for a heading. Use `labelWidth` and `labelLines` for layout. With `width` set, the game letters narrow before shrinking.
- Use `GameFont.Under` for an outline or shadow. Set `coloured` when the sheet carries the final colours.
- If small glyphs blur when enlarged, try `LargerLetters` with `Rows` or `Table`. Set the font's `scale` and call `larger.of(textures)` in `pictures` as Ratchet does. Start with `blur = .8f` for hard pixels or `.5f` for smooth edges. A `Grid` requires `scale = 1`.

## Test the fallback

Start without any cached art. `label` uses Android's font for the entire string if the sheet, table, or any required glyph is missing. Check a translated label, punctuation, and the largest number that fits. Compare 9, 10, and 99999 for movement. Check both screen shapes before and after pictures arrive.

Keep the original gauge visible if the fallback cannot convey its information. A missing portrait can become a name. A missing map still needs the game's map. Test a level transition and a state load for stale pictures. See [GameFontTest.kt](https://github.com/ARMSX2/ARMSX2/blob/master/platforms/android/app/src/test/java/com/armsx2/gamepanel/GameFontTest.kt) for synthetic examples.

[Return to the panel guide](README.md)
