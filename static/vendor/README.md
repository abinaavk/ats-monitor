# Vendored browser libraries

Served by the Monitor itself instead of a public CDN: the Monitor opens root terminals, so a compromised or hijacked CDN
must never be able to run code on this page. Each file is unmodified, from the npm registry tarball, checked against the
registry's published `dist.integrity` (sha512) before it was copied here.

| File | Package | Version | License |
|---|---|---|---|
| `xterm.js`, `xterm.css` | `xterm` (lib/, css/) | 5.3.0 | MIT (`xterm.LICENSE`) |
| `xterm-addon-fit.js` | `xterm-addon-fit` (lib/) | 0.8.0 | MIT (`xterm-addon-fit.LICENSE`) |
| `socket.io.min.js` | `socket.io-client` (dist/) | 4.7.2 | MIT (`socket.io-client.LICENSE`) |

To update one: download `https://registry.npmjs.org/<package>/-/<package>-<version>.tgz`, compare
`sha512-$(openssl dgst -sha512 -binary <file>.tgz | base64 -w0)` with `dist.integrity` from
`https://registry.npmjs.org/<package>/<version>`, then copy the same paths and change the table above.
