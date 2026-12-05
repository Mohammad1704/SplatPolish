import assert from 'node:assert/strict';
import test from 'node:test';
import { cameraFromModelView, upAxisEuler, normalizeUpAxis, nextFlySpeed } from '../src/view-axis.mjs';

const close = (a, b) => a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) < 1e-9, `${a} != ${b}`));
const identity = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]];

test('up-axis choices and fallback', () => {
    assert.deepEqual(upAxisEuler('z-up'), [-90, 0, 0]);
    assert.deepEqual(upAxisEuler('y-up'), [0, 0, 0]);
    assert.equal(upAxisEuler('y-down'), null);
    assert.equal(normalizeUpAxis('bogus'), 'z-up');
    assert.equal(normalizeUpAxis('y-down'), 'y-down');
});

test('camera pose is recovered from the original-PLY model-view', () => {
    // Camera at (1,2,3) looking along +X of the PLY: OpenCV z_cam = +X, x_cam = -Y, y_cam = -Z.
    const r = [[0, -1, 0], [0, 0, -1], [1, 0, 0]];
    const c = [1, 2, 3];
    const t = r.map(row => -(row[0] * c[0] + row[1] * c[1] + row[2] * c[2]));
    const mv = [[...r[0], t[0]], [...r[1], t[1]], [...r[2], t[2]], [0, 0, 0, 1]];
    let pose = cameraFromModelView(mv, identity);
    close(pose.position, c);
    close(pose.forward, [1, 0, 0]);
    // Same job viewed under a Z-up display rotation (-90 deg about X): (x,y,z) -> (x, z, -y).
    const zUp = [[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]];
    pose = cameraFromModelView(mv, zUp);
    close(pose.position, [1, 3, -2]);
    close(pose.forward, [1, 0, 0]);
});

test('fly speed steps stay within presets', () => {
    assert.equal(nextFlySpeed(1, 1), 2);
    assert.equal(nextFlySpeed(1, -1), 0.5);
    assert.equal(nextFlySpeed(16, 1), 16);
    assert.equal(nextFlySpeed(0.25, -1), 0.25);
});
