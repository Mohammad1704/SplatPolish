# 4 · Areas

Draw the parts of the base that the donor should replace, on a top-down map.

The map is made from the base splat. For the chosen level, everything between the floor and just below the ceiling is seen from above, so it reads like a floor plan. Tall things (walls, cabinets) are drawn darker. The aligned donor is drawn on the same grid, so the two line up exactly.

## Choosing good areas

- **Compare first.** Slide **Donor on top** back and forth. Look for holes, blur, missing furniture or floaters in each scan.
- **Cut along natural edges**: walls, door frames, the edge of a carpet. A seam on a wall corner is invisible; a seam across an open floor can show a change in tone.
- **Do not cut through things that changed** between the scans (moved furniture, a new sign). Either include the whole object in the area or leave it out.
- **Leave a little overlap with walls.** An area that ends exactly on a wall may keep half of the wall from each scan.

## Drawing tools

| Tool | Key | How |
|---|---|---|
| Select | V | Click an area or viewpoint to select it. Drag a corner to move it, drag inside to move the whole area. Shift+click a corner to remove it. Double-click an edge to add a corner. Delete removes the selection. |
| Polygon | P | Click to place corners. Click the first corner, double-click or press Enter to finish. Backspace removes the last corner; Esc cancels. |
| Rectangle | R | Drag from one corner to the opposite one. |
| Viewpoint | C | Press where the camera stands and drag toward what it should look at. Used by Compare. |

Scroll to zoom, drag with the right mouse button (or hold Space and drag) to pan, and press **F** to fit the whole map. **Ctrl+Z** and **Ctrl+Y** undo and redo. The background grid is 1 m, bold every 5 m; the scale bar is in the lower-left corner.

## Level

Which floor the map shows, found from the base's floor and ceiling heights. New areas take this floor's height range. Areas on other levels are drawn dashed and faint.

## Donor on top

Blends the aligned donor over the base: left shows only the base, right only the donor. The donor layer appears after Align has run (and Colours, if it is on); then click **Update maps**.

## Walking path

The base scanner's route, from the walking path chosen on the Maps page. Orange is on the shown level, grey dots are elsewhere (stairs, other floors). Areas far from the path were seen only from a distance, which is often where a scan is weakest.

## Donor's path

The donor scanner's route, in purple dashes. A scan's walking path is stored in that scanner's own frame, and the donor's frame differs from the base's. So the path is placed by lining up the donor's LiDAR map (`map.las` in its raw folder, same frame as its path) with the base, using the same method as the Align step. Click **Place it** once; it takes about 2 minutes. The note below the button shows how well the LiDAR maps agreed.

It needs the donor's LiDAR map and walking path on the Maps page (**Fill in from a scan folder** on the donor's raw folder finds both).

## Height range

An area is a shape on the map plus a height range. A splat is replaced if its centre is inside the shape and between the **Bottom** and **Top** heights. New areas cover the whole level: from slightly below the floor to slightly above the ceiling. **Use level** resets an area to the shown level.

Narrow the range to replace only part of a room's height, for example only the floor and furniture (bottom just below the floor, top at 1.5 m above it).

## Map pixel size

How much floor one map pixel covers. 3 cm shows desks and chairs clearly. Smaller pixels take longer and use more memory; the app raises the size automatically for very large scans. Default 3 cm.

## Map opacity threshold

Splats more transparent than this are left out of the map, which hides faint floaters above the floor. Default 0.3.

## Ceiling cut

Splats closer than this below the ceiling are left out of the map, so the ceiling and its lights do not cover the rooms. Default 30 cm.

## Area starts below the floor

New areas reach this far below the floor height, so the floor's splats are included even where the floor is uneven or noisy. Default 30 cm.

## Area ends above the ceiling

New areas reach this far above the ceiling height, so the whole ceiling is included. Default 30 cm.
