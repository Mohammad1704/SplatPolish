// Embedded mode: the studio runs inside the ScanMerge Studio desktop app, whose web view adds
// "ScanMergeStudio/<version>" to the user agent. The page then reports what happens to the app
// through console lines starting with "@@host " (the app reads its page's console), and the app
// hands scenes over with /?scene=<id>&name=<file name> after uploading them through /api/scenes.

export const HOST_PREFIX = '@@host ';

export function isEmbedded(userAgent) {
    return /\bScanMergeStudio\/\d/.test(userAgent || '');
}

export function hostMessage(event, data = {}) {
    return HOST_PREFIX + JSON.stringify({ ...data, event });
}

// The scene the app asked for, or null. A malformed id is an error, never a request.
export function sceneRequest(search) {
    const params = new URLSearchParams(search);
    const id = params.get('scene');
    if (!id) return null;
    if (!/^[a-f0-9]{32}$/.test(id)) throw new Error('The scene link from the app is invalid. Load the scene again from the app.');
    const name = (params.get('name') || 'scene.ply').replace(/[\u0000-\u001f]/g, '').slice(0, 200) || 'scene.ply';
    return { id, name, file: `/api/scenes/${id}/scene.ply` };
}

// Serialised state if it differs from the last one sent, else null (keeps the console quiet).
export function changedState(previous, next) {
    const value = JSON.stringify(next);
    return value === previous ? null : value;
}
