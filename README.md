# SplatPolish

One Windows desktop app that turns Gaussian-splat scans into one clean splat. You work through it in three stages:

1. **Patch from another scan.** Align a second scan to the first and swap in its better areas.
2. **Enhance with AI** (optional). Delete a damaged area in 3D and let an image AI rebuild it.
3. **Result.** Choose the final splat and save a copy.

The repository holds two folders, and they must stay side by side:

| Folder | What it is |
|---|---|
| [`ScanMerge`](ScanMerge) | **ScanMerge Studio**, the desktop app you start. It runs every step, from the scans to the result. |
| [`SplatMend`](SplatMend) | The AI repair studio. The app starts it in the background and shows it inside its AI repair step. It can also run on its own. |

## Getting started

1. Clone the repository (`git clone https://github.com/Mohammad1704/SplatPolish.git`) or download it as a ZIP.
2. **The app.** Follow [ScanMerge/README.md](ScanMerge/README.md#install-on-a-new-computer). In short: run `ScanMerge\setup_app.cmd` once, then start the app with `ScanMerge\START SCANMERGE.cmd`.
3. **AI repair** (optional). Follow [SplatMend/README.md](SplatMend/README.md). In short:
   - set up its Python;
   - run `download_models.cmd` for the depth models;
   - run `build_studio.cmd` for the studio page;
   - put an image-API key in `SplatMend\grs-key.txt` or `SplatMend\ark-key.txt`.

The app's **Home** page has a set-up check that shows what is still missing. Model weights, keys, scans and results stay on each computer and are never in the repository.

## History and licences

Both folders keep their full git history:

- `ScanMerge` comes from [patching-3DGs-tool](https://github.com/Mohammad1704/patching-3DGs-tool).
- `SplatMend` comes from [3DGs-gap-filling-with-AI](https://github.com/Mohammad1704/3DGs-gap-filling-with-AI), a fork of [SplatMend](https://github.com/zjllllllllll/SplatMend).

SplatMend's own code is under the MIT licence in [SplatMend/LICENSE](SplatMend/LICENSE). The projects in `SplatMend/third_party` and the downloaded model weights keep their own licences; the SHARP weights are for non-commercial research only.
