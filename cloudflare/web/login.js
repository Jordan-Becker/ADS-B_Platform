'use strict';

const password = document.getElementById('password');
const reveal = document.getElementById('reveal');

if (new URLSearchParams(location.search).get('error') === '1') {
  document.getElementById('login-error').hidden = false;
  password.setAttribute('aria-invalid', 'true');
  password.setAttribute('aria-describedby', 'login-error');
  password.oninput = () => {
    password.removeAttribute('aria-invalid');
    password.removeAttribute('aria-describedby');
    document.getElementById('login-error').hidden = true;
  };
}

reveal.hidden = false;
reveal.onclick = () => {
  const visible = password.type === 'password';
  password.type = visible ? 'text' : 'password';
  reveal.textContent = visible ? 'Hide' : 'Show';
};
password.form.onsubmit = () => {
  password.type = 'password';
  reveal.textContent = 'Show';
};
