// Display-only orientation of the loaded scene. Rotating the splat entity never
// changes the PLY: capture() records model_view_opencv_for_original_splat, which
// already folds in this rotation, so repairs stay in the original PLY frame.

export const UP_AXES = ['z-up', 'y-down', 'y-up'];
export const DEFAULT_UP_AXIS = 'z-up';

// Euler angles (degrees, PlayCanvas XYZ order) that make the scene's up axis world +Y.
// 'y-down' returns null: keep the rotation the PLY loader chose (classic 3DGS / COLMAP).
export function upAxisEuler(axis) {
    if (axis === 'z-up') return [-90, 0, 0];
    if (axis === 'y-up') return [0, 0, 0];
    return null;
}

export const normalizeUpAxis = value => (UP_AXES.includes(value) ? value : DEFAULT_UP_AXIS);

// Locked camera pose in CURRENT world space, from the registered original-PLY
// model-view (OpenCV: +X right, +Y down, +Z forward) and the splat's world
// transform (4x4 rows). Independent of the up-axis used when the job was made.
export function cameraFromModelView(modelView, splatWorld) {
    const r = [0, 1, 2].map(i => modelView[i].slice(0, 3));
    const t = [0, 1, 2].map(i => modelView[i][3]);
    // Camera centre and forward in the original PLY frame: c = -R^T t, f = R^T e_z.
    const local = [0, 1, 2].map(j => -(r[0][j] * t[0] + r[1][j] * t[1] + r[2][j] * t[2]));
    const forwardLocal = r[2];
    const point = j => splatWorld[j][0] * local[0] + splatWorld[j][1] * local[1] + splatWorld[j][2] * local[2] + splatWorld[j][3];
    const vector = (v, j) => splatWorld[j][0] * v[0] + splatWorld[j][1] * v[1] + splatWorld[j][2] * v[2];
    const position = [0, 1, 2].map(point);
    const forward = [0, 1, 2].map(j => vector(forwardLocal, j));
    const length = Math.hypot(...forward) || 1;
    return { position, forward: forward.map(v => v / length) };
}

export const FLY_SPEEDS = [0.25, 0.5, 1, 2, 4, 8, 16];
export function nextFlySpeed(current, step) {
    let index = FLY_SPEEDS.findIndex(v => v >= current - 1e-9);
    if (index < 0) index = FLY_SPEEDS.length - 1;
    return FLY_SPEEDS[Math.max(0, Math.min(FLY_SPEEDS.length - 1, index + step))];
}
