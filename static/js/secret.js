'use strict';
// A box for a secret that is not this Monitor's password: a token, a key, a passphrase. A password box would be filled in by the browser with the
// password it keeps for this address, and saved over it. So these are text boxes whose letters are dots (.secret in rules.css), which no browser and
// no password manager takes for a sign-in.
window.ATS_SECRET = 'type="text" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" data-1p-ignore data-bwignore data-lpignore="true" data-form-type="other"';
window.atsSecret = input => {
    input.type = 'text'; input.classList.add('secret'); input.spellcheck = false;
    for (const [name, value] of [['autocomplete', 'off'], ['autocapitalize', 'off'], ['autocorrect', 'off'], ['data-1p-ignore', ''], ['data-bwignore', ''], ['data-lpignore', 'true'], ['data-form-type', 'other']]) input.setAttribute(name, value);
    return input;
};
document.querySelectorAll('input[data-secret]').forEach(atsSecret);          // the ones in the page itself
