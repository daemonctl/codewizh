import ts from "typescript";
import { incrementalPlan, moduleContext } from "./incremental.mjs";
import {nodeWeb} from "./node-web.mjs";
import {commonJsPackages} from "./commonjs-packages.mjs";
import path from "node:path";
import fs from "node:fs";
import { expressRoutes } from "./express-routes.mjs";

import { responseFields } from "./response-fields.mjs";

const request = JSON.parse(fs.readFileSync(0, "utf8"));
if (process.argv[2] === "--response-fields") {
  fs.writeFileSync(1, JSON.stringify(responseFields(request.files)));
  process.exit(0);
}
const sources = request.sources;
const commonJs = commonJsPackages(sources);
const virtual = "/codewizh/";
const allFiles = Object.keys(sources)
  .filter((f) => /\.(?:[cm]?[jt]s|[jt]sx)$/.test(f))
  .sort();
const sourcePaths = new Set(allFiles);
const paths = new Map(allFiles.map((f) => [virtual + f, sources[f]]));
const configs = Object.keys(sources)
  .filter((f) => /(?:^|\/)(?:ts|js)config\.json$/.test(f))
  .map((f) => {
    const options =
      ts.parseConfigFileTextToJson(f, sources[f]).config?.compilerOptions || {};
    return { dir: path.posix.dirname(f), options };
  })
  .sort((a, b) => b.dir.length - a.dir.length);
const packages = new Map();
for (const [file, raw] of Object.entries(sources)) {
  if (path.posix.basename(file)!=="package.json") continue;
  try {
    const pkg=JSON.parse(raw);
    if (typeof pkg.name==="string") {
      if (packages.has(pkg.name)) packages.set(pkg.name,null);
      else packages.set(pkg.name,{dir:path.posix.dirname(file),pkg});
    }
  } catch { /* An invalid manifest cannot prove a package binding. */ }
}
const bindings = new Map(allFiles.map((f) => [f, new Set()]));
function resolve(file, spec) {
  const bases = [];
  if (/\.(?:c|m)?js$/.test(file) && spec.startsWith(".")) {
    const target = commonJs.resolveRelative(file, spec);
    if (sourcePaths.has(target)) {
      bindings.get(file)?.add(target);
      return target;
    }
  }
  if (spec.startsWith("."))
    bases.push(path.posix.join(path.posix.dirname(file), spec));
  else {
    const packageName=spec.startsWith("@") ? spec.split("/").slice(0,2).join("/") : spec.split("/")[0];
    const local=packages.get(packageName);
    if (local) {
      const sub=spec.slice(packageName.length);
      const exported=local.pkg.exports;
      let dest;
      if (exported!==undefined) {
        const entry=typeof exported==="string" ? (!sub && exported) : exported?.[sub?"."+sub:"."];
        if (typeof entry==="string" && entry.startsWith("./")) dest=entry;
      } else dest=sub ? "."+sub : local.pkg.types ?? local.pkg.main ?? "./index";
      if (typeof dest==="string" && !dest.startsWith("/") && !dest.split("/").includes(".."))
        bases.push(path.posix.join(local.dir,dest));
    }
    const config = configs.find(
      (c) => c.dir === "." || file.startsWith(c.dir + "/"),
    );
    const options = config?.options || {};
    for (const [pattern, dests] of Object.entries(options.paths || {})) {
      const parts = pattern.split("*");
      if (
        parts.length === 1
          ? pattern !== spec
          : !spec.startsWith(parts[0]) || !spec.endsWith(parts[1])
      )
        continue;
      const capture =
        parts.length === 1
          ? ""
          : spec.slice(parts[0].length, spec.length - parts[1].length);
      if (Array.isArray(dests))
        for (const dest of dests)
          if (typeof dest === "string")
            bases.push(
              path.posix.join(
                config.dir,
                options.baseUrl || ".",
                dest.replace("*", capture),
              ),
            );
    }
  }
  for (const base of bases)
    for (const stem of [base, base.replace(/\.m?js$/, "")])
      for (const ext of [
        "",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".mts",
        ".cts",
        "/index.ts",
        "/index.tsx",
        "/index.js",
        "/index.jsx",
      ])
        if (paths.has(virtual + stem + ext)) {
          bindings.get(file)?.add(stem + ext);
          return stem + ext;
        }
  return null;
}
const options = {
  allowJs: true,
  checkJs: true,
  noLib: true,
  noEmit: true,
  target: ts.ScriptTarget.Latest,
  module: ts.ModuleKind.ESNext,
  moduleResolution: ts.ModuleResolutionKind.Bundler,
  jsx: ts.JsxEmit.Preserve,
};
const trees = new Map();
function sourceFile(name, target = options.target) {
  if (!paths.has(name)) return undefined;
  if (!trees.has(name)) trees.set(name, ts.createSourceFile(name, paths.get(name), target, true));
  return trees.get(name);
}
const descriptions = new Map();
function describe(file) {
  if (!descriptions.has(file))
    descriptions.set(file, moduleContext(sourceFile(virtual + file), resolve, file, sourcePaths, commonJs.isExpress));
  return descriptions.get(file);
}
const plan = incrementalPlan(request.previous, request.changed, describe);
const roots = plan ? allFiles.filter((f) => plan.context.has(f)) : allFiles;
const host = {
  getSourceFile: sourceFile,
  getDefaultLibFileName: () => "no-lib.d.ts",
  writeFile() {},
  getCurrentDirectory: () => virtual,
  getDirectories: () => [],
  fileExists: (name) => paths.has(name),
  readFile: (name) => paths.get(name),
  getCanonicalFileName: (name) => name,
  useCaseSensitiveFileNames: () => true,
  getNewLine: () => "\n",
  resolveModuleNames(names, from) {
    return names.map((name) => {
      const dest = resolve(from.slice(virtual.length), name);
      return dest
        ? { resolvedFileName: virtual + dest, isExternalLibraryImport: false }
        : undefined;
    });
  },
};
const program = ts.createProgram(roots.map((f) => virtual + f), options, host);
const files = allFiles.filter((f) => program.getSourceFile(virtual + f));
const checker = program.getTypeChecker();
const declared = new Map();
const reassigned = new Set();
const sharedWrites = new Set();
const inputs = new Map();
const jsRoutes = expressRoutes(plan ? Object.fromEntries(files.map((f) => [f, sources[f]])) : sources, resolve, (file) =>
  program.getSourceFile(virtual + file), commonJs.isExpress,
);
const lineOf = (tree, pos) => tree.getLineAndCharacterOfPosition(pos).line + 1;
function fname(n) {
  if (n.name) return n.name.getText();
  if ((ts.isExportAssignment(n.parent) && !n.parent.isExportEquals) ||
      n.modifiers?.some(m => m.kind === ts.SyntaxKind.DefaultKeyword)) return "default";
  if (ts.isVariableDeclaration(n.parent)) return n.parent.name.getText();
  if (ts.isPropertyAssignment(n.parent)) return n.parent.name.getText();
  if (ts.isBinaryExpression(n.parent)) return n.parent.left.getText();
  return null;
}
for (const file of files) {
  const tree = program.getSourceFile(virtual + file);
  const u = { file, symbols: [], references: [], routes: [], diagnostics: [] };
  inputs.set(file, u);
  const counts = new Map();
  function visit(n, owner = "") {
    if (
      ts.isBinaryExpression(n) &&
      n.operatorToken.kind >= ts.SyntaxKind.FirstAssignment &&
      n.operatorToken.kind <= ts.SyntaxKind.LastAssignment &&
      ts.isIdentifier(n.left)
    ) {
      const binding = checker.getSymbolAtLocation(n.left);
      reassigned.add(binding);
      if (!binding || binding.declarations?.some((d) => d.getSourceFile() !== tree))
        sharedWrites.add(file);
    }
    if (
      ts.isVariableDeclaration(n) &&
      ts.isIdentifier(n.name) &&
      ts.isVariableStatement(n.parent.parent) &&
      ts.isSourceFile(n.parent.parent.parent) &&
      !ts.isFunctionLike(n.initializer || n)
    ) {
      u.symbols.push({
        qualified: n.name.text,
        name: n.name.text,
        kind: "variable",
        line: lineOf(tree, n.getStart(tree)),
        end: lineOf(tree, n.end - 1),
        signature: "",
        test: false,
      });
    }
    const callable = ts.isFunctionLike(n) && !!n.body;
    if (callable || ts.isClassDeclaration(n)) {
      let name = fname(n);
      if (!name && callable) {
        const role = ts.isCallExpression(n.parent)
          ? n.parent.expression.getText().slice(0, 100)
          : "anonymous";
        const next = (counts.get(owner + "|" + role) || 0) + 1;
        counts.set(owner + "|" + role, next);
        name = "<" + role + "#" + next + ">";
      }
      if (name) {
        const qual = owner ? owner + "." + name : name;
        const line = lineOf(tree, n.getStart(tree)),
          end = lineOf(tree, n.end - 1);
        const kind = ts.isClassDeclaration(n)
          ? "class"
          : ts.isMethodDeclaration(n)
            ? "method"
            : "function";
        const isTest =
          /(?:\.test\.|\.spec\.|(?:^|\/)(?:tests?|__tests__)\/)/i.test(file);
        u.symbols.push({
          qualified: qual,
          name:
            !n.name &&
            ts.isBinaryExpression(n.parent) &&
            ts.isPropertyAccessExpression(n.parent.left)
              ? n.parent.left.name.text
              : name,
          kind,
          line,
          end,
          signature: (n.parameters || []).map((p) => p.getText()).join(","),
          test: kind !== "class" && isTest,
        });
        declared.set(n, [file, qual]);
        if (
          ts.isVariableDeclaration(n.parent) ||
          ts.isPropertyAssignment(n.parent) ||
          (ts.isExportAssignment(n.parent) && !n.parent.isExportEquals)
        )
          declared.set(n.parent, [file, qual]);
        if (
          ts.isBinaryExpression(n.parent) &&
          n.parent.right === n &&
          ts.isPropertyAccessExpression(n.parent.left)
        ) {
          declared.set(n.parent, [file, qual]);
          declared.set(n.parent.left, [file, qual]);
        }
        owner = qual;
      }
    }
    ts.forEachChild(n, (child) => visit(child, owner));
  }
  visit(tree);
  for (const d of tree.parseDiagnostics)
    u.diagnostics.push({
      line: lineOf(tree, d.start || 0),
      reason: "javascript_parse_failed",
    });
}
// A new write to a global binding can invalidate callers outside the import graph.
if (plan && [...sharedWrites].some((file) => plan.affected.has(file))) {
  fs.writeFileSync(1, JSON.stringify({ retry_full: true }));
  process.exit(0);
}
function targets(expr) {
  const slot = ts.isPropertyAccessExpression(expr) ? expr.name : expr;
  let sym = checker.getSymbolAtLocation(slot);
  if (sym?.flags & ts.SymbolFlags.Alias) sym = checker.getAliasedSymbol(sym);
  const direct = (sym?.declarations || [])
    .map((d) => declared.get(d))
    .filter(Boolean);
  if (direct.length) return direct;
  // Resolve a stable member binding to a literal require or awaited import.
  if (reassigned.has(sym) || sym?.declarations?.length !== 1) return [];
  for (const d of sym?.declarations || []) {
    let init, member;
    if (ts.isBindingElement(d) && ts.isVariableDeclaration(d.parent.parent)) {
      init = d.parent.parent.initializer;
      member = (d.propertyName || d.name).getText();
    } else if (
      ts.isVariableDeclaration(d) &&
      d.initializer &&
      ts.isPropertyAccessExpression(d.initializer)
    ) {
      init = d.initializer.expression;
      member = d.initializer.name.text;
    } else continue;
    if (!init) continue;
    const awaited = ts.isAwaitExpression(init);
    const call = awaited ? init.expression : init;
    if (!ts.isCallExpression(call) || !call.arguments[0] || !ts.isStringLiteral(call.arguments[0]))
      continue;
    if (awaited) {
      if (call.expression.kind !== ts.SyntaxKind.ImportKeyword || d.initializer && ts.isBindingElement(d))
        continue;
    } else {
      if (call.expression.getText() !== "require") continue;
      const shadowed = checker.getSymbolAtLocation(call.expression)?.declarations?.some(
        (decl) => decl.getSourceFile() === call.getSourceFile() &&
          (ts.isParameter(decl) || ts.isVariableDeclaration(decl) || ts.isFunctionDeclaration(decl)),
      );
      if (shadowed) continue;
    }
    const dest = resolve(
      d.getSourceFile().fileName.slice(virtual.length),
      call.arguments[0].text,
    );
    if (!dest) continue;
    const exports = checker.getSymbolAtLocation(
      program.getSourceFile(virtual + dest),
    );
    const match =
      exports &&
      checker.getExportsOfModule(exports).find((e) => e.name === member);
    if (match && match.declarations?.length === 1) {
      let exported = match;
      if (exported.flags & ts.SymbolFlags.Alias) {
        if (checker.getTypeOnlyAliasDeclaration(exported)) return [];
        exported = checker.getAliasedSymbol(exported);
      }
      const prop = exported.valueDeclaration;
      if (prop && ts.isShorthandPropertyAssignment(prop))
        exported = checker.getShorthandAssignmentValueSymbol(prop) || match;
      if (prop && ts.isPropertyAssignment(prop))
        return targetsSimple(prop.initializer);
      return (exported.declarations || [])
        .map((decl) => declared.get(decl))
        .filter(Boolean);
    }
  }
  return [];
}
function targetsSimple(expr) {
  const sym = checker.getSymbolAtLocation(expr);
  return (sym?.declarations || []).map((d) => declared.get(d)).filter(Boolean);
}
for (const file of files) {
  const tree = program.getSourceFile(virtual + file),
    u = inputs.get(file);
  function calls(n, owner = "<module>") {
    owner = declared.get(n)?.[1] || owner;
    if (ts.isJsxOpeningElement(n) || ts.isJsxSelfClosingElement(n)) {
      const tag = n.tagName;
      const intrinsic = ts.isIdentifier(tag) && ts.isIntrinsicJsxName(tag.text);
      if (!intrinsic && !ts.isJsxNamespacedName(tag)) {
        const slot = ts.isPropertyAccessExpression(tag) ? tag.name : tag;
        const binding = checker.getSymbolAtLocation(slot);
        let root = tag;
        while (ts.isPropertyAccessExpression(root)) root = root.expression;
        const rootBinding = checker.getSymbolAtLocation(root);
        const stable = [binding, rootBinding].every((s) =>
          s && !checker.getTypeOnlyAliasDeclaration(s) && !reassigned.has(s));
        u.references.push({
          owner,
          label: tag.getText().slice(0, 160),
          line: lineOf(tree, tag.getStart(tree)),
          targets: stable ? targets(tag) : [],
          rule: "typescript_jsx_component",
          kind: "calls",
        });
      }
    }
    if (ts.isCallExpression(n)) {
      const expr = n.expression;
      let verb;
      if (ts.isIdentifier(expr) && expr.text === "fetch" && !checker.getSymbolAtLocation(expr)?.declarations?.length) {
        const opts = n.arguments[1];
        verb = opts ? "?" : "GET";
        if (opts && ts.isObjectLiteralExpression(opts) && opts.properties.every(p => ts.isPropertyAssignment(p) && !ts.isComputedPropertyName(p.name))) {
          const field = opts.properties.filter(p => (p.name.text === "method")).at(-1);
          verb = field ? (ts.isStringLiteralLike(field.initializer) ? field.initializer.text : "?") : "GET";
        }
      } else if (ts.isPropertyAccessExpression(expr) && ts.isIdentifier(expr.expression)) {
        const decl = checker.getSymbolAtLocation(expr.expression)?.declarations?.[0];
        if (decl && ts.isImportClause(decl) && decl.parent.moduleSpecifier.text === "axios" &&
            /^(get|post|put|patch|delete|head|options)$/.test(expr.name.text)) verb = expr.name.text;
      }
      if (verb) {
        const url = n.arguments[0];
        let path=url && ts.isStringLiteralLike(url) ? url.text : "?";
        if (url && ts.isTemplateExpression(url) && url.templateSpans.every(s=>ts.isIdentifier(s.expression)))
          path=url.head.text+url.templateSpans.map(s=>"{"+s.expression.text+"}"+s.literal.text).join("");
        u.references.push({owner,label:verb.toUpperCase()+" "+path,
          line:lineOf(tree,n.getStart(tree)),targets:[],rule:"typescript_http_client",kind:"http_request"});
      }
      const found = targets(n.expression);
      u.references.push({
        owner,
        label: n.expression.getText().slice(0, 160),
        line: lineOf(tree, n.getStart(tree)),
        targets: found,
        rule: "typescript_lexical_declaration",
        kind: "calls",
      });
    }
    ts.forEachChild(n, (child) => calls(child, owner));
  }
  calls(tree);
  for (const r of jsRoutes.get(file)?.routes || []) {
    const name = r.method + " " + r.path;
    const fileSymbols = inputs.get(r.handler_file || file)?.symbols || [];
    const dest = fileSymbols.filter(
      (s) => s.line === r.handler_line && (!r.handler || s.name === r.handler),
    );
    const direct =
      r.mount_resolution === "static_default_mount_chain" &&
      r.handler_binding !== "source_argument_candidate";
    u.routes.push({
      key: name + " @" + r.line,
      name,
      line: r.line,
      targets: direct
        ? dest.map((s) => [r.handler_file || file, s.qualified])
        : [],
      support: r.mount_evidence || [],
      rule: direct
        ? "express_static_mount"
        : "express_mount_or_handler_unresolved",
    });
  }
}
nodeWeb({program, checker, virtual, files, inputs, declared, reassigned, targets, isExpress:commonJs.isExpress});
const output = [...inputs.values()].filter((u) => !plan || plan.affected.has(u.file));
for (const u of output) {
  const context = describe(u.file);
  // Include bindings actually used by the type checker and by the CJS/route resolvers.
  const deps = new Set([...context.imports, ...bindings.get(u.file)]);
  for (const ref of u.references) {
    for (const [target] of ref.targets) {
      if (target !== u.file && sourcePaths.has(target)) deps.add(target);
    }
  }
  u.js_context = {
    ...context,
    ambient: context.ambient || sharedWrites.has(u.file),
    dependencies: [...deps].sort(),
  };
}
process.stdout.write(JSON.stringify({ units: output, parsed: trees.size, partial: Boolean(plan) }));
