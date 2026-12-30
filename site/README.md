# SaddleBench website

Static page served by GitHub Pages (`.github/workflows/pages.yml` publishes this folder).

- `index.html`, `style.css`, `app.js`: the page. Upload, file checks and the results table run in the browser.
- `data/structures.js`: the 20 structures (titles, atoms, cells, pictures). No reference saddles.
- `downloads/saddlebench20_minima.zip`: the starting minima and `structures.csv`.
- `config.js`: `scoreUrl` is where the Score button sends files (the scoring server). Empty until it exists.

The reference saddles are never in this folder. A local preview that scores in the browser needs
`data/preview_key.js` and `config.preview.js` copied in as `config.js`; both are git-ignored.
