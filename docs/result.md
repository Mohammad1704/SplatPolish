# 9 · Result

The one splat that combines everything you did: the patched scan, and any AI repairs on top of it.

## Final splat

The file shown at the top is the **final result**. By default it is the newest thing you made:

1. the newest version saved in [AI repair](enhance.md), if there is one;
2. otherwise the patched result: the seam-polished splat when you ran Polish, else the merged splat from Patch.

If it says **Out of date**, a setting changed after the file was made. Run the step it names again to update it.

- **Save a copy…** copies the final splat to a place you choose, for example a viewer or delivery folder. The copy is written to a temporary file first and renamed when complete, so a cancelled or failed copy never leaves half a file.
- **Show in folder** opens the folder that holds the file.
- **Look in 3D** opens the [3D view](view3d.md) with the final splat on the left and the base on the right, so you can swipe between them.
- **Repair this one with AI** opens [AI repair](enhance.md) with this splat loaded.

## All versions

Every version is listed with what it was made from, when, and how many splats it has. Choose the one that should be the final result. **Automatic** always uses the newest.

**Move to Recycle Bin** removes a version you do not want. It goes to the Windows Recycle Bin, so you can restore it from there. The patched result is not listed with this button; it belongs to the Patch and Polish steps.

## Where the files are

| Folder | Contents |
|---|---|
| `4_patch` | The merged splat from Patch |
| `5_polish` | The seam-polished splat, when you ran Polish |
| `7_enhance` | The AI-repaired and edited versions, named `v01_ai_repair.ply`, `v02_edited.ply` and so on |

The project file `project.scanmerge.json` records each version, which one is final, and the repairs that are still running.
