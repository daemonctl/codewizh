// Lightweight ESTree path for ordinary JS. JSX, type settings and unsupported
// module patterns are routed to the full TypeScript program by the caller.
import fs from "node:fs";
import path from "node:path";
import { parse } from "acorn";
import { analyze } from "eslint-scope";
import {commonJsPackages} from "./commonjs-packages.mjs";

const sources = JSON.parse(fs.readFileSync(0, "utf8")).sources;
const commonJs = commonJsPackages(sources);
const units = new Map(),
  names = new WeakMap(),
  variables = new WeakMap(),
  parent = new WeakMap();
const registrations = [],
  mounts = [],
  roots = new Set(),
  routers = new Set(),
  unknownMounts = new Set();
let fallback = false;
const refkey = (t) => JSON.stringify(t);
const prop = (n) =>
  n?.computed
    ? n.property?.type === "Literal"
      ? n.property.value
      : null
    : n?.property?.name;
const str = (n) =>
  n?.type === "Literal" && typeof n.value === "string" ? n.value : null;
const required = (n) =>
  n?.type === "CallExpression" &&
  n.callee?.type === "Identifier" &&
  n.callee.name === "require" &&
  !variables.get(n.callee)?.defs?.length &&
  n.arguments.length === 1
    ? str(n.arguments[0])
    : null;
const exprName = (n, s) => s.slice(n.start, n.end).slice(0, 160);
function children(n, visit) {
  for (const v of Object.values(n)) {
    if (Array.isArray(v)) {
      for (const child of v) if (child?.type) visit(child);
    } else if (v?.type) visit(v);
  }
}
function resolve(file, spec) {
  if (!spec?.startsWith(".")) return null;
  const target = commonJs.resolveRelative(file, spec);
  if (target && units.has(target)) return target;
  const b = path.posix.join(path.posix.dirname(file), spec);
  return (
    ["", ".js", ".mjs", ".cjs", "/index.js", "/index.mjs", "/index.cjs"]
      .map((ext) => b + ext)
      .find((p) => units.has(p)) || null
  );
}
function writable(v) {
  return (
    !v ||
    v.defs.length !== 1 ||
    v.references.some((r) => r.isWrite() && !r.init)
  );
}
function classFor(n) {
  for (let owner = parent.get(n); owner; owner = parent.get(owner))
    if (owner.type === "ClassDeclaration" || owner.type === "ClassExpression")
      return owner;
  return null;
}
function exported(u, key, depth) {
  const n = u?.exports.get(key);
  if (!n || depth > 12 || u.dirtyExports) return [];
  if (n.type === "ObjectExpression" && key === "default") return [];
  return target(u, n, depth + 1);
}
function moduleOf(u, n) {
  const direct = required(n);
  if (direct) return resolve(u.file, direct);
  if (n?.type !== "Identifier") return null;
  const v = variables.get(n);
  if (writable(v)) return null;
  const d = v.defs[0];
  if (
    d.type === "ImportBinding" &&
    ["ImportNamespaceSpecifier", "ImportDefaultSpecifier"].includes(d.node.type)
  )
    return resolve(u.file, d.parent.source.value);
  return d.type === "Variable" && d.node.id.type === "Identifier"
    ? resolve(u.file, required(d.node.init))
    : null;
}
function target(u, n, depth = 0) {
  if (!n || depth > 12) return [];
  if (names.has(n)) return [names.get(n)];
  if (n.type === "MemberExpression") {
    const key = prop(n);
    if (!key) return [];
    if (n.object.type === "ThisExpression") {
      const cls = classFor(n);
      const el =
        cls?.body.body.filter(
          (m) => m.key?.name === key && m.kind === "method",
        ) || [];
      return el.length === 1 && names.has(el[0].value)
        ? [names.get(el[0].value)]
        : [];
    }
    return exported(units.get(moduleOf(u, n.object)), key, depth);
  }
  const spec = required(n);
  if (spec) return exported(units.get(resolve(u.file, spec)), "default", depth);
  if (n.type !== "Identifier") return [];
  const v = variables.get(n);
  if (writable(v)) return [];
  const d = v.defs[0],
    decl = d.node;
  if (names.has(decl)) return [names.get(decl)];
  if (d.type === "ImportBinding") {
    const key = decl.imported?.name || "default";
    return exported(
      units.get(resolve(u.file, d.parent.source.value)),
      key,
      depth,
    );
  }
  if (d.type === "Variable" && decl.id.type === "ObjectPattern") {
    const pattern = decl.id.properties.find((p) => p.value?.name === n.name);
    return exported(
      units.get(resolve(u.file, required(decl.init))),
      pattern?.key?.name,
      depth,
    );
  }
  if (d.type === "Variable") return target(u, decl.init, depth + 1);
  return [];
}
function addExport(u, key, value) {
  if (u.exports.has(key)) {
    u.dirtyExports = true;
    return;
  }
  u.exports.set(key, value);
}
function moduleBinding(n) {
  if (
    n?.type === "MemberExpression" &&
    n.object.type === "Identifier" &&
    n.object.name === "module" &&
    prop(n) === "exports"
  )
    return "default";
  if (n?.type !== "MemberExpression") return null;
  if (
    (n.object.type === "Identifier" && n.object.name === "exports") ||
    moduleBinding(n.object) === "default"
  )
    return prop(n);
  return null;
}
function expressFactory(u, n) {
  if (commonJs.isExpress(u.file, required(n))) return "express";
  if (
    n?.type === "MemberExpression" &&
    prop(n) === "Router" &&
    expressFactory(u, n.object) === "express"
  )
    return "Router";
  if (n?.type !== "Identifier") return null;
  const v = variables.get(n);
  if (writable(v)) return null;
  const d = v.defs[0];
  if (d.type === "ImportBinding" && commonJs.isExpress(u.file, d.parent.source.value))
    return d.node.imported?.name || "express";
  if (d.type === "Variable" && commonJs.isExpress(u.file, required(d.node.init))) {
    if (d.node.id.type === "Identifier") return "express";
    const key = d.node.id.properties?.find((p) => p.value?.name === n.name);
    return key?.key?.name || null;
  }
  return null;
}
function routerRef(u, n, depth = 0) {
  if (!n || depth > 10) return null;
  if (n.type === "Identifier") {
    const v = variables.get(n);
    if (writable(v)) return null;
    const key = refkey([u.file, v.name]);
    if (routers.has(key)) return key;
  }
  const other = units.get(moduleOf(u, n));
  if (other && !other.dirtyExports)
    return routerRef(other, other.exports.get("default"), depth + 1);
  return null;
}
for (const [file, source] of Object.entries(sources)) {
  if (!/\.(?:js|cjs|mjs)$/.test(file)) continue;
  let tree, scopes;
  try {
    const options = {
      ecmaVersion: "latest",
      locations: true,
      ranges: true,
      allowHashBang: true,
    };
    try {
      tree = parse(source, { ...options, sourceType: "module" });
    } catch {
      tree = parse(source, {
        ...options,
        sourceType: "script",
        allowReturnOutsideFunction: true,
      });
    }
    scopes = analyze(tree, {
      ecmaVersion: 2024,
      sourceType: tree.sourceType,
      optimistic: false,
      ignoreEval: false,
      nodejsScope: tree.sourceType === "script",
      fallback: "iteration",
    });
  } catch {
    fallback = true;
    break;
  }
  const u = {
    file,
    source,
    tree,
    exports: new Map(),
    dirtyExports: false,
    sites: [],
    symbols: [],
    references: [],
    routes: [],
    diagnostics: [],
  };
  units.set(file, u);
  for (const scope of scopes.scopes)
    for (const v of scope.variables) {
      for (const id of v.identifiers) variables.set(id, v);
      for (const ref of v.references) variables.set(ref.identifier, v);
    }
  const counters = new Map(),
    isTest = /(?:\.test\.|\.spec\.|(?:^|\/)(?:tests?|__tests__)\/)/i.test(file);
  function visit(n, p, owner = "<module>") {
    if (p) parent.set(n, p);
    const q = (name) => (owner === "<module>" ? name : owner + "." + name);
    const callable = [
      "FunctionDeclaration",
      "FunctionExpression",
      "ArrowFunctionExpression",
    ].includes(n.type);
    const cls = ["ClassDeclaration", "ClassExpression"].includes(n.type);
    if (callable || cls) {
      let name =
        n.id?.name ||
        (p?.type === "VariableDeclarator"
          ? p.id.name
          : p?.type === "MethodDefinition" || p?.type === "Property"
            ? p.key.name
            : null);
      if (!name && p?.type === "ExportDefaultDeclaration") name = "default";
      if (!name && p?.type === "AssignmentExpression")
        name = exprName(p.left, source);
      if (!name) {
        const role =
            p?.type === "CallExpression"
              ? exprName(p.callee, source)
              : "anonymous",
          k = owner + "|" + role;
        const count = (counters.get(k) || 0) + 1;
        counters.set(k, count);
        name = "<" + role + "#" + count + ">";
      }
      const qual = q(name);
      const kind = cls
        ? "class"
        : p?.type === "MethodDefinition"
          ? "method"
          : "function";
      const s = {
        qualified: qual,
        name:
          !n.id?.name && p?.type === "AssignmentExpression"
            ? prop(p.left) || name
            : name,
        kind,
        line: n.loc.start.line,
        end: n.loc.end.line,
        signature: (n.params || [])
          .map((param) => exprName(param, source))
          .join(","),
        test: !cls && isTest,
      };
      names.set(n, [file, qual]);
      if (p?.type === "VariableDeclarator") names.set(p, [file, qual]);
      u.symbols.push(s);
      owner = qual;
    }
    if (n.type === "VariableDeclarator" && n.id.type === "Identifier") {
      const stmt = parent.get(p);
      if (
        (stmt?.type === "Program" || stmt?.type === "ExportNamedDeclaration") &&
        ![
          "ArrowFunctionExpression",
          "FunctionExpression",
          "ClassExpression",
        ].includes(n.init?.type)
      )
        u.symbols.push({
          qualified: n.id.name,
          name: n.id.name,
          kind: "variable",
          line: n.loc.start.line,
          end: n.loc.end.line,
          signature: "",
          test: false,
        });
      if (n.init?.type === "CallExpression") {
        const type = expressFactory(u, n.init.callee);
        if (type) {
          const key = refkey([file, n.id.name]);
          routers.add(key);
          if (type === "express") roots.add(key);
        }
      }
    }
    if (n.type === "ExportNamedDeclaration") {
      if (
        n.source ||
        (n.declaration?.type === "VariableDeclaration" &&
          n.declaration.declarations.some((d) => d.id.type !== "Identifier"))
      )
        fallback = true;
      if (n.declaration?.id) addExport(u, n.declaration.id.name, n.declaration);
      for (const d of n.declaration?.declarations || [])
        if (d.id.name) addExport(u, d.id.name, d.init);
      for (const s of n.specifiers) addExport(u, s.exported.name, s.local);
    }
    if (n.type === "ExportDefaultDeclaration")
      addExport(u, "default", n.declaration);
    if (n.type === "ExportAllDeclaration") fallback = true;
    if (n.type === "AssignmentExpression") {
      const key = moduleBinding(n.left);
      if (key) {
        if (
          owner !== "<module>" ||
          p?.type !== "ExpressionStatement" ||
          parent.get(p)?.type !== "Program" ||
          n.operator !== "="
        )
          u.dirtyExports = true;
        addExport(u, key, n.right);
        if (key === "default" && n.right.type === "ObjectExpression") {
          for (const e of n.right.properties) {
            if (e.type !== "Property" || e.computed) {
              u.dirtyExports = true;
              break;
            }
            addExport(u, e.key.name || e.key.value, e.value);
          }
        }
        if (
          key === "default" &&
          ["FunctionExpression", "ArrowFunctionExpression"].includes(
            n.right.type,
          )
        )
          fallback = true;
      }
    }
    if (n.type === "CallExpression") u.sites.push([n, owner]);
    children(n, (child) => visit(child, n, owner));
  }
  visit(tree, null);
}
if (!fallback)
  for (const u of units.values())
    for (const [n, owner] of u.sites) {
      const callee = n.callee;
      let verb;
      if (callee.type === "Identifier" && callee.name === "fetch" && !variables.get(callee)?.defs?.length) {
        const opts = n.arguments[1];
        verb = opts ? "?" : "GET";
        if (opts?.type === "ObjectExpression" && opts.properties.every(p => p.type === "Property" && !p.computed)) {
          const method = opts.properties.filter(p => (p.key.name ?? p.key.value) === "method").at(-1);
          verb = method ? str(method.value) ?? "?" : "GET";
        }
      } else if (callee.type === "MemberExpression") {
        const receiver = variables.get(callee.object);
        const def = receiver?.defs?.[0];
        if (!writable(receiver) && (required(def?.node?.init) === "axios" ||
            def?.node?.type === "ImportDefaultSpecifier" && def.parent.source.value === "axios") &&
            /^(get|post|put|patch|delete|head|options)$/.test(prop(callee))) verb = prop(callee);
      }
      const arg = n.arguments[0];
      let url = str(arg);
      if (verb && arg?.type === "TemplateLiteral" && arg.expressions.every(e=>e.type==="Identifier")) {
        url=arg.quasis.map((q,i)=>(q.value.cooked ?? "")+(arg.expressions[i] ? "{"+arg.expressions[i].name+"}" : "")).join("");
      }
      if (verb) u.references.push({owner,label:verb.toUpperCase()+" "+(url ?? "?"),
        line:n.loc.start.line,targets:[],rule:"javascript_http_client",kind:"http_request"});
      const targets = target(u, n.callee);
      u.references.push({
        owner,
        label: exprName(n.callee, u.source),
        line: n.loc.start.line,
        targets,
        rule: "ecmascript_lexical_declaration",
        kind: "calls",
      });
      if (n.callee.type !== "MemberExpression") continue;
      const id = routerRef(u, n.callee.object),
        method = prop(n.callee)?.toLowerCase?.();
      if (!id) continue;
      if (owner !== "<module>") {
        if (
          method === "use" ||
          /^(get|post|put|delete|patch|all)$/.test(method)
        )
          fallback = true;
        continue;
      }
      const args = n.arguments,
        line = n.loc.start.line;
      if (method === "use") {
        const child = routerRef(u, args.at(-1));
        if (child) {
          const prefix = args.length === 1 ? "" : str(args[0]);
          if (prefix === null) unknownMounts.add(child);
          else mounts.push({ child, parent: id, prefix, file: u.file, line });
        }
      } else if (
        /^(get|post|put|delete|head|patch|options|all)$/.test(method) &&
        str(args[0])?.startsWith("/")
      ) {
        registrations.push({
          id,
          method: method.toUpperCase(),
          path: str(args[0]),
          u,
          line,
          targets: target(u, args.at(-1)),
        });
      }
    }
function prefixes(id, seen = new Set()) {
  if (seen.has(id) || seen.size > 12 || unknownMounts.has(id)) return [];
  if (roots.has(id)) return [{ prefix: "", support: [] }];
  const found = [];
  for (const m of mounts.filter((edge) => edge.child === id))
    for (const parent of prefixes(m.parent, new Set([...seen, id]))) {
      found.push({
        prefix: parent.prefix.replace(/\/$/, "") + m.prefix,
        support: [
          ...parent.support,
          {
            file: m.file,
            line: m.line,
            prefix: m.prefix,
            basis: "express_static_mount",
          },
        ],
      });
      if (found.length > 20) return [];
    }
  return found;
}
for (const r of registrations) {
  const chain = prefixes(r.id);
  for (const step of chain.length ? chain : [null]) {
    const name =
      r.method + " " + (step?.prefix || "").replace(/\/$/, "") + r.path;
    r.u.routes.push({
      key: name + " @" + r.line,
      name,
      line: r.line,
      targets: step ? r.targets : [],
      support: step?.support || [],
      rule: step ? "express_static_mount" : "express_mount_unresolved",
    });
  }
}
const results = [...units.values()].map(
  ({ file, symbols, references, routes, diagnostics }) => ({
    file,
    symbols,
    references,
    routes,
    diagnostics,
  }),
);
process.stdout.write(JSON.stringify(fallback ? { fallback: true } : results));
