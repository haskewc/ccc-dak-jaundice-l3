// Execute the generated ELM against every test case of one table and record what fired.
// Usage: node check/run_cql.mjs <key>  (after npm install in check/)
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import cql from 'cql-execution';
import cqlfhir from 'cql-exec-fhir';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const read = (p) => JSON.parse(fs.readFileSync(path.join(root, p), 'utf8'));

const key = process.argv[2];
const { now, cases, library } = read(`build/${key}/cases.json`);
const elm = read(`output/elm/${library}.json`);
const helpers = read('output/elm/FHIRHelpers.json');
const lib = new cql.Library(elm, new cql.Repository({ FHIRHelpers: helpers }));
const d = new Date(now);
const execTime = new cql.DateTime(d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate(),
  d.getUTCHours(), d.getUTCMinutes(), 0, 0, 0);

const results = [];
for (const c of cases) {
  const source = cqlfhir.PatientSource.FHIRv401();
  source.loadBundles([c.bundle]);
  const res = await new cql.Executor(lib).exec(source, execTime);
  const pr = Object.values(res.patientResults)[0];
  results.push({
    id: c.id,
    rules: (pr['Rules fired'] || []).slice().sort(),
    outputs: (pr['Classifications'] || []).map((x) => `${x.code} ${x.display}`).sort(),
    ageHours: pr['Age in hours'] ?? null,
  });
}
fs.writeFileSync(path.join(root, `build/${key}/actual.json`), JSON.stringify(results, null, 1));
console.log(`${key}: executed ${results.length} cases`);
