// Consume TypeScript bindings from the virtual program. No customer module is loaded.
import ts from "typescript";

const verbs = new Set([
  "get",
  "post",
  "put",
  "patch",
  "delete",
  "head",
  "options",
]);
const literal = (n) => (n && ts.isStringLiteralLike(n) ? n.text : null);
const routePath = (...parts) =>
  "/" +
  parts
    .flatMap((s) => s.split("/"))
    .filter(Boolean)
    .join("/");

// Only literal paths and complete named segments can prove a Supertest binding.
// Two possible registrations in the same app are intentionally ambiguous.
function expressTestRoutes(inputs) {
  const routes = new Map();
  const parameter = /^:[A-Za-z_]\w*$/;
  const metacharacter = /[:*?{}()[\]+\\]/;
  const matchSegment = (pattern, value) =>
    pattern === value || (parameter.test(pattern) && Boolean(value));
  for (const unit of inputs.values()) {
    for (const route of unit.routes) {
      const app = route.support?.find(s => s.basis === "http_application");
      if (!app || !route.rule.startsWith("express_")) continue;
      const space = route.name.indexOf(" ");
      const key = JSON.stringify([app.file, app.line, route.name.slice(0, space)]);
      if (!routes.has(key)) routes.set(key, []);
      const segments = route.name.slice(space + 1).split("/");
      const special = segments.findIndex(s => metacharacter.test(s) && !parameter.test(s));
      routes.get(key).push({name: route.name, segments, special});
    }
  }
  return (app, verb, url) => {
    const requestPath = url.split(/[?#]/, 1)[0].split("/");
    const routesForApp = routes.get(JSON.stringify([...app, verb.toUpperCase()])) || [];
    // Optional groups and wildcards may consume more than one segment. A
    // competing pattern with this literal prefix prevents a unique attribution.
    if (routesForApp.some(({special, segments}) => special >= 0 &&
        segments.slice(0, special).every((s, i) => matchSegment(s, requestPath[i])) &&
        (requestPath[special] || "").startsWith(segments[special].split(metacharacter, 1)[0]))) return null;
    const matches = routesForApp.filter(r => r.segments.length === requestPath.length &&
      r.segments.every((s, i) => matchSegment(s, requestPath[i])));
    return matches.length === 1 ? matches[0].name : null;
  };
}
export function nodeWeb({
  program,
  checker,
  virtual,
  files,
  inputs,
  declared,
  reassigned,
  targets,
  isExpress,
}) {
  const symbol = (n) => n && checker.getSymbolAtLocation(n);
  const testCases = new Map();
  function bddLabel(n, names) {
    const call = n.parent;
    if (!call || !ts.isCallExpression(call) || call.arguments.at(-1) !== n ||
        !ts.isIdentifier(call.expression) || !names.includes(call.expression.text) ||
        symbol(call.expression)?.declarations?.length) return null;
    return literal(call.arguments[0]);
  }
  const sym = (n) => {
    let s = symbol(n);
    return s?.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(s) : s;
  };
  function imported(n, pkg) {
    const d = symbol(n)?.declarations;
    if (d?.length !== 1 || reassigned.has(symbol(n))) return null;
    const decl = d[0];
    const matches = spec => pkg === "express"
      ? isExpress(decl.getSourceFile().fileName.slice(virtual.length), spec)
      : spec === pkg;
    if (
      ts.isImportSpecifier(decl) &&
      !decl.isTypeOnly &&
      !decl.parent.parent.isTypeOnly &&
      matches(decl.parent.parent.parent.moduleSpecifier.text)
    )
      return (decl.propertyName || decl.name).text;
    if (
      ts.isImportClause(decl) &&
      !decl.isTypeOnly &&
      matches(decl.parent.moduleSpecifier.text)
    )
      return "default";
    const init = ts.isVariableDeclaration(decl) && decl.initializer;
    if (
      init &&
      ts.isCallExpression(init) &&
      init.expression.getText() === "require" &&
      !symbol(init.expression)?.declarations?.length &&
      init.arguments.length === 1 && matches(literal(init.arguments[0]))
    )
      return "default";
    return null;
  }
  const apps = new Map(),
    mounts = new Map(),
    calls = [],
    controllers = [],
    bootApps = new Map(),
    expressApps = new Map(),
    testApps = new Map();
  function line(n) {
    return (
      n.getSourceFile().getLineAndCharacterOfPosition(n.getStart()).line + 1
    );
  }
  for (const file of files) {
    const tree = program.getSourceFile(virtual + file);
    const testsBySymbol = new Map(inputs.get(file).symbols.filter(s => s.test).map(s => [s.qualified,s]));
    function scan(n, owner = "<module>") {
      owner = declared.get(n)?.[1] || owner;
      if (declared.has(n) && ts.isFunctionLike(n)) {
        const title = bddLabel(n, ["it","test","specify"]);
        if (title) {
          const facts = testsBySymbol.get(owner);
          if (facts) {
            const names = [title];
            for (let p=n.parent; p; p=p.parent) {
              const suite = ts.isFunctionLike(p) && bddLabel(p, ["describe","suite","context"]);
              if (suite) names.unshift(suite);
            }
            facts.name = names.join(" ").slice(0, 1024);
            testCases.set(n, owner);
          }
        }
      }
      if (
        ts.isVariableDeclaration(n) &&
        n.initializer &&
        ts.isCallExpression(n.initializer) &&
        ["default", "fastify"].includes(
          imported(n.initializer.expression, "fastify"),
        ) &&
        !reassigned.has(symbol(n.name))
      )
        apps.set(sym(n.name), { app: [file, line(n)], prefix: "" });
      if (ts.isVariableDeclaration(n) && !reassigned.has(sym(n.name))) {
        const expr =
          n.initializer &&
          (ts.isAwaitExpression(n.initializer)
            ? n.initializer.expression
            : n.initializer);
        if (expr && ts.isCallExpression(expr)) {
          if (imported(expr.expression, "express") === "default")
            expressApps.set(sym(n.name), [file, line(expr)]);
          if (ts.isPropertyAccessExpression(expr.expression)) {
            const factory = expr.expression.expression,
              member = expr.expression.name.text;
            if (
              imported(factory, "@nestjs/core") === "NestFactory" &&
              member === "create"
            )
              bootApps.set(sym(n.name), {
                module: sym(expr.arguments[0]),
                prefix: "",
                file,
                line: line(expr),
                count: 0,
              });
            if (member === "createNestApplication") {
              const decl = sym(factory)?.valueDeclaration;
              const init = decl?.initializer;
              const compile =
                init && (ts.isAwaitExpression(init) ? init.expression : init);
              if (
                compile &&
                ts.isCallExpression(compile) &&
                ts.isPropertyAccessExpression(compile.expression) &&
                compile.expression.name.text === "compile"
              ) {
                const make = compile.expression.expression;
                if (
                  ts.isCallExpression(make) &&
                  ts.isPropertyAccessExpression(make.expression) &&
                  make.expression.name.text === "createTestingModule" &&
                  imported(make.expression.expression, "@nestjs/testing") ===
                    "Test"
                )
                  testApps.set(sym(n.name), {
                    metadata: make.arguments[0],
                    app: [file, line(expr)],
                    prefix: "",
                    count: 0,
                  });
              }
            }
          }
        }
      }
      if (ts.isClassDeclaration(n)) controllers.push([file, n]);
      if (
        ts.isCallExpression(n) &&
        ts.isPropertyAccessExpression(n.expression)
      ) {
        const { expression: obj, name } = n.expression;
        if (name.text === "register") {
          let plugin = n.arguments[0],
            options = n.arguments[1],
            prefix = "";
          if (plugin) {
            const d = sym(plugin)?.valueDeclaration;
            if (d && ts.isFunctionDeclaration(d)) plugin = d;
            if (options) prefix = objectValue(options, "prefix");
            const param = plugin.parameters?.[0]?.name;
            if (param) {
              const key = sym(param);
              if (!mounts.has(key)) mounts.set(key, []);
              mounts.get(key).push({ parent: sym(obj), prefix });
            }
          }
        }

        calls.push({ file, n, obj, method: name.text, owner });
      }
      ts.forEachChild(n, (c) => scan(c, owner));
    }
    scan(tree);
  }
  function objectValue(o, k) {
    if (
      !o ||
      !ts.isObjectLiteralExpression(o) ||
      o.properties.some(
        (p) => !ts.isPropertyAssignment(p) || ts.isComputedPropertyName(p.name),
      )
    )
      return null;
    const props = o.properties.filter((p) => p.name.text === k);
    return props.length === 1 ? literal(props[0].initializer) : null;
  }
  function mounted(s, seen = new Set()) {
    if (!s || seen.has(s) || seen.size > 12 || reassigned.has(s)) return [];
    if (apps.has(s)) return [apps.get(s)];
    return (mounts.get(s) || [])
      .filter((m) => m.prefix !== null)
      .flatMap((m) =>
        mounted(m.parent, new Set([...seen, s])).map((a) => ({
          ...a,
          prefix: routePath(a.prefix, m.prefix),
        })),
      );
  }
  function route(file, n, method, path, dest, rule, app) {
    const support = app
      ? [{ file: app[0], line: app[1], basis: "http_application" }]
      : [];
    const name = method.toUpperCase() + " " + path;
    inputs
      .get(file)
      .routes.push({
        key: name + " @" + line(n),
        name,
        line: line(n),
        targets: dest,
        rule,
        support,
      });
  }
  for (const { file, n, obj, method, owner } of calls) {
    for (const { app, prefix } of mounted(sym(obj))) {
      if (verbs.has(method)) {
        const path = literal(n.arguments[0]),
          handler = n.arguments.at(-1);
        if (path === null || !handler || n.arguments.length < 2) continue;
        const direct = declared.get(handler);
        route(
          file,
          n,
          method,
          routePath(prefix, path),
          direct ? [direct] : targets(handler),
          "fastify_route",
          app,
        );
      } else if (method === "inject") {
        const verb = objectValue(n.arguments[0], "method"),
          url = objectValue(n.arguments[0], "url");
        if (
          verb &&
          verbs.has(verb.toLowerCase()) &&
          url?.startsWith("/") &&
          inputs.get(file).symbols.some((s) => s.qualified === owner && s.test)
        ) {
          (inputs.get(file).test_requests ??= []).push({
            owner,
            name: verb.toUpperCase() + " " + url,
            line: line(n),
            app,
            rule: "fastify_inject",
            support: [
              { file: app[0], line: app[1], basis: "http_application" },
            ],
          });
        }
      }
    }
  }
  const expressRoute = expressTestRoutes(inputs);
  for (const { n, obj, method } of calls) {
    if (method === "setGlobalPrefix") {
      const app = bootApps.get(sym(obj)) ?? testApps.get(sym(obj));
      if (app)
        app.prefix =
          ++app.count === 1 && n.arguments.length === 1
            ? literal(n.arguments[0])
            : null;
    }
    if (
      !verbs.has(method) ||
      !ts.isCallExpression(obj) ||
      imported(obj.expression, "supertest") !== "default"
    )
      continue;
    const src = obj.arguments[0];
    if (!src) continue;
    const getServer =
      ts.isCallExpression(src) &&
      ts.isPropertyAccessExpression(src.expression) &&
      src.expression.name.text === "getHttpServer";
    const app = getServer
      ? testApps.get(sym(src.expression.expression))?.app
      : expressApps.get(sym(src));
    const url = literal(n.arguments[0]);
    if (!app || !url?.startsWith("/")) continue;
    const file = n.getSourceFile().fileName.slice(virtual.length);
    let parent = n, nearest;
    while (parent && !testCases.has(parent)) {
      nearest ??= declared.get(parent)?.[1];
      parent = parent.parent;
    }
    const owner = testCases.get(parent) ?? nearest;
    const name = getServer ? method.toUpperCase() + " " + url : expressRoute(app, method, url);
    if (!name) continue;
    if (inputs.get(file).symbols.some((s) => s.qualified === owner && s.test))
      (inputs.get(file).test_requests ??= []).push({
        owner,
        name,
        line: line(n.expression.name),
        app,
        rule: "supertest_http_application",
        support: [{ file: app[0], line: app[1], basis: "http_application" }],
      });
  }
  function members(meta, key) {
    if (
      !meta ||
      !ts.isObjectLiteralExpression(meta) ||
      meta.properties.some((p) => !ts.isPropertyAssignment(p))
    )
      return [];
    const value = meta.properties.find((p) => p.name.text === key)?.initializer;
    return value && ts.isArrayLiteralExpression(value)
      ? value.elements.map(sym).filter(Boolean)
      : [];
  }
  function moduleMeta(cls) {
    const d = cls?.valueDeclaration;
    if (!d || !ts.isClassDeclaration(d)) return null;
    const deco = (ts.getDecorators(d) || [])
      .map((d) => d.expression)
      .find(
        (c) =>
          ts.isCallExpression(c) &&
          imported(c.expression, "@nestjs/common") === "Module",
      );
    return deco?.arguments[0];
  }
  function contains(meta, controller, seen = new Set()) {
    if (!meta || seen.has(meta) || seen.size >= 24) return false;
    seen.add(meta);
    return (
      members(meta, "controllers").includes(controller) ||
      members(meta, "imports").some((m) =>
        contains(moduleMeta(m), controller, seen),
      )
    );
  }
  function decorators(n) {
    return (ts.getDecorators(n) || [])
      .map((d) => d.expression)
      .filter(ts.isCallExpression)
      .map((c) => ({
        name: imported(c.expression, "@nestjs/common"),
        path: c.arguments.length ? literal(c.arguments[0]) : "",
        node: c,
      }));
  }
  for (const [file, cls] of controllers) {
    const controller = decorators(cls).find((d) => d.name === "Controller");
    if (!controller || controller.path === null) continue;
    const id = sym(cls.name);
    const apps = [...bootApps.values()].filter((a) =>
      contains(moduleMeta(a.module), id),
    );
    const tests = [...testApps.values()].filter((a) =>
      contains(a.metadata, id),
    );
    const prefixes = apps.length
      ? apps.map((a) => a.prefix)
      : bootApps.size
        ? []
        : [""];
    if (!prefixes.length && !tests.length) continue;
    for (const m of cls.members) {
      const dest = declared.get(m);
      if (!dest) continue;
      for (const d of decorators(m))
        if (d.name && verbs.has(d.name.toLowerCase()) && d.path !== null)
          for (const prefix of new Set([
            ...prefixes,
            ...tests.map((t) => t.prefix),
          ])) {
            if (prefix === null) continue;
            const matching = tests.filter((t) => t.prefix === prefix);
            route(
              file,
              d.node,
              d.name,
              routePath(prefix, controller.path, d.path),
              [dest],
              "nest_controller",
              matching.length === 1 ? matching[0].app : null,
            );
          }
    }
  }
}
