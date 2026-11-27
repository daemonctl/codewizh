// Resolve only files present in the indexed snapshot. Never invoke a project loader.
import path from "node:path";
import { parse } from "acorn";

const posix = path.posix;
const relative = spec => typeof spec === "string" && /^\.{1,2}(?:\/|$)/.test(spec);

function forwardingImport(source) {
  if (!source.includes("module") || !source.includes("exports") || !source.includes("require")) return null;
  try {
    const tree = parse(source, { ecmaVersion: "latest", sourceType: "script" });
    const body = tree.body.filter(s => s.type !== "EmptyStatement" && !s.directive);
    if (body.length !== 1 || body[0].type !== "ExpressionStatement") return null;
    const e = body[0].expression;
    if (e.type === "AssignmentExpression" && e.operator === "=" &&
        e.left.type === "MemberExpression" && !e.left.computed &&
        e.left.object.name === "module" && e.left.property.name === "exports" &&
        e.right.type === "CallExpression" && e.right.callee.name === "require" &&
        e.right.arguments.length === 1 && typeof e.right.arguments[0].value === "string") {
      return e.right.arguments[0].value;
    }
  } catch { /* The language worker reports syntax errors separately. */ }
  return null;
}

export function commonJsPackages(sources) {
  const manifests = new Map();
  const entries = new Set();
  const forwards = new Map();
  for (const [file, source] of Object.entries(sources)) {
    if (posix.basename(file) !== "package.json") continue;
    try { manifests.set(posix.dirname(file), JSON.parse(source)); }
    catch { manifests.set(posix.dirname(file), null); }
  }
  const has = file => Object.hasOwn(sources, file);
  function asFile(base) {
    if (has(base)) return base;
    return [".js", ".json", ".node"].map(ext => base + ext).find(has);
  }
  function asDirectory(dir) {
    const manifest = manifests.get(dir);
    if (manifest === null) return null;
    const main = manifest?.main;
    if (typeof main === "string" && main) {
      if (posix.isAbsolute(main)) return null;
      const base = posix.join(dir, main);
      const inside = posix.relative(dir, base);
      if (inside === ".." || inside.startsWith("../")) return null;
      const target = asFile(base) || asFile(posix.join(base, "index"));
      if (target) return target;
    }
    return asFile(posix.join(dir, "index")) || null;
  }
  for (const [dir, manifest] of manifests) {
    if (manifest?.name !== "express") continue;
    const entry = asDirectory(dir);
    if (entry && /\.(?:c|m)?js$/.test(entry)) entries.add(entry);
  }
  function resolveRelative(file, spec) {
    if (!relative(spec)) return null;
    const base = posix.join(posix.dirname(file), spec);
    if (base === ".." || base.startsWith("../")) return null;
    const fileMatch = !spec.endsWith("/") && asFile(base);
    return fileMatch || asDirectory(posix.normalize(base).replace(/\/$/, ""));
  }
  function isExpress(file, spec) {
    const seen = new Set();
    while (relative(spec)) {
      const dest = resolveRelative(file, spec);
      if (!dest || seen.has(dest) || seen.size >= 24) return false;
      if (entries.has(dest)) return true;
      if (!forwards.has(dest)) forwards.set(dest, forwardingImport(sources[dest]));
      seen.add(dest);
      file = dest;
      spec = forwards.get(dest);
    }
    return spec === "express";
  }
  return { resolveRelative, isExpress };
}
