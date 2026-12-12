'use strict';

const login = document.getElementById('login');
const change = document.getElementById('change');
const active = document.getElementById('active');
const logout = document.getElementById('logout');
const message = document.getElementById('status');

function report(text, error = false) {
  message.classList.toggle('error', error);
  message.textContent = text;
}

function showView(panel) {
  for (const view of [login, change, active]) view.hidden = view !== panel;
  logout.hidden = panel === login;
  for (const form of [login, change]) form.reset();
  if (panel === change) change.querySelector('h1').focus();
  if (panel === login) login.elements.email.focus();
}

function addRevealButton(input) {
  const button = document.getElementById('reveal').content.firstElementChild.cloneNode(true);
  const name = input.labels[0].textContent.toLowerCase();
  const icon = button.querySelector('use');
  function reveal(visible) {
    input.type = visible ? 'text' : 'password';
    button.setAttribute('aria-label', (visible ? 'Hide ' : 'Show ') + name);
    icon.setAttribute('href', visible ? '#eye-off' : '#eye');
  }
  button.setAttribute('aria-controls', input.id);
  button.addEventListener('click', () => reveal(input.type === 'password'));
  input.form.addEventListener('reset', () => reveal(false));
  reveal(false);
  input.after(button);
}

async function request(path, body) {
  const response = await fetch('/api/market-research/admin/' + path, {
    method: body ? 'POST' : 'GET',
    credentials: 'same-origin',
    cache: 'no-store',
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (response.ok) return response.json();
  if (response.status === 429) throw new Error('Too many attempts. Please try again later.');
  if (response.status === 401) {
    throw new Error(path === 'login'
      ? 'Check your email address and password and try again.'
      : 'Check your current password. If your session expired, sign out and sign in again.');
  }
  if (path === 'password' && response.status === 422) {
    throw new Error('Choose a different password with at least 12 characters and no more than 72 bytes.');
  }
  throw new Error('Your request could not be completed. Please try again.');
}

// Disregard a slow initial session check once a sign-in has been submitted.
let submitted = false;
async function perform(path, body, progress) {
  submitted = true;
  const controls = document.querySelectorAll('button[type="submit"], #logout');
  if (Array.from(controls).some(button => button.disabled)) return;
  controls.forEach(button => { button.disabled = true; });
  report(progress);
  try {
    const data = await request(path, body);
    report('');
    if (path === 'logout') {
      showView(login);
      report('Signed out.');
    } else if (data.must_change_password) {
      showView(change);
    } else {
      login.reset();
      change.reset();
      window.location.assign('/research/?view=admin');
    }
  } catch (error) {
    report(error instanceof TypeError ? 'Check your connection and try again.' : error.message, true);
  } finally {
    controls.forEach(button => { button.disabled = false; });
  }
}

document.querySelectorAll('input[type="password"]').forEach(addRevealButton);
login.addEventListener('submit', event => {
  event.preventDefault();
  perform('login', Object.fromEntries(new FormData(login)), 'Signing in…');
});
change.addEventListener('submit', event => {
  event.preventDefault();
  const { current_password, new_password, confirm } = Object.fromEntries(new FormData(change));
  if (new_password !== confirm) {
    report('Passwords do not match.', true);
    change.elements.confirm.focus();
    return;
  }
  perform('password', { current_password, new_password }, 'Updating password…');
});
logout.addEventListener('click', () => perform('logout', {}, 'Signing out…'));
document.querySelectorAll('button[type="submit"]').forEach(button => { button.disabled = false; });
request('session').then(session => {
  if (!submitted) showView(session.must_change_password ? change : active);
}).catch(() => {
  // A visitor without a session already sees the login form.
});
