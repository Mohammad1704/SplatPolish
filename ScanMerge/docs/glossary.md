# Glossary

## Gaussian splat

A 3D scene stored as millions of small, soft, coloured ellipsoids ("splats"). Each has a position, a size along three axes, a rotation, a colour and an opacity. Rendering blends them from front to back. The scenes here have 4 to 9 million splats.

## Base and donor

The **base** is the scan you keep; the result is in its frame. The **donor** gives the areas you draw. The donor is moved onto the base, never the other way round.

## Frame

The coordinate system a scan is stored in: where its origin is and which way its axes point. Two scans of the same room are in different frames until they are aligned. XGRIDS scans have a raw frame (the splat and raw `poses.csv`) and an export frame (photos, exported poses and `.las`).

## Up axis

The axis pointing to the ceiling. XGRIDS uses +Z; many web viewers use +Y.

## Opacity

How solid a splat is, from 0 (invisible) to 1 (solid). Solid splats sit on real surfaces; faint ones are often floaters or soft fill.

## Surface normal

The direction a surface faces. For a flat splat, it is the splat's shortest axis.

## ICP

Iterative closest point. Each point of one scan is paired with the nearest surface of the other, the scan is moved to bring the pairs together, and this repeats. ScanMerge uses the point-to-plane form, which lets surfaces slide along each other, and down-weights far pairs, so changed objects do not pull the fit.

## Noise floor

The surface distance between two random halves of the base itself. It shows how thick the base's surfaces are, so it is the best distance any alignment can reach.

## Local offset

For one area of the floor, the shift that would best fit the donor to the base there. If it differs between areas, one scan is slightly bent relative to the other.

## Level

A floor of the building, found from a floor height and the ceiling height above it.

## Seam

The edge of an area, where base splats stop and donor splats start.

## Spherical harmonics (SH)

A way to store colour that changes with the viewing direction (shine, reflections). Degree 0 means one colour per splat; degrees 1 to 3 add 3, 8 or 15 more values per colour channel. When a splat is turned, these values are turned with it so the shine still points the right way.

## Seam polish

A short training run on only the splats near the edges of the patched areas, so the two scans blend. See [Polish](polish.md).
