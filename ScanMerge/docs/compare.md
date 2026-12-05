# 6 · Compare

The base, the donor and the merged result are rendered from the same viewpoints and shown side by side: one row per viewpoint, one column per splat. Click the image to open it full size and zoom in on the seams.

Viewpoints are drawn on the [Areas](areas.md#drawing-tools) map with the Viewpoint tool, or added there with **Suggest views**. Rendering uses the GPU through the [GPU launcher](index.md#gpu-launcher).

## What to look for

- **Steps or doubled surfaces** at a seam: the scans are not lined up there. Check the local offset map, keep Re-fit at each area on, or move the seam to a wall.
- **A change in tone** along a seam: the lighting differed. Move the seam to a corner or an edge where a change is natural.
- **Half an object**: something changed between the scans and the seam cuts through it. Make the area include the whole object, or leave it out.
- **Haze along the seam**: large splats reaching across. Lower [Large splats at the seam](patch.md#large-splats-at-the-seam).

## Show the base

Render the base as it is, for reference.

## Show the donor

Render the aligned (and colour-matched) donor on its own.

## Show the merged result

Render the merged splat exactly as it will be used.

## Show patches tinted

Render the merged splat again with the donor's splats tinted purple, so you can see exactly what was replaced.

## Show the polished result

Render the seam-polished splat too, once the Polish step has made one.

## Image width

Width of each rendered view in pixels. Default 960.

## Image height

Height of each rendered view in pixels. Default 720.

## Field of view

How wide the virtual camera sees, side to side. 90° shows most of a room; wider angles stretch the edges. Default 90°.

## Camera height

Height above the floor for new viewpoints you draw on the map. 1.6 m is about eye level. Existing viewpoints keep their height. Default 1.6 m.

## Look-at height

Height above the floor of the point a new viewpoint looks at. Lower than the camera height tilts the view down, which shows more floor. Default 1.0 m.
