# 8 · AI repair

This step is **optional**. Use it when the patched splat still has a hole, a smeared patch or an object you want gone, and neither scan covers that area well. If the result already looks right, skip to [Result](result.md).

The repair runs in **SplatMend**, the repair studio, which is shown inside this page. It works on one view at a time:

1. You look at the damaged area in 3D and remove the bad splats.
2. The studio renders that view and sends the picture to an image AI, which paints the missing part.
3. The studio turns the painted picture back into 3D splats (using depth from the LingBot and SHARP models) and blends them into the scene.

Every finished repair is saved to the project as a **new version**. Your scans and the patched splat are never changed.

## Before the first repair

The studio runs on this computer in the background. The page lists what it needs, with a tick for each item that is in place:

- **SplatMend folder**: where SplatMend is installed. See [Repair studio folder](#repair-studio-folder).
- **Studio page**: SplatMend's web page, built once with `build_studio.cmd` in the SplatMend folder.
- **AI models**: the SHARP and LingBot depth models in SplatMend's `models` folder (about 4 GB). Run `download_models.cmd` in the SplatMend folder to download them.
- **Image-API key**: `grs-key.txt` (GrsAI) or `ark-key.txt` (Volcengine) in the SplatMend folder. Without a key you can still clean up and save, but **Start repair** stays off.

When everything is in place, click **Start the repair studio**. It takes a few seconds; after the first time it starts by itself when you open this step.

## Repair studio folder

The folder where SplatMend is installed, the one that contains `studio` and `run_cuda_python.cmd`. The default is the `SplatMend` folder next to the `ScanMerge` folder. Change it in **Preferences** under **AI repair studio**. If you change it while the studio is running, the studio is stopped, and started again from the new folder the next time you open this step.

## Repair this splat

Which splat the studio opens:

- **Newest enhanced version**: the last version saved in this step. Choose it to repair a second area after the first.
- **Patched result**: the output of Patch, or of Polish when you ran it. This is the usual start.
- **Base scan without patching**: repair the base scan directly, for example when you have only one scan.
- **Other file…**: any `.ply` splat on this computer.

Click **Load into the studio**. The app sends the studio a copy of the splat; the original file is only read. Large splats take up to a minute, because the studio checks every splat before it opens it. A splat that was sent before opens at once. Only `.ply` splats are supported, up to 10 million splats.

## Repairing an area

Inside the studio:

1. **Move to the damaged area.** Drag to look around, right-drag to pan, use the wheel to move. Press **G** to fly with W A S D. Frame the area the way you want it to look: the repair is made from this exact view.
2. **Select the bad splats** with **Lasso** or **Rectangle**. Shift adds to the selection, Ctrl removes from it. The selection goes through walls, so check it from the side.
3. **Delete selected.** The hole is what the AI fills. Only the deleted area is rebuilt.
4. **Repair prompt** (optional). Leave it empty for a plain repair. To replace an object, delete it first, then describe what should be there instead.
5. **Start repair.** The view locks while the repair runs. The progress list on the right shows each stage as it happens; a repair takes a few minutes.

When the repair finishes, the result is loaded in the studio and saved to the project as `vNN_ai_repair.ply` in the `7_enhance` folder. To repair another area, keep going from the result: each finished repair is a new version.

If a repair fails, the studio says why. **Back to step 1 (keep deleted area)** lets you try again from the same view. A failed image download can be retried without paying for a new image.

## Cleaning up without AI

To remove floaters or junk without a repair, select them, **Delete selected**, then click **Save to project** (the blue button among the studio's tools, under the 3D view). The scene, without the deleted splats, is saved as `vNN_edited.ply`. No image is sent anywhere.

## What leaves this computer

The splat itself stays on this computer. When you click **Start repair**, one rendered picture of the current view is sent to the image service you chose (GrsAI or Volcengine), with your repair prompt. Each repair is billed by that service on your key. Cleaning up and **Save to project** send nothing.

## Closing the app during a repair

A repair keeps running in the background if you close the app; the app asks first. Its result is saved to the project the next time you open this project and come to this step. A repair always belongs to the project that started it, even if you open another project in between.

## When something goes wrong

- **Not running / Could not start**: click **Open the log**, or the **Log** button in the toolbar, to see what the studio printed. **Try again** starts it once more.
- **Start repair is greyed out**: there is no key for the chosen **Image model**, or that model does not support the view size under **Locked-view output**. The message under the button says which.
- **"Insufficient credits"** or a similar message from the image service: the key works, but the account needs topping up on the service's website.
- **The studio is busy**: a repair is running. Wait for it, or watch it in the studio.

The studio's own files (uploaded scenes, repair jobs and their logs) are in SplatMend's `outputs\studio` folder. The versions you saved are in this project's `7_enhance` folder, listed on the [Result](result.md) page.
