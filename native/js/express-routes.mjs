import {
  directoryArgument,
  renderedViews,
  staticDirectory,
} from "./express-presentation.mjs";
// Source-only CommonJS Express bindings. Never load a repository's modules.
import ts from "typescript";

// Only a direct property assignment at module scope names a CommonJS export.
export function namedExport(assignment) {
  if (
    !ts.isBinaryExpression(assignment) ||
    assignment.operatorToken.kind !== ts.SyntaxKind.EqualsToken ||
    !ts.isExpressionStatement(assignment.parent) ||
    !ts.isSourceFile(assignment.parent.parent) ||
    !ts.isPropertyAccessExpression(assignment.left)
  )
    return null;
  const owner = assignment.left.expression.getText();
  if (
    owner === "module" &&
    assignment.left.name.text === "exports" &&
    ts.isFunctionExpression(assignment.right) &&
    assignment.right.name
  )
    return assignment.right.name.text;
  return owner === "exports" || owner === "module.exports"
    ? assignment.left.name.text
    : null;
}

export function expressRoutes(sources, resolve, sourceFile, isExpress) {
  const units = new Map(),
    routers = new Map(),
    functions = new Map(),
    edges = new Map();
  const literal = (n) =>
    n && (ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n))
      ? n.text
      : null;
  const required = (n) =>
    n &&
    ts.isCallExpression(n) &&
    ts.isIdentifier(n.expression) &&
    n.expression.text === "require" &&
    n.arguments.length === 1
      ? literal(n.arguments[0])
      : null;
  const key = (file, name) => `${file}::${name}`;
  for (const [file, text] of Object.entries(sources).sort()) {
    if (!/\.(?:[jt]sx?|cjs)$/.test(file)) continue;
    const tree = sourceFile?.(file) ?? ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true);
    const u = {
      file,
      tree,
      imports: new Map(),
      factories: new Set(),
      express: new Set(),
      declarations: new Map(),
      writes: new Map(),
      exports: [],
      members: new Map(),
      dirtyExport: false,
      routes: [],
      mounts: [],
      names: new Set(),
      ignoredLines: new Set(),
      collect: null,
    };
    const count = (name) => u.writes.set(name, (u.writes.get(name) || 0) + 1);
    // Top-level factories only; nested scopes must not lend their bindings to siblings.
    for (const statement of tree.statements) {
      if (
        ts.isFunctionDeclaration(statement) &&
        statement.name &&
        statement.body
      )
        u.declarations.set(statement.name.text, statement);
      if (ts.isImportDeclaration(statement) && !statement.importClause?.isTypeOnly &&
          isExpress(file, literal(statement.moduleSpecifier))) {
        const clause = statement.importClause;
        if (clause?.name) { u.express.add(clause.name.text); count(clause.name.text); }
        if (clause?.namedBindings && ts.isNamedImports(clause.namedBindings)) {
          for (const entry of clause.namedBindings.elements) {
            if (!entry.isTypeOnly && (entry.propertyName ?? entry.name).text === "Router") {
              u.factories.add(entry.name.text); count(entry.name.text);
            }
          }
        }
      }
      if (!ts.isVariableStatement(statement)) continue;
      for (const d of statement.declarationList.declarations) {
        const spec = required(d.initializer);
        if (ts.isIdentifier(d.name)) {
          u.declarations.set(d.name.text, d.initializer);
          if (isExpress(file, spec)) u.express.add(d.name.text);
          else if (spec)
            u.imports.set(d.name.text, {
              file: resolve(file, spec),
              member: "default",
            });
        } else if (ts.isObjectBindingPattern(d.name) && spec) {
          for (const e of d.name.elements) {
            if (!ts.isIdentifier(e.name) || e.dotDotDotToken || e.initializer)
              continue;
            const member = e.propertyName?.getText(tree) || e.name.text;
            if (isExpress(file, spec) && member === "Router")
              u.factories.add(e.name.text);
            else
              u.imports.set(e.name.text, { file: resolve(file, spec), member });
          }
        }
      }
    }
    function writes(n) {
      // Ignore nested local declarations, but conservatively reject assignments
      // anywhere to a top-level name or its exports (including conditional ones).
      if (ts.isVariableDeclaration(n) && n.name) {
        if (ts.isIdentifier(n.name)) count(n.name.text);
        else if (ts.isObjectBindingPattern(n.name))
          for (const e of n.name.elements)
            if (ts.isIdentifier(e.name)) count(e.name.text);
      }
      if (ts.isFunctionDeclaration(n) && n.name) count(n.name.text);
      if (
        ts.isBinaryExpression(n) &&
        n.operatorToken.kind >= ts.SyntaxKind.FirstAssignment &&
        n.operatorToken.kind <= ts.SyntaxKind.LastAssignment
      ) {
        const left = n.left.getText(tree);
        if (ts.isIdentifier(n.left)) count(left);
        if (left === "module.exports") {
          if (
            n.operatorToken.kind === ts.SyntaxKind.EqualsToken &&
            ts.isExpressionStatement(n.parent) &&
            n.parent.parent === tree
          )
            u.exports.push(n.right);
          else u.dirtyExport = true;
        } else if (/^(module\.exports[.\[]|exports[.\[])/.test(left)) {
          const member = namedExport(n);
          if (!member) u.dirtyExport = true;
          else u.members.set(member, u.members.has(member) ? null : n);
        } else if (
          ts.isPropertyAccessExpression(n.left) &&
          ts.isIdentifier(n.left.expression) &&
          (u.express.has(n.left.expression.text) ||
            ["path", "node:path"].includes(
              required(u.declarations.get(n.left.expression.text)),
            ))
        )
          count(n.left.expression.text);
      }
      if (
        (ts.isPrefixUnaryExpression(n) || ts.isPostfixUnaryExpression(n)) &&
        ts.isIdentifier(n.operand) &&
        [ts.SyntaxKind.PlusPlusToken, ts.SyntaxKind.MinusMinusToken].includes(
          n.operator,
        )
      )
        count(n.operand.text);
      ts.forEachChild(n, writes);
    }
    writes(tree);
    // A locally supplied require/module is not the CommonJS loader/export object.
    if (
      u.writes.has("require") ||
      u.writes.has("module") ||
      u.writes.has("exports")
    )
      continue;
    for (const [member, assignment] of u.members) {
      if (
        !assignment ||
        !(
          ts.isArrowFunction(assignment.right) ||
          ts.isFunctionExpression(assignment.right)
        )
      )
        continue;
      functions.set(key(file, "exports." + member), {
        handler: member,
        handler_file: file,
        handler_line:
          tree.getLineAndCharacterOfPosition(assignment.getStart(tree)).line +
          1,
        handler_end:
          tree.getLineAndCharacterOfPosition(assignment.getEnd() - 1).line + 1,
        handler_binding: "source_argument_candidate",
      });
    }
    for (const [name, init] of u.declarations) {
      if (
        init &&
        (ts.isFunctionDeclaration(init) ||
          ts.isFunctionExpression(init) ||
          ts.isArrowFunction(init)) &&
        u.writes.get(name) === 1
      )
        functions.set(key(file, name), {
          handler: name,
          handler_file: file,
          handler_line:
            tree.getLineAndCharacterOfPosition(init.getStart(tree)).line + 1,
          handler_end:
            tree.getLineAndCharacterOfPosition(init.getEnd() - 1).line + 1,
          handler_binding: "source_argument_candidate",
        });
      if (!init || !ts.isCallExpression(init)) continue;
      const f = init.expression;
      const root =
        ts.isIdentifier(f) &&
        u.express.has(f.text) &&
        u.writes.get(f.text) === 1;
      const factory =
        ts.isIdentifier(f) &&
        u.factories.has(f.text) &&
        u.writes.get(f.text) === 1;
      const property =
        ts.isPropertyAccessExpression(f) &&
        f.name.text === "Router" &&
        (isExpress(file, required(f.expression)) ||
          (ts.isIdentifier(f.expression) &&
            u.express.has(f.expression.text) &&
            u.writes.get(f.expression.text) === 1));
      if (root || factory || property) {
        u.names.add(name);
        routers.set(key(file, name), {
          root,
          line: tree.getLineAndCharacterOfPosition(init.getStart(tree)).line + 1,
          file,
          mounts: [],
          settings: {},
          valid: u.writes.get(name) === 1,
        });
      }
    }
    function collect(n, nested = false, injected = null) {
      if (ts.isFunctionLike(n) || ts.isClassDeclaration(n)) nested = true;
      if (
        ts.isCallExpression(n) &&
        ts.isPropertyAccessExpression(n.expression)
      ) {
        const recv = n.expression.expression,
          method = n.expression.name.text.toLowerCase();
        if (
          ts.isIdentifier(recv) &&
          (u.names.has(recv.text) || injected?.name === recv.text)
        ) {
          const router =
            injected?.name === recv.text ? injected.id : key(file, recv.text);
          const line =
            tree.getLineAndCharacterOfPosition(n.getStart(tree)).line + 1;
          const app = routers.get(router);
          const direct =
            ts.isExpressionStatement(n.parent) &&
            (n.parent.parent === tree || n.parent.parent === injected?.body);
          if (app?.root && method === "set" && !nested) {
            const key = literal(n.arguments[0]);
            if (["views", "view engine"].includes(key))
              app.settings[key] =
                direct && !(key in app.settings)
                  ? key === "views"
                    ? directoryArgument(n.arguments[1], u, literal)
                    : literal(n.arguments[1])
                  : null;
          }
          if (/^(get|post|put|patch|delete|head|options|all)$/.test(method)) {
            u.ignoredLines.add(line);
            const path = literal(n.arguments[0]);
            if (
              !nested &&
              path !== null &&
              (path === "" || path.startsWith("/"))
            ) {
              const callback = n.arguments.at(-1),
                inline =
                  callback &&
                  (ts.isArrowFunction(callback) ||
                    ts.isFunctionExpression(callback));
              u.routes.push({
                router,
                path,
                method: method.toUpperCase(),
                line,
                kind: "server_route",
                mount_resolution: "unknown_router_mount",
                callback: inline ? null : callback,
                renders:
                  inline && direct
                    ? renderedViews(callback, tree, literal)
                    : [],
                ...(inline
                  ? {
                      handler_line:
                        tree.getLineAndCharacterOfPosition(
                          callback.getStart(tree),
                        ).line + 1,
                      handler_end:
                        tree.getLineAndCharacterOfPosition(
                          callback.getEnd() - 1,
                        ).line + 1,
                    }
                  : {}),
              });
            }
          } else if (method === "use" && !nested && n.arguments.length) {
            const dir = staticDirectory(n.arguments.at(-1), u, literal);
            if (app?.root && dir !== undefined) {
              const prefix =
                n.arguments.length === 1 ? "" : literal(n.arguments[0]);
              app.mounts.push({
                dir: direct && n.arguments.length <= 2 ? dir : null,
                prefix,
                file,
                line,
              });
            }
            u.mounts.push({
              parent: router,
              child: n.arguments.at(-1),
              prefix: n.arguments.length === 1 ? "" : literal(n.arguments[0]),
              file,
              line,
            });
          }
        }
      }
      ts.forEachChild(n, (c) => collect(c, nested, injected));
    }
    collect(tree);
    u.collect = collect;
    units.set(file, u);
  }
  function reference(u, n, trail = new Set()) {
    if (!n || trail.size > 12) return null;
    const id = key(u.file, n.getText(u.tree));
    if (trail.has(id)) return null;
    const next = new Set([...trail, id]);
    if (ts.isIdentifier(n)) {
      if (u.writes.get(n.text) !== 1) return null;
      if (
        routers.has(key(u.file, n.text)) ||
        functions.has(key(u.file, n.text))
      )
        return key(u.file, n.text);
      const imp = u.imports.get(n.text);
      return imp ? exported(imp.file, imp.member, next) : null;
    }
    const spec = required(n);
    if (spec) return exported(resolve(u.file, spec), "default", next);
    if (ts.isPropertyAccessExpression(n) && ts.isIdentifier(n.expression)) {
      const imp = u.imports.get(n.expression.text);
      if (imp?.member === "default" && u.writes.get(n.expression.text) === 1)
        return exported(imp.file, n.name.text, next);
    }
    return null;
  }
  function exported(file, member, trail) {
    const u = units.get(file),
      id = key(file, `export:${member}`);
    if (
      !u ||
      u.dirtyExport ||
      u.exports.length > 1 ||
      trail.has(id) ||
      trail.size > 12
    )
      return null;
    const next = new Set([...trail, id]);
    if (u.members.size) {
      const assignment = u.members.get(member);
      if (!assignment || u.exports.length) return null;
      const target = key(file, "exports." + member);
      return functions.has(target)
        ? target
        : reference(u, assignment.right, next);
    }
    if (!u.exports.length) return null;
    const value = u.exports[0],
      spec = required(value);
    if (spec) return exported(resolve(file, spec), member, next);
    if (member === "default") return reference(u, value, next);
    if (
      !ts.isObjectLiteralExpression(value) ||
      value.properties.some(
        (p) =>
          !ts.isPropertyAssignment(p) && !ts.isShorthandPropertyAssignment(p),
      )
    )
      return null;
    const props = value.properties.filter(
      (p) => p.name.getText(u.tree) === member,
    );
    if (props.length !== 1) return null;
    return reference(
      u,
      ts.isShorthandPropertyAssignment(props[0])
        ? props[0].name
        : props[0].initializer,
      next,
    );
  }
  // CommonJS registration functions receive a verified Express app/router at
  // the call site. A parameter named "app" alone is not evidence of Express.
  const registrars = new Map();
  for (const u of units.values()) {
    if (u.dirtyExport || u.exports.length !== 1 || u.members.size) continue;
    let fn = u.exports[0];
    if (ts.isIdentifier(fn)) {
      if (u.writes.get(fn.text) !== 1) continue;
      fn = u.declarations.get(fn.text);
    }
    if (
      !fn ||
      !(
        ts.isFunctionExpression(fn) ||
        ts.isArrowFunction(fn) ||
        ts.isFunctionDeclaration(fn)
      ) ||
      !fn.body
    )
      continue;
    registrars.set(u.file, { u, fn, bound: new Map() });
  }
  function shadowed(node, names) {
    function binds(binding) {
      if (ts.isIdentifier(binding)) return names.has(binding.text);
      return (
        (ts.isObjectBindingPattern(binding) ||
          ts.isArrayBindingPattern(binding)) &&
        binding.elements.some((e) => ts.isBindingElement(e) && binds(e.name))
      );
    }
    for (let parent = node.parent; parent; parent = parent.parent)
      if (
        ts.isFunctionLike(parent) &&
        parent.parameters.some((p) => binds(p.name))
      )
        return true;
    return false;
  }
  for (const caller of units.values()) {
    function invocation(n) {
      if (ts.isCallExpression(n)) {
        const spec = required(n.expression);
        const imported = ts.isIdentifier(n.expression)
          ? caller.imports.get(n.expression.text)
          : null;
        const file = spec
          ? resolve(caller.file, spec)
          : imported?.member === "default"
            ? imported.file
            : null;
        const registrar = registrars.get(file);
        const loader = spec
          ? "require"
          : ts.isIdentifier(n.expression)
            ? n.expression.text
            : "";
        if (registrar && (!imported || caller.writes.get(loader) === 1)) {
          registrar.fn.parameters.forEach((param, index) => {
            const arg = n.arguments[index];
            if (
              !arg ||
              !ts.isIdentifier(param.name) ||
              param.initializer ||
              param.dotDotDotToken ||
              registrar.u.writes.has(param.name.text)
            )
              return;
            const names = new Set([loader]);
            if (ts.isIdentifier(arg)) names.add(arg.text);
            if (shadowed(n, names)) return;
            const parent = reference(caller, arg);
            if (!routers.get(parent)?.valid) return;
            const id = key(file, "registrar:" + param.name.text);
            routers.set(id, { root: false, valid: true });
            registrar.bound.set(param.name.text, id);
            edges.set(id, [
              ...(edges.get(id) || []),
              {
                parent,
                prefix: "",
                file: caller.file,
                line:
                  caller.tree.getLineAndCharacterOfPosition(
                    n.getStart(caller.tree),
                  ).line + 1,
              },
            ]);
          });
        }
      }
      ts.forEachChild(n, invocation);
    }
    invocation(caller.tree);
  }
  for (const { u, fn, bound } of registrars.values())
    for (const [name, id] of bound)
      u.collect(fn.body, false, { name, id, body: fn.body });
  for (const u of units.values())
    for (const mount of u.mounts) {
      const child = reference(u, mount.child);
      if (child) edges.set(child, [...(edges.get(child) || []), mount]);
    }
  function prefixes(id, trail = new Set()) {
    if (trail.has(id) || trail.size > 12 || !routers.get(id)?.valid)
      return null;
    if (routers.get(id).root) return [{ root: id, prefix: "", evidence: [] }];
    const mounts = edges.get(id);
    if (!mounts || mounts.length > 20) return null;
    const out = [];
    for (const mount of mounts) {
      const parents = prefixes(mount.parent, new Set([...trail, id]));
      if (!parents || mount.prefix === null) return null;
      for (const parent of parents)
        out.push({
          root: parent.root,
          prefix: parent.prefix.replace(/\/$/, "") + mount.prefix,
          evidence: [
            ...parent.evidence,
            {
              file: mount.file,
              line: mount.line,
              prefix: mount.prefix,
              basis: "source_default_not_runtime_configuration",
            },
          ],
        });
      if (out.length > 20) return null;
    }
    return out;
  }
  const result = new Map();
  function handler(u, node, depth = 0) {
    if (!node || depth > 8) return [];
    const target = reference(u, node);
    if (functions.has(target)) return [target];
    if (ts.isCallExpression(node))
      return node.arguments.flatMap((arg) => handler(u, arg, depth + 1));
    return [];
  }
  for (const u of units.values())
    if (u.names.size || u.routes.length) {
      const routes = u.routes.flatMap(
        ({ router, callback, renders, ...route }) => {
          const candidates = [...new Set(handler(u, callback))];
          if (candidates.length === 1) {
            Object.assign(route, functions.get(candidates[0]));
            if (reference(u, callback) === candidates[0])
              route.handler_binding = "direct_source_argument";
          }
          const chains = prefixes(router);
          return chains
            ? chains.map((chain) => ({
                ...route,
                ...(renders.length
                  ? {
                      presentation: {
                        renders,
                        mounts: routers.get(chain.root).mounts,
                        settings: routers.get(chain.root).settings,
                        app_file: routers.get(chain.root).file,
                      },
                    }
                  : {}),
                path: chain.prefix.replace(/\/$/, "") + route.path,
                mount_resolution: "static_default_mount_chain",
                mount_evidence: [...chain.evidence, {file:routers.get(chain.root).file,line:routers.get(chain.root).line,basis:"http_application"}],
              }))
            : [route];
        },
      );
      result.set(u.file, { routes, ignoredLines: u.ignoredLines });
    }
  return result;
}
