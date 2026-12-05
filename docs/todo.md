# To-do and roadmap

What ScanMerge does not do yet.

## Done recently

- **One app for the whole job**: the SplatMend AI repair studio is now step 8 inside the app, with a Home page and a Result page that keeps every version ([AI repair](enhance.md), [Result](result.md)).
- **3D view** with a swipe between two splats ([3D view](view3d.md)).
- **Seam polish**, trained from renders of both scans ([Polish](polish.md)).
- **The donor's walking path**, placed by lining up its LiDAR map with the base ([Areas](areas.md#donor-s-path)).
- **View-dependent colour** (spherical harmonics up to degree 3) through every step.

## Photo-supervised polish

The seam polish currently learns from renders of the two scans, so it blends them but cannot add detail. Training the seam splats against the scans' own photos would add real detail at the seams. It needs both scans' photo exports with poses (the old F7B1 scan has none yet), and the fisheye lens calibration (the Spirula test found one for the new scan).

## Timeline viewer

Each scan's walking path with a timeline: hover a moment to preview the photos taken there, and select time ranges (for example 0:03 to 1:24) to choose which photos a training run uses. It needs each scan's exported photos and `img_traj.csv`.

## Photo-level merge

The fallback when patching splats is not enough: train one new splat from both scans' photos, each masked to its areas. This gives the most even result but takes much longer.

## Floor 8 donor

F8B1 has only raw data so far. A LixelStudio export (splat and photos) is needed before it can be used as a map.

## Original old-scan splat

`B1F7.splat` stores colour at 8 bits and rotations coarsely. The `.ply` it came from (if it still exists) would make a sharper donor. The `mesh 7 floor` exports are from the B2 scan of 28 Oct 2025, not this one.
