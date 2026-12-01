const { test } = require('node:test');
const assert = require('node:assert/strict');

const {
  normalizeSlash,
  matchSourceFolder,
  computeSummaryCounts,
  calcSyncedScroll,
  resolveShortcutAction,
} = require('../src/web/static/js/culling.js');

test('matchSourceFolder resolves Windows nested folder and prefers longest source root', () => {
  const sources = [
    { id: 0, path: 'D:\\Photos' },
    { id: 1, path: 'D:\\Photos\\2026-Trips' },
  ];

  assert.deepEqual(matchSourceFolder('d:/photos/2026-trips/Wuhan/1130', sources), {
    sourceId: 1,
    relative: 'Wuhan/1130',
  });
  assert.deepEqual(matchSourceFolder('D:\\Photos\\2026-Trips', sources), {
    sourceId: 1,
    relative: '',
  });
  assert.deepEqual(matchSourceFolder('D:\\Photos\\OtherDay', sources), {
    sourceId: 0,
    relative: 'OtherDay',
  });
  assert.equal(matchSourceFolder('E:\\Unconfigured\\Folder', sources), null);
  assert.equal(normalizeSlash('C:\\Birds\\2026\\'), 'C:/Birds/2026');
});

test('computeSummaryCounts counts keep, reject, undecided across snapshot items', () => {
  const snapshot = {
    version_map: {
      a: 'v1',
      b: 'v2',
      c: 'v3',
      d: 'v4',
    },
    decisions: {
      v1: { decision: 'keep' },
      v2: { decision: 'reject' },
      v3: null,
      v4: { decision: 'undecided' },
    },
  };
  assert.deepEqual(computeSummaryCounts(snapshot), {
    total: 4,
    keep: 1,
    reject: 1,
    undecided: 2,
  });
});

test('calcSyncedScroll calculates proportional coordinates and clamps when no overflow', () => {
  assert.deepEqual(
    calcSyncedScroll(
      { scrollLeft: 150, scrollTop: 50, scrollWidth: 400, clientWidth: 100, scrollHeight: 300, clientHeight: 100 },
      { scrollWidth: 700, clientWidth: 100, scrollHeight: 500, clientHeight: 100 }
    ),
    { left: 300, top: 100 }
  );

  assert.deepEqual(
    calcSyncedScroll(
      { scrollLeft: 10, scrollTop: 10, scrollWidth: 100, clientWidth: 100, scrollHeight: 100, clientHeight: 100 },
      { scrollWidth: 300, clientWidth: 100, scrollHeight: 300, clientHeight: 100 }
    ),
    { left: 0, top: 0 }
  );
});

test('resolveShortcutAction maps culling and compare shortcuts and ignores form inputs', () => {
  const normal = { hasSnapshot: true, compareOpen: false, blockingModalOpen: false };
  assert.deepEqual(resolveShortcutAction({ key: 'p', target: { tagName: 'BODY' } }, normal), { type: 'decide', decision: 'keep' });
  assert.deepEqual(resolveShortcutAction({ key: 'X', target: { tagName: 'DIV' } }, normal), { type: 'decide', decision: 'reject' });
  assert.deepEqual(resolveShortcutAction({ key: 'u', target: { tagName: 'BODY' } }, normal), { type: 'decide', decision: 'undecided' });
  assert.deepEqual(resolveShortcutAction({ key: 'ArrowRight', target: { tagName: 'BODY' } }, normal), { type: 'navigate', delta: 1 });
  assert.deepEqual(resolveShortcutAction({ key: ' ', code: 'Space', target: { tagName: 'BODY' } }, normal), { type: 'open_compare' });
  assert.equal(resolveShortcutAction({ key: 'p', target: { tagName: 'INPUT' } }, normal), null);
  assert.equal(resolveShortcutAction({ key: 'p', target: { tagName: 'BODY' } }, { ...normal, blockingModalOpen: true }), null);

  const compare = { hasSnapshot: true, compareOpen: true, blockingModalOpen: false };
  assert.deepEqual(resolveShortcutAction({ key: 'b', target: { tagName: 'BODY' } }, compare), { type: 'blink' });
  assert.deepEqual(resolveShortcutAction({ key: 'p', target: { tagName: 'BODY' } }, compare), { type: 'decide_compare', decision: 'keep' });
});
