const { test } = require('node:test');
const assert = require('node:assert/strict');

const {
  buildPhotosQueryParams,
  shouldTriggerSpeciesSearch,
  resolveLightboxShortcut,
  toggleSelectionSet,
} = require('../src/web/static/js/gallery.js');

test('buildPhotosQueryParams preserves all active filters and taxonomy across pagination', () => {
  const qs = buildPhotosQueryParams({
    q: '鸥',
    status: 'unverified',
    date: '20261129',
    location: '东湖',
    sort: 'confidence_asc',
    limit: 50,
    offset: 50,
    taxonomy: {
      order_sci: 'Charadriiformes',
      family_sci: 'Laridae',
    },
  });

  assert.equal(qs.get('q'), '鸥');
  assert.equal(qs.get('status'), 'unverified');
  assert.equal(qs.get('date'), '20261129');
  assert.equal(qs.get('location'), '东湖');
  assert.equal(qs.get('order_sci'), 'Charadriiformes');
  assert.equal(qs.get('family_sci'), 'Laridae');
  assert.equal(qs.get('sort'), 'confidence_asc');
  assert.equal(qs.get('limit'), '50');
  assert.equal(qs.get('offset'), '50');
});

test('shouldTriggerSpeciesSearch supports 1-character Chinese bird names', () => {
  assert.equal(shouldTriggerSpeciesSearch('鸥'), true);
  assert.equal(shouldTriggerSpeciesSearch('鹰'), true);
  assert.equal(shouldTriggerSpeciesSearch(' '), false);
  assert.equal(shouldTriggerSpeciesSearch(''), false);
});

test('resolveLightboxShortcut handles navigation keys and ignores form inputs or edit modal', () => {
  assert.equal(resolveLightboxShortcut({ key: 'ArrowLeft', target: { tagName: 'BODY' } }, { lightboxOpen: true, editModalOpen: false }), 'prev');
  assert.equal(resolveLightboxShortcut({ key: 'ArrowRight', target: { tagName: 'BODY' } }, { lightboxOpen: true, editModalOpen: false }), 'next');
  assert.equal(resolveLightboxShortcut({ key: 'Escape', target: { tagName: 'BODY' } }, { lightboxOpen: true, editModalOpen: false }), 'close');
  assert.equal(resolveLightboxShortcut({ key: 'ArrowLeft', target: { tagName: 'INPUT' } }, { lightboxOpen: true, editModalOpen: false }), null);
  assert.equal(resolveLightboxShortcut({ key: 'ArrowLeft', target: { tagName: 'BODY' } }, { lightboxOpen: true, editModalOpen: true }), null);
  assert.equal(resolveLightboxShortcut({ key: 'ArrowRight', target: { tagName: 'BODY' } }, { lightboxOpen: false, editModalOpen: false }), null);
});

test('toggleSelectionSet updates selected IDs predictably', () => {
  let set = new Set([1, 2]);
  set = toggleSelectionSet(set, 3);
  assert.deepEqual(Array.from(set).sort(), [1, 2, 3]);
  set = toggleSelectionSet(set, 2);
  assert.deepEqual(Array.from(set).sort(), [1, 3]);
  set = toggleSelectionSet(set, 1, true);
  assert.deepEqual(Array.from(set).sort(), [1, 3]);
});

test('frontend DOM helpers never pass ternary null literals into native Element.append()', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  for (const rel of ['../src/web/static/js/gallery.js', '../src/web/static/js/admin.js']) {
    const src = fs.readFileSync(path.join(__dirname, rel), 'utf8');
    assert.doesNotMatch(src, /\.append\([^)]*\?[^)]*:\s*null/);
  }
});
