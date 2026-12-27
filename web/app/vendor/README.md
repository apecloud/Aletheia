# Browser dependencies

The API server serves these files directly so a fresh browser can start the app without reaching a CDN. Use a new versioned directory and update `index.html` when upgrading a dependency. Browsers cache the versioned JavaScript URLs for one year.

| npm package | Version | Distribution file |
| --- | --- | --- |
| react | 18.3.1 | umd/react.production.min.js |
| react-dom | 18.3.1 | umd/react-dom.production.min.js |
| @babel/standalone | 7.26.10 | babel.min.js |

Each directory includes the upstream license. The Babel distribution omits the trailing reference to the optional source map.
