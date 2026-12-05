import { test } from 'node:test';
import assert from 'node:assert/strict';
import { SessionClient } from '../src/app/session-client.ts';

const session = (authenticated, csrfToken) => Response.json({authenticated,username:authenticated?'owner':'',csrfToken});
const fakeTransport = responses => {
  const calls = [];
  const transport = async (...args) => {
    calls.push(args);
    const next = responses.shift();
    assert.ok(next, 'Unexpected HTTP request');
    return next;
  };
  return {calls,transport};
};

test('login fetches CSRF and refreshes it before subsequent writes', async () => {
  const fake = fakeTransport([session(false,'before'),new Response(null,{status:204}),session(true,'after'),new Response(null,{status:204})]);
  let current;
  const client = new SessionClient(value => current = value,fake.transport);
  await client.login('owner','test-only-password');
  assert.equal(current.authenticated,true);
  assert.equal(fake.calls[1][1].headers['X-XSRF-TOKEN'],'before');
  assert.equal(fake.calls[1][1].credentials,'same-origin');
  assert.equal(fake.calls[1][1].body.get('password'),'test-only-password');
  await client.request('/datasets/download',{label:'test'});
  assert.equal(fake.calls[3][1].headers['X-XSRF-TOKEN'],'after');
});

test('401 clears private session state and produces a bounded error', async () => {
  const fake = fakeTransport([session(true,'token'),new Response('Unauthorized',{status:401})]);
  let current;
  const client = new SessionClient(value => current = value,fake.transport);
  await client.refreshSession();
  await assert.rejects(client.request('/accounts'),/Request failed \(401\)/);
  assert.equal(current,null);
});

test('non-authenticated HTML success is not mistaken for successful login', async () => {
  const fake = fakeTransport([session(false,'token'),new Response('<html>Login</html>',{status:200})]);
  const client = new SessionClient(()=>{},fake.transport);
  await assert.rejects(client.login('owner','test-only-password'),/Sign-in failed/);
});

test('logout posts CSRF and replaces owner state with an anonymous session', async () => {
  const fake = fakeTransport([session(true,'token'),new Response(null,{status:204}),session(false,'new-token')]);
  let current;
  const client = new SessionClient(value => current = value,fake.transport);
  await client.refreshSession();
  await client.logout();
  assert.equal(fake.calls[1][0],'/api/logout');
  assert.equal(fake.calls[1][1].headers['X-XSRF-TOKEN'],'token');
  assert.equal(current.authenticated,false);
});
