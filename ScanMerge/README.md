# ScanMerge Studio (prototype)

One desktop app that turns Gaussian-splat scans into one clean splat:

1. **Patch from another scan.** Align a second scan (donor) to the first (base), then replace chosen areas of the base with the donor's splats.
2. **Enhance with AI** (optional). Remove a damaged area and let an image AI rebuild it, in the [SplatMend](https://github.com/Mohammad1704/3DGs-gap-filling-with-AI) repair studio shown inside the app.
3. **Result.** Every version in one list; choose the final one and save a copy.

## The app

Double-click **`START SCANMERGE.cmd`**. The app opens on **Home**, which shows where the project stands and the next step. The sidebar groups the steps by stage:

- **Patch from another scan:** Maps → Align → Colours → Areas → Patch → Polish → Compare.
- **Enhance · optional:** AI repair.
- **Finish:** Result.
- **Tools:** the 3D view, which flies through any splat with a swipe line between two of them.

How the parts fit together:

- **AI repair** runs SplatMend's local server in the background (`studio.server`, loopback only) and shows its page in a Qt web view. The app uploads the chosen splat through SplatMend's own API. The page reports back over a small console bridge (`@@host` lines, see `SplatMend/studio/web/src/embedded-host.mjs`). Each finished repair, and each **Save to project**, is copied into the project's `7_enhance` folder as a new version (hard-linked when on the same drive). A repair keeps running if the app is closed, and is collected the next time.
- **Result** lists the patched splat and every version, picks the final one (the newest by default), and saves a copy anywhere.

More about the app:

- Each step shows its basic settings; the rest are under **Advanced settings** (closed by default, with "changed · reset" markers and **Reset all to defaults**).
- Hover any setting for an explanation and its default; click **?** to open its section in the help panel (F1). The help pages are the Markdown files in `docs/`.
- **Areas** has a top-down map of the base (per level), the aligned donor blended on top, both walking paths, and tools to draw polygons, rectangles and preview viewpoints (undo/redo included). The donor's path is placed by lining up its LiDAR map (`map.las`) with the base.
- **Polish** trains only the splats near each seam (about a minute) so the scans blend. The targets are renders of both scans faded across the edge, so no photos are needed.
- **3D view**: a GPU render server (`scripts/viewer_server.py`) keeps the splats in GPU memory and streams frames (about 15 ms each at 1280 × 720). Fly with the mouse and WASD keys, and drag the white line to swipe.
- View-dependent colour (SH degree 1 to 3) is kept through align (rotated), colour match (scaled), patch (padded) and rendering.
- Projects are saved automatically to `project.scanmerge.json` in the project folder, with all results in numbered subfolders.

The window runs in its own small environment (`.venv`, PySide6 and PySide6-WebEngine, made by `setup_app.cmd`). The processing runs in a separate Python, and the GPU steps go through a launcher. SplatMend has its own Python and models. All three are set in **Preferences**, and the **Set-up check** on Home shows what is missing.

## Install on a new computer

Windows 10 or 11 with an NVIDIA GPU. Only Polish, Compare and the 3D view need the GPU part; the other steps run without it.

1. **Get the code.** Use `git clone https://github.com/Mohammad1704/SplatPolish.git`, or **Code → Download ZIP** on GitHub. It holds this app (`ScanMerge`) and the AI repair studio (`SplatMend`) side by side.
2. **The app window.** Run `setup_app.cmd` once. It makes `.venv` with PySide6 and its web view, using any Python 3.10 or newer it finds. Then start the app with `START SCANMERGE.cmd`. (If you set the app up before AI repair existed, run `setup_app.cmd` again to add the web view.)
3. **The processing Python.** In a Miniforge prompt (https://conda-forge.org/download/):

   ```
   conda create -n scanmerge python=3.13 -c conda-forge
   conda activate scanmerge
   pip install numpy scipy opencv-python ninja
   pip install torch --index-url https://download.pytorch.org/whl/cu128
   pip install gsplat==1.5.3
   ```

   The versions known to work are Python 3.13, numpy 2.2, scipy 1.15, OpenCV 4.13, torch 2.11 (CUDA 12.8) and gsplat 1.5.3.
4. **The GPU tools.** gsplat compiles its GPU code on first use, so install two more things:
   - The **CUDA Toolkit 12.8**, matching torch's `cu128`.
   - **Build Tools for Visual Studio 2022**, with the *Desktop development with C++* workload.
5. **In the app**, open **Preferences** and set two programs:
   - **Processing Python:** the environment's `python.exe`, for example `%USERPROFILE%\miniforge3\envs\scanmerge\python.exe`.
   - **GPU launcher:** this folder's `gpu_python.cmd`.

   Then click **Check the Python** and **Check the GPU launcher**. The first GPU step takes a few extra minutes while gsplat builds.

`gpu_python.cmd` finds Visual Studio, CUDA and the GPU type by itself. If it can't, copy `gpu_python.example.local.cmd` to `gpu_python.local.cmd` and set the paths there.

6. **AI repair (optional).** The app uses the `SplatMend` folder next to this one (already there in SplatPolish), or the folder set in **Preferences → AI repair studio**. SplatMend's README covers its install: its Python, `download_models.cmd` for the depth models, `build_studio.cmd` for the studio page, and an image-API key (`grs-key.txt` or `ark-key.txt`). The AI repair page lists what is still missing.

Scan data and project results (`work\`), `.venv` and the `*.local.*` settings files stay on each computer and are not in the repository.

## Tests

The tests are written for the F7B1 test scans. Copy `tests\test_data.example.json` to `tests\test_data.local.json` and point it at them.

`.venv\Scripts\python.exe tests\test_app.py` runs about 160 checks in about 5 minutes. Add `--quick` to skip the script runs and the job tests.

- **File checks and step logic:** which files are accepted or rejected and why, the folder search, walking paths, saving projects, command lines, and when a step counts as done, out of date or blocked.
- **The scripts:** bad input, overlapping areas, areas the donor never scanned, the map size limit, colour pairs, and a GPU render.
- **The app, driven by simulated clicks:** settings and reset, help links, file pickers, drawing and undo, Run, Stop, failures, Preferences, the layout at 1280 × 760, and a hover-text capture.

The suite works on copies under `%TEMP%\scanmerge_tests` and uses its own settings file, so projects and preferences are not touched.

`.venv\Scripts\python.exe tests\test_deep.py` runs the deeper checks (about 20 minutes; `--only io,files,settings,align,patch,map,polish,server,gui,e2e` picks sections):

- **Data the scripts write:**
  - PLY and .splat round trips, including other tools' PLY layouts and files cut short.
  - Rigid moves: shape, inverse and SH rotation.
  - Alignment of a Y-up, turned and moved copy of floor 7, which must land within 5 mm.
  - Colour match undoing a known change.
  - Patch output against its report: nothing of the base is left inside an area, the donor is copied exactly, and the base away from the areas is untouched and in order.
  - Polish changes nothing away from the seams and writes no NaN.
  - The map is drawn under the walking path.
- **Odd input:**
  - Half-copied and empty splats.
  - A LiDAR map chosen as the walking path.
  - Old and damaged project files.
  - Damaged area files.
  - Areas with no corners, no area, upside-down heights or Arabic names.
  - Every setting reaching its script's flag.
- **The 3D view under stress:** random sizes up to 4K, looking straight down, garbled commands, files that fail to load, GPU memory reuse, Stop while starting, the renderer dying, and closing the app.
- **A full run of every step through the app** in a folder named `e2e & 50% (é) مسح [1]`.

`.venv\Scripts\python.exe tests\test_prealign.py` checks floor matching and the Align page's *Floors and rough position* card (about 4 minutes; `--quick` skips the slower alignments). It makes test scans with a known answer from floor 7: a base with one floor, a donor with three stacked floors (the right one in the middle) that is Y-up, turned and moved, and a base with its ceiling cut away. It checks:

- the preview's floors, images and first guess;
- automatic matching of the middle floor;
- alignment from floors and a rough position given by hand, and from a base with no ceiling;
- matching areas, and bad arguments and area files;
- every click and drag on the card;
- a full Align started from the card, which must land within 5 mm.

Other checks:

- `.venv\Scripts\python.exe app\main.py --project work\f7b1-old-into-new --run align,colour,map,patch,compare --shots OUT_DIR` runs the steps without clicks and saves a screenshot of every page.
- `app\check_docs.py` checks that every help link points at an existing heading.

## Scripts

Run them with the processing Python (numpy, scipy, opencv). The GPU scripts need torch and gsplat, so run them through `gpu_python.cmd`, which uses `SCANMERGE_PYTHON` or the `goris` environment. Pass Windows paths (`C:\...`), not Git Bash `/c/...` paths. Every script prints `@@progress <percent> <text>` lines for the app; `--help` lists the advanced options.

| Step | Script | Time |
|---|---|---|
| 1. Align donor to base (no control points needed) | `scripts/align_splats.py BASE.ply DONOR.(ply\|splat) OUT_DIR` | about 2 min |
| 1a. Both scans from the side and above, floors and a first guess (for the Align page) | `scripts/align_preview.py BASE.ply DONOR.(ply\|splat) OUT_DIR` | about 30 s |
| 1b. Align from floors and a rough position chosen by hand | `scripts/align_splats.py BASE.ply DONOR.ply OUT_DIR --b-up=+y --a-band=FLOOR,CEILING --b-band=FLOOR,CEILING --start=YAW,X,Y [--areas=areas.json]` | about 1 min |
| 2. Match donor colours to base | `scripts/colour_match.py BASE.ply DONOR_aligned.ply OUT.ply --map map.png` | about 30 s |
| 3. Top-down maps for drawing areas | `scripts/topdown_map.py OUT_DIR --base BASE.ply [--donor DONOR_aligned.ply]` | about 10 s |
| 4. Patch areas | `scripts/patch_splats.py BASE.ply DONOR_aligned_cc.ply regions.json OUT.ply --local-refit` | under 10 s |
| 5. Seam polish | `gpu_python.cmd scripts/polish_seams.py BASE.ply DONOR_cc.ply MERGED.ply regions.json OUT.ply --walk poses.csv` | about 1 min |
| 6. Compare renders | `gpu_python.cmd scripts/render_views.py --job job.json` (or `cameras.json out.png "label\|file.ply" ...`) | under 1 min |
| Donor's walking path | `scripts/align_splats.py BASE.ply DONOR_RAW\map.las OUT_DIR --b-up +z --path DONOR_RAW\project_data\poses.csv` | about 1.5 min |
| 3D view server | `gpu_python.cmd scripts/viewer_server.py` (JSON commands on stdin, frames on stdout) | started by the app |

`regions.json` holds areas in the base frame: a top-down polygon plus a height range.

```json
{"regions": [{"name": "meeting room", "polygon": [[x, y], [x, y], [x, y]], "z": [-4.68, -1.18]}]}
```

## First test (2026-11-22)

- **Inputs.** Base: new F7B1 XGRIDS splat (`ply-result`, raw frame, 8.5M splats). Donor: old F7B1 `B1F7.splat` (2025-11-28, 3.9M splats).
- **Alignment.** B is Y-up with a 52.2° yaw. Coarse match score is 0.82, against 0.32 for any other angle. ICP restarts agree to under 0.1 mm.
  - Surface distance: median 1.33 cm, against 1.13 cm for the base compared with itself.
  - Local offset per 2 m area: median 7 mm, p90 15 mm, max 30 mm. The largest offsets are near the outer walls.
- **Colour.** The old scan is about 3% darker, and a global match fixes that. The remaining differences sit near the windows. The old scan was taken at 21:36, the new one at 11:13.
- **Patch test** (6 × 4 m area, `work/test_patch`).
  - The geometry joins without a visible step or gap.
  - Differences in content and sharpness do show: a logo was added to the curved wall since 2025, and the old scan is softer in this area.

The same test as an app project: `work/f7b1-old-into-new`.
