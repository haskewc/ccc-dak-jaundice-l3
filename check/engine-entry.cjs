// Entry point for docs/vendor/cql-engine.js: the same CQL engine the tests use, bundled for the browser.
// Build: (cd check && npx esbuild@0.28.2 engine-entry.cjs --bundle --minify --platform=browser --format=iife \
//          --alias:fs=./empty.cjs --alias:timers=timers-browserify --alias:stream=stream-browserify --inject:./node-globals.js --outfile=../docs/vendor/cql-engine.js)
const cql = require('cql-execution');
const cqlfhir = require('cql-exec-fhir');
globalThis.CQLEngine = { cql, cqlfhir };
