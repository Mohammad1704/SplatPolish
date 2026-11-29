# Getting started

ScanMerge combines two Gaussian-splat scans of the same place into one. You keep one scan (the **base**) and replace chosen areas of it with the same areas from the other scan (the **donor**), for example where the donor is sharper, has no holes, or shows the room the way you want it.

Nothing is retrained. The donor is moved onto the base, its colours are matched, and the splats inside your areas are swapped. Each step takes seconds to a few minutes.

## The steps

1. **Maps.** Choose the project folder, the base splat and the donor splat. Optionally add the scan folders, so the walking paths are shown on the map. See [Maps](maps.md).
2. **Align.** The donor is lined up with the base automatically, using the walls, floors and ceilings both scans share. No control points are needed. See [Align](align.md).
3. **Colours.** The donor's brightness and colour balance are matched to the base. See [Colours](colour.md).
4. **Areas.** On a top-down map of the base, draw the areas the donor should fill. Slide the donor over the base to compare them. See [Areas](areas.md).
5. **Patch.** The merged splat is built. See [Patch](patch.md).
6. **Polish.** A short training run blends the two scans across each seam. See [Polish](polish.md).
7. **Compare.** The base, the donor and the results are rendered from the same viewpoints, so you can check the seams. See [Compare](compare.md).

Under **Tools**, the **3D view** lets you fly through any of the splats and swipe between two of them. See [3D view](view3d.md).

The sidebar shows where each step stands. A step turns **amber (out of date)** when something it depends on changed after it ran, for example a new setting or a re-run alignment. Run it again to update it.

## Simple and advanced settings

Each step shows only the settings you are likely to change. The rest are under **Advanced settings**, which stays closed until you open it. A setting you have changed is marked **changed · reset**; click it to go back to the default. **Reset all to defaults** does the same for the whole section.

Hover over any setting to see what it does. Click the **?** next to it to open its section in this help panel. Press **F1** to show or hide the panel, and use the list at the top of the panel to move between pages.

## Your files are safe

The app only reads your scans. Everything it makes goes into the project folder:

| Folder | Contents |
|---|---|
| `1_align` | The aligned donor, `alignment.json` (the transform and quality numbers), the wall overlay and the offset map; `donor_path` holds the donor's walking path once placed |
| `2_colour` | The colour-matched donor and the colour difference map |
| `3_map` | The top-down maps used for drawing areas |
| `4_patch` | The merged splat, the areas used, and a report |
| `5_polish` | The seam-polished splat (`polished.ply`), its report and a before/after preview |
| `6_compare` | The comparison image |

Settings, areas and viewpoints are saved in `project.scanmerge.json` as you work. Open the project again with **Open** in the toolbar; its arrow lists recent projects.

## Processing environment

The app runs its steps as separate programs, so the window stays responsive. The **Log** button shows what they print. Set the programs in **Preferences**.

## Processing Python

The Python that runs the processing scripts in `ScanMerge\scripts`. It needs numpy, scipy and OpenCV, and for Polish, Compare and the 3D view also torch and gsplat. The default is the `goris` Miniforge environment; the README explains how to make one on a new computer. **Check the Python** in Preferences tests it.

## GPU launcher

The script that starts that Python with the C++ and CUDA compilers ready. gsplat needs them to build its GPU code the first time (a few minutes, once per computer). Polish, Compare and the 3D view run through it; the other steps work without it.

ScanMerge's own `gpu_python.cmd` finds Visual Studio's C++ tools, the CUDA Toolkit and your GPU type by itself, and uses the Processing Python set above. **Check the GPU launcher** in Preferences runs it once and says what is missing, if anything. On the computer where ScanMerge was first built, SplatMend's `run_cuda_python.cmd` is used instead when it is there.

## More

- [Glossary](glossary.md): splat, opacity, ICP, noise floor and other terms.
- [To-do and roadmap](todo.md): what is not built yet.
