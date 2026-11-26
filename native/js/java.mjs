import fs from "node:fs";
import { javaModules } from "./java-inspect.mjs";
import { openFileCache } from "./java-cache.mjs";

const { sources, cache, bodies } = JSON.parse(fs.readFileSync(0, "utf8"));
const fileCache = cache && openFileCache(cache);
const stats = { reused: 0 };
try {
  const focus = fileCache?.focus(sources);
  let modules = focus && javaModules(sources, {sourceOffsets: true, fileCache, stats, focus});
  const partial = Boolean(modules);
  if (!partial) {
    stats.reused = 0;
    modules = javaModules(sources, {sourceOffsets: true, fileCache, stats, bodies});
  }
  // Framework linking is complete. Send only fields consumed by the Python adapter.
  for (const m of modules) {
    delete m.imports;
    delete m.style_tokens;
    for (const s of m.symbols) {
      delete s.body_identifiers;
      delete s.conditions;
      delete s.annotations;
    }
  }
  fileCache?.finish();
  process.stdout.write(JSON.stringify(cache ? { modules, reused: stats.reused, partial } : modules));
} finally {
  fileCache?.close();
}
