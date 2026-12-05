# 1 · Maps

Choose where the project lives and the two scans to merge.

- The **base** is the scan you keep. The result is in its position and frame, and everything outside your areas comes from it.
- The **donor** is the scan you take areas from. It can be from another day, in another position, with a different up axis; the Align step moves it onto the base.

**Fill in from a scan folder** saves typing. Pick the scanner's folder for a scan, and the app searches it (and the folder next to it) for the splat, the walking path and the photos.

## Project folder

Where this project keeps its settings and results. Use an empty folder for a new merge. If you pick a folder that already holds a project, the app offers to open it. **Use a new folder in ScanMerge\work** creates one named after the project.

The project is saved automatically to `project.scanmerge.json` in this folder.

## Project name

A short name for the merge, shown in the title bar and the recent projects list.

## Splat file

The trained Gaussian splat of the scan. Two formats are accepted:

- **`.ply`** in the standard 3DGS layout (position, `f_dc_*` colour, `opacity`, `scale_*`, `rot_*`). XGRIDS LixelStudio writes it under `ply-result\point_cloud\iteration_*`.
- **`.splat`**, the compact format used by web viewers (32 bytes per splat). It stores colour at 8 bits and rotation coarsely, so a `.ply` of the same scan is better when you have one.

The status line under the box shows what was found: the number of splats and the file size. Point clouds and meshes (a `.ply` without splat fields, or `.las`) are rejected with an explanation.

Splats with view-dependent colour (spherical harmonics up to degree 3, as most training tools write) are supported: the colour is rotated with the splat when it is aligned, scaled by the colour match, and rendered in previews and the 3D view. A base and a donor of different degrees can be merged; the lower one gets zero view-dependent colour.

## Scan folder

The scanner's folder for this scan, raw or exported. It is only used to find the other files, and it is kept with the project for later features.

## Walking path

The scanner's trajectory. It is drawn on the area map in orange, which helps you see where the operator walked and what the scanner could see.

The path must be in the same frame as the splat. For an XGRIDS splat that is the raw project's `project_data\poses.csv`. The exported `poses.csv` and `img_traj.csv` are in a different frame. If the path does not line up with the splat, the map hides it and says so.

The base's path is drawn as it is. The donor's path has to be placed first with its LiDAR map (see below).

## LiDAR map

The scanner's own point cloud, `map.las` in the raw scan folder. It is in the same frame as the scan's walking path. Lining it up with the base (the **Place it** button on the Areas page) moves the donor's walking path onto the area map. Not needed for the base.

## Photos and poses

The exported photo folder with `img_traj.csv` (each photo and the camera position that took it). It is not used by the splat merge. It is stored for the timeline viewer and the photo-level merge, which are on the [to-do](todo.md#timeline-viewer) list.

## Display name

How the scan is named in the app and on rendered images, for example "New scan, Oct 2026". If empty, the splat's file name is used.
