# MilkDrop visualizer assets

Musika uses **Butterchurn**, a WebGL implementation of the MilkDrop visualizer,
to render MilkDrop presets inside a WebKit canvas.

- **Butterchurn** — © Jordan Berg, MIT licence:
  https://github.com/jberg/butterchurn
- **Butterchurn presets** — the four preset packs (`butterchurnPresets`,
  `butterchurnPresetsExtra`, `butterchurnPresetsExtra2`, `butterchurnPresetsMD1`)
  from https://github.com/jberg/butterchurn-presets. The presets originate from
  the MilkDrop community; individual preset authors retain their rights.
- **MilkDrop** — created by Ryan Geiss. **MilkDrop 3** by MilkDrop2077 was the
  visual reference for this integration: https://milkdrop3.com/

The JavaScript bundles are vendored so the visualizer works offline. No audio
leaves the machine; the GTK player feeds the current spectrum into the canvas.
