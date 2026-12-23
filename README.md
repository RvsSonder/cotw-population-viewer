# COTW Population Viewer

**Made by RvsSonder**

A small, unofficial Windows desktop app for viewing population data from *theHunter: Call of the Wild*. It shows reserve totals, species, sex, estimated fur type, weight, trophy score, group, rare furs, and predicted diamond markers.

## Download and run

Download the latest Windows ZIP from the project's **Releases** page, extract it, and open `COTW Population Viewer.exe`. On first run, the app looks for COTW saves in the usual Documents locations. If needed, use **Choose save folder…** and select the folder containing `animal_population_*` files.

The app reads population files locally and does not upload or modify game saves. Keep your personal save files private; do not include them in bug reports or uploads.

## Build from source

Install Python 3.10 or newer, then run `build_windows.bat`. It installs PyInstaller and creates a Windows build under `dist`. Build on Windows to create the Windows app.

## Notes

- This is a community-made project and is not affiliated with or endorsed by Expansive Worlds or Avalanche Studios.
- Fur types are reconstructed from `VisualVariationSeed`; they are not stored directly in population files. Some species may show “Unknown” where a fur lookup is unavailable. Fur tables are based on the public [Waypoint project](https://github.com/hakkitoudouble/waypoint).
- Diamond markers are predictions based on stored trophy scores and species thresholds. The in-game harvest screen remains authoritative.
- Population files do not store animals' current world locations.
