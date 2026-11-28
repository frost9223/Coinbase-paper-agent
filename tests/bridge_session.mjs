import assert from 'node:assert/strict';
import test from 'node:test';
import {
  REFRESH_MS, SIGNOUT_COOKIE, bridgeFailureMessage, endServerSession, keepBridgeFresh, refreshBridge, takeSignOutMarker,
} from '../static/bridge-session.js';

const clientFor = (userId = 'u1', token = 'tok') => ({
  auth: { getSession: async () => ({ data: { session: { user: { id: userId }, access_token: token } }, error: null }) },
});
const recorder = (status = 204) => {
  const calls = [];
  const fetchFn = async (path, init) => { calls.push({ path, init }); return { status, ok: status >= 200 && status < 300 }; };
  return { calls, fetchFn };
};
const fakeTimers = () => {
  const state = { fn: null, ms: null, cleared: false };
  return { state, timers: { set: (fn, ms) => { state.fn = fn; state.ms = ms; return 7; }, clear: (id) => { state.cleared = id === 7; } } };
};

test('refresh posts the fresh token and csrf to the refresh endpoint', async () => {
  const { calls, fetchFn } = recorder();
  assert.equal(await refreshBridge({ client: clientFor(), userId: 'u1', csrf: 'c1', fetchFn }), true);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, '/account/identity/refresh');
  assert.equal(calls[0].init.method, 'POST');
  assert.equal(calls[0].init.headers.Authorization, 'Bearer tok');
  assert.equal(calls[0].init.body.get('csrf'), 'c1');
  assert.equal(calls[0].init.redirect, 'error');
});

test('refresh fails closed: server refusal, network error, no session or another user', async () => {
  for (const status of [401, 403, 429, 503, 303]) {
    assert.equal(await refreshBridge({ client: clientFor(), userId: 'u1', csrf: 'c', fetchFn: recorder(status).fetchFn }), false, 'status ' + status);
  }
  const broken = async () => { throw new TypeError('network'); };
  assert.equal(await refreshBridge({ client: clientFor(), userId: 'u1', csrf: 'c', fetchFn: broken }), false);
  const { calls, fetchFn } = recorder();
  assert.equal(await refreshBridge({ client: clientFor('someone-else'), userId: 'u1', csrf: 'c', fetchFn }), false);
  const signedOut = { auth: { getSession: async () => ({ data: { session: null }, error: null }) } };
  assert.equal(await refreshBridge({ client: signedOut, userId: 'u1', csrf: 'c', fetchFn }), false);
  const failing = { auth: { getSession: async () => { throw new Error('storage'); } } };
  assert.equal(await refreshBridge({ client: failing, userId: 'u1', csrf: 'c', fetchFn }), false);
  assert.equal(calls.length, 0, 'no request goes out without the matching signed-in user');
});

test('keeper refreshes on the interval while visible and skips hidden tabs', async () => {
  const { calls, fetchFn } = recorder();
  const { state, timers } = fakeTimers();
  let visible = true;
  const keeper = keepBridgeFresh({ client: clientFor(), userId: 'u1', csrf: 'c', fetchFn, timers, isVisible: () => visible, onEnded: () => assert.fail('should not end') });
  assert.equal(state.ms, REFRESH_MS);
  assert.ok(REFRESH_MS < 300000, 'refresh comes before the five-minute server session ends');
  await state.fn();
  visible = false;
  await state.fn();
  await keeper.tick();
  assert.equal(calls.length, 1);
  visible = true;
  await keeper.tick();
  assert.equal(calls.length, 2);
});

test('keeper ends once, stops the timer and never refreshes again after a failure', async () => {
  const { calls, fetchFn } = recorder(401);
  const { state, timers } = fakeTimers();
  let ended = 0;
  const keeper = keepBridgeFresh({ client: clientFor(), userId: 'u1', csrf: 'c', fetchFn, timers, isVisible: () => true, onEnded: () => { ended += 1; } });
  await keeper.tick();
  await keeper.tick();
  await state.fn();
  assert.equal(ended, 1);
  assert.equal(state.cleared, true);
  assert.equal(calls.length, 1);
});

test('keeper does not overlap refreshes', async () => {
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  let started = 0;
  const fetchFn = async () => { started += 1; await gate; return { status: 204, ok: true }; };
  const { timers } = fakeTimers();
  const keeper = keepBridgeFresh({ client: clientFor(), userId: 'u1', csrf: 'c', fetchFn, timers, isVisible: () => true, onEnded: () => {} });
  const first = keeper.tick();
  await keeper.tick();
  release();
  await first;
  assert.equal(started, 1);
});

test('ending the server session posts csrf to logout and follows its redirect', async () => {
  const { calls, fetchFn } = recorder(200);
  assert.equal(await endServerSession({ csrf: 'c9', fetchFn }), true);
  assert.equal(calls[0].path, '/logout');
  assert.equal(calls[0].init.body.get('csrf'), 'c9');
  assert.equal(calls[0].init.redirect, 'follow');
  assert.equal('Authorization' in calls[0].init.headers, false);
  assert.equal(await endServerSession({ csrf: 'c9', fetchFn: recorder(400).fetchFn }), false);
  assert.equal(await endServerSession({ csrf: 'c9', fetchFn: async () => { throw new Error('offline'); } }), false);
});

test('the sign-out marker counts once, only by exact name, and is cleared', () => {
  const doc = { cookie: 'theme=dark; ' + SIGNOUT_COOKIE + '=1; other=2' };
  let written = '';
  Object.defineProperty(doc, 'cookie', { get: () => 'theme=dark; ' + SIGNOUT_COOKIE + '=1; other=2', set: (value) => { written = value; } });
  assert.equal(takeSignOutMarker(doc), true);
  assert.match(written, new RegExp('^' + SIGNOUT_COOKIE + '=; Max-Age=0; Path=/'));
  for (const cookie of ['', 'theme=dark', 'x_' + SIGNOUT_COOKIE + '=1', SIGNOUT_COOKIE + '=0', SIGNOUT_COOKIE + '=10']) {
    const plain = { cookie };
    assert.equal(takeSignOutMarker(plain), false, cookie);
    assert.equal(plain.cookie, cookie, 'nothing is written when the marker is absent');
  }
});

test('the default timers work in a browser, where timer functions need the window as this', () => {
  const realSet = globalThis.setInterval;
  const realClear = globalThis.clearInterval;
  const strict = (fn) => function (...args) {
    if (this !== undefined && this !== globalThis) throw new TypeError('Illegal invocation');
    return fn(...args);
  };
  globalThis.setInterval = strict(realSet);
  globalThis.clearInterval = strict(realClear);
  try {
    const keeper = keepBridgeFresh({ client: clientFor(), userId: 'u1', csrf: 'c1', onEnded() {} });
    keeper.stop();
  } finally {
    globalThis.setInterval = realSet;
    globalThis.clearInterval = realClear;
  }
});

test('failure messages say what to do for the refusals a person can fix', () => {
  assert.match(bridgeFailureMessage('sign-up', 409), /account already exists.*Link existing account/);
  assert.match(bridgeFailureMessage('sign-in', 403), /not linked.*create one from this sign-in/);
  // A hidden Apple address can never equal the account's own email, so say that instead of "Could not continue".
  assert.match(bridgeFailureMessage('link', 403), /password.*same email.*hidden Apple email/i);
  for (const action of ['link', 'sign-in', 'sign-up']) {
    assert.match(bridgeFailureMessage(action, 429), /Too many attempts/);
  }
  for (const [action, status] of [['link', 409], ['sign-up', 401], ['sign-in', 0], ['sign-in', 503]]) {
    assert.match(bridgeFailureMessage(action, status), /^Could not continue/);
  }
});
