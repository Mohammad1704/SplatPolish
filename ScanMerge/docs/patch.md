# 5 · Patch

The merged splat is built from the base and the aligned (and colour-matched) donor:

- Inside each area, the base's splats are removed and the donor's splats are added.
- Outside, the base stays exactly as it is.
- Each splat goes to the side where its centre lies, so the two sets meet without a gap.
- Where areas overlap, the overlap is filled once, by the area listed first.
- An area the donor does not cover is skipped, so it cannot become a hole (see [Minimum donor coverage](#minimum-donor-coverage)).
- An area that cannot be used is skipped too, with the reason in the report. This covers an outline with fewer than 3 corners or no area, a bottom height not below the top, or nothing of either scan inside. Hover the area's row on this page to see why.

Nothing is retrained, so this takes seconds. The result is a standard 3DGS `.ply` that any splat viewer can open.

## Reading the results

The table lists, per area, how many splats were taken out of the base and added from the donor, how many large splats were dropped at the seam, and how far the local re-fit moved the donor. A re-fit move of a few millimetres is normal. Several centimetres means the two scans disagree a lot around that area; check the seam in Compare.

## Re-fit at each area

Before cutting, the donor is fitted to the base again, using only the surfaces in a ring just outside the area. That ring is exactly where the two scans meet, so the seam lines up even if one scan is slightly bent elsewhere (see [local offset](align.md#local-offset-area-size)). It adds a few seconds per area. If the ring has too few surfaces, the re-fit is skipped for that area and the global alignment is used.

## Output file name

The name of the merged splat, saved as `<name>.ply` in the project's `4_patch` folder. Running Patch again replaces it, so use a new name to keep an earlier result.

## Re-fit ring width

How far outside each area the re-fit looks for surfaces. A wider ring has more surfaces and gives a steadier fit; a narrower ring fits the seam itself more tightly. Default 1.5 m.

## Large splats at the seam

Splats bigger than this (2-sigma radius) that cross an area's edge are removed from both scans. Without this, a large blurry splat from one scan can reach across the seam and smear over the other scan. Lower it if you see haze along seams; raise it if seams show thin gaps. Default 30 cm.

## Minimum donor coverage

If the donor never scanned the inside of an area (for example an area drawn on a floor the donor does not cover), replacing it would leave a hole. So an area is skipped, and the base kept there, when the donor has fewer splats in it than this share of the base's. The report then marks the area as skipped and says why. The donor is usually less dense than the base (here about half), so keep this well below that. Set 0 to never skip. Default 0.1.

## Minimum ring surfaces

If the ring around an area has fewer surface splats than this, the local re-fit is skipped for that area, because a fit on too few surfaces is unreliable. Default 5,000.
