"""Exercise the actual modal submission controller while its request is pending."""
from pathlib import Path
import shutil
import subprocess

import pytest


def test_correction_feedback_success_failure_and_duplicate_clicks():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node required for modal JavaScript checks')
    gallery_js = Path(__file__).resolve().parents[1] / 'src/web/static/js/gallery.js'
    index_html = Path(__file__).resolve().parents[1] / 'src/web/templates/index.html'
    assert 'id="correction-progress"' in index_html.read_text(encoding='utf-8')
    script = r'''
const assert = require('node:assert/strict');
const { createCorrectionController } = require(process.argv[1]);

async function scenario(failure) {
  let resolve, reject, requests = 0, hidden = 0, alerts = 0, refreshed = 0, triggerFocused = 0;
  const body = {};
  const closeBtn = {};
  const progressEl = { hidden: true, style: {}, focus() {} };
  const triggerBtn = { focus() { triggerFocused++; } };
  const handlers = {};
  const dialog = {
    attrs: {},
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(n, fn) { handlers[n] = fn; },
    contains(node) { return node === triggerBtn; },
  };
  const pending = new Promise((a, b) => { resolve = a; reject = b; });
  const ctrl = createCorrectionController({
    dialog,
    body,
    closeBtn,
    progressEl,
    getActiveElement: () => triggerBtn,
    submitFn: () => {
      requests++;
      return pending;
    },
    onSuccess: async () => {
      hidden++;
      refreshed++;
    },
    onError: () => {
      alerts++;
    },
  });

  const request = ctrl.run({ mode: 'single' });
  assert.equal(progressEl.hidden, false);
  assert.equal(body.inert, true);
  assert.equal(closeBtn.disabled, true);
  assert.equal(dialog.attrs['aria-busy'], 'true');

  // Duplicate submission while busy must be ignored cleanly.
  await ctrl.run({ mode: 'single' });
  assert.equal(requests, 1);

  let blocked = false;
  handlers['hide.bs.modal']({ preventDefault() { blocked = true; } });
  assert.equal(blocked, true);

  if (failure) reject(new Error('connection lost'));
  else resolve({ ok: true });
  await request;

  assert.equal(body.inert, false);
  assert.equal(closeBtn.disabled, false);
  assert.equal(progressEl.hidden, true);
  assert.equal(dialog.attrs['aria-busy'], 'false');
  assert.equal(hidden, failure ? 0 : 1);
  assert.equal(refreshed, failure ? 0 : 1);
  assert.equal(alerts, failure ? 1 : 0);
  assert.equal(triggerFocused, failure ? 1 : 0);
}

(async () => {
  await scenario(false);
  await scenario(true);
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
'''
    subprocess.run([node, '-e', script, str(gallery_js)], check=True, capture_output=True, timeout=20)
