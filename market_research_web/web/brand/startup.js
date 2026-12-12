(() => {
  const startup = document.getElementById('startup');
  const message = document.getElementById('startup-message');
  const retry = document.getElementById('retry');
  const view = new URLSearchParams(location.search).get('view');
  if (view === 'admin') message.textContent = 'Opening your dashboard…';
  if (view === 'registration') message.textContent = 'Opening student registration…';

  function delayed() {
    if (!startup.isConnected) return;
    startup.classList.add('delayed');
    message.textContent = 'This is taking longer than expected. Check your connection or try again.';
    retry.hidden = false;
  }

  retry.addEventListener('click', () => location.reload());
  const timer = setTimeout(delayed, 20000);
  window.addEventListener('ithute-startup-error', delayed);
  window.addEventListener('flutter-first-frame', () => {
    clearTimeout(timer);
    window.removeEventListener('ithute-startup-error', delayed);
    startup.remove();
  }, { once: true });

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.getRegistrations()
      .then(registrations => Promise.all(registrations
        .filter(r => new URL(r.scope).pathname === '/research/')
        .map(r => r.unregister())))
      .catch(() => {});
  }
})();
