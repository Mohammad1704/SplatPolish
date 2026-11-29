# 3 · Colours

Two scans of the same room rarely have the same colours. Daylight changes, lamps are on or off, and cameras expose differently. If the donor is darker than the base, every patched area shows as a dark square.

This step finds splats of the two scans that sit on the same surface, measures how the donor's colour relates to the base's in each channel (red, green, blue), and corrects the whole donor with a gain and an offset per channel.

## Reading the results

- **Brightness** shows the donor's average before and after, next to the base's.
- **Typical colour difference** is the median difference on shared surfaces, out of 255, before and after. A few units always remain from noise and reflections.
- **Correction** is the gain and offset applied to each channel.
- The **difference map** shows what is left, per 2 m area. High values mean the light differed there in a way one correction cannot fix, for example next to windows when one scan was taken by day and the other at night. Avoid cutting seams through those places, or accept a visible change in tone.

## Match donor colours to base

On by default. Turn it off to keep the donor's own colours, for example when the donor's lighting is the one you want. The patch then uses the aligned donor directly.

## Pair distance

A donor splat is compared with a base splat only if their centres are closer than this, so both are on the same surface. Raise it a little if too few pairs are found (for example after a rough alignment). Default 1 cm.

## Orientation agreement

Paired splats must face the same way. The value is the smallest cosine of the angle between their surfaces: 1 means identical, 0.8 allows about 37°. It stops a wall splat being compared with a floor splat in a corner, which would mix up two differently lit surfaces. Default 0.8.

## Surface opacity threshold

Only splats more opaque than this are used to measure the difference. Default 0.6.

## Largest surface splat

Only splats smaller than this are used. Large splats blend the colours of several surfaces. Default 6 cm.
