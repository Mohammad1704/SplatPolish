# 6 · Polish

The Patch step joins the two scans at a sharp line. Even with matched colours and a local re-fit, that line can show: a change in tone, a strip where large splats were dropped, or slightly different sharpness. Seam polish is a short training run that blends the two scans across each line.

## How it works

1. **Only the seams change.** Splats of the merged result that lie within the [seam band width](#seam-band-width) of an area's edge (seen from above, at the area's heights) are trained. Every other splat stays exactly as it was.
2. **Cameras near the seams.** Training cameras are placed along the base's walking path near each area (when the walking path is set on the Maps page), and on both sides of each area's edge, looking at it. Cameras that end up inside or against a wall are left out.
3. **A blended target.** For each camera, the base and the donor are both rendered. The target image uses the base where the visible surface is outside the area and the donor where it is inside, fading between them over the [blend width](#blend-width). Where the donor has nothing, the base is used.
4. **Training.** The seam splats learn to reproduce the blended target, counting only pixels whose surface is near a seam. Splats that fade to nothing are removed at the end.

No photos are needed: the target comes from renders of the two scans. The polish smooths the join; it cannot add detail that neither scan has. Training against the scans' own photos would add real detail; that needs both scans' photo exports (see the [to-do](todo.md#photo-supervised-polish)).

The result is saved as `5_polish\polished.ply`. The original merged splat is kept. Compare and the 3D view show both.

Areas that Patch skipped have no seam, so they are left out. If Patch skipped every area, there is nothing to polish: the step shows *Nothing to polish* and the merged splat is the result.

## Reading the results

- **Seam difference** is the average difference, out of 255, between the seam pixels and the blended target, before and after. Lower means the seam blends better.
- **The preview** shows one training view: before the polish, after it, and the target. The outlined zone is where the training looked.

## Polish the seams

On by default. Off: the Polish step is skipped and the merged splat from Patch is the result.

## Training steps

How many training steps to run. Each step renders one camera view and nudges the seam splats towards the target. 1,500 steps take about a minute on this computer's GPU; more blend the seam more fully. Default 1,500.

## Seam band width

Splats closer than this to an area's edge (top-down) are trained. Wider bands let more of the scene adjust; narrower bands change less. Default 50 cm.

## Blend width

The distance over which the target fades from the base to the donor, centred on the area's edge. A wider fade is softer but mixes the two scans over a wider strip. Default 40 cm.

## Views per area

How many camera positions are used for each area. More views cover the seams from more angles but take longer to prepare. Default 48.

## Training image width

Width of the training images in pixels (height is three quarters of it). Larger images see finer detail and train more slowly. Default 640.

## Learning rate scale

Multiplies every learning rate. Lower it if the seam becomes blotchy, raise it if the seam hardly changes. Default 1.
