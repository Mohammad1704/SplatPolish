import assert from 'node:assert/strict';
import test from 'node:test';
import { HOST_PREFIX, changedState, hostMessage, isEmbedded, sceneRequest } from '../src/embedded-host.mjs';

test('embedded mode is recognised only from the desktop app user agent', () => {
    assert.equal(isEmbedded('Mozilla/5.0 Chrome/140.0 Safari/537.36 ScanMergeStudio/1'), true);
    assert.equal(isEmbedded('Mozilla/5.0 Chrome/140.0 Safari/537.36'), false);
    assert.equal(isEmbedded('ScanMergeStudio'), false);
    assert.equal(isEmbedded('xScanMergeStudio/1'), false);
    assert.equal(isEmbedded(undefined), false);
});

test('host messages are one prefixed JSON line and the event name cannot be overridden', () => {
    const line = hostMessage('done', { id: 'a'.repeat(32), event: 'spoofed', count: 3 });
    assert.ok(line.startsWith(HOST_PREFIX));
    assert.equal(line.includes('\n'), false);
    assert.deepEqual(JSON.parse(line.slice(HOST_PREFIX.length)), { id: 'a'.repeat(32), event: 'done', count: 3 });
});

test('scene links from the app are validated', () => {
    const id = '0123456789abcdef0123456789abcdef';
    assert.deepEqual(sceneRequest(`?scene=${id}&name=merged.ply`), { id, name: 'merged.ply', file: `/api/scenes/${id}/scene.ply` });
    assert.equal(sceneRequest('?job=abc'), null);
    assert.equal(sceneRequest(''), null);
    assert.equal(sceneRequest(`?scene=${id}`).name, 'scene.ply');
    assert.equal(sceneRequest(`?scene=${id}&name=${'x'.repeat(300)}`).name.length, 200);
    assert.equal(sceneRequest(`?scene=${id}&name=%0A%0D`).name, 'scene.ply');
    assert.equal(sceneRequest(`?scene=${id}&name=${encodeURIComponent('مسح & 50%.ply')}`).name, 'مسح & 50%.ply');
    assert.throws(() => sceneRequest('?scene=../../etc'), /invalid/);
    assert.throws(() => sceneRequest(`?scene=${id.toUpperCase()}`), /invalid/);
});

test('state is only re-sent when it changes', () => {
    const first = changedState('', { busy: false, count: 1 });
    assert.ok(first);
    assert.equal(changedState(first, { busy: false, count: 1 }), null);
    assert.ok(changedState(first, { busy: true, count: 1 }));
});
