// TypeScript can bind a file against scripts and ambient declarations outside
// its import closure. Keep those roots when building a smaller program.
import ts from "typescript";
import path from "node:path";

function isCommonJsModule(tree, file) {
  if (!/\.(?:c?js)$/.test(file)) return false;
  return tree.statements.some(statement => {
    if (ts.isVariableStatement(statement))
      return statement.declarationList.declarations.some(({initializer}) =>
        initializer && ts.isCallExpression(initializer) && ts.isIdentifier(initializer.expression) &&
        initializer.expression.text === "require" && initializer.arguments.length === 1 &&
        ts.isStringLiteralLike(initializer.arguments[0]));
    if (!ts.isExpressionStatement(statement)) return false;
    const expr = statement.expression;
    if (!ts.isBinaryExpression(expr) || expr.operatorToken.kind !== ts.SyntaxKind.EqualsToken ||
        !ts.isPropertyAccessExpression(expr.left)) return false;
    const owner = expr.left.expression;
    return ts.isIdentifier(owner) && (owner.text === "exports" ||
      (owner.text === "module" && expr.left.name.text === "exports"));
  });
}

export function moduleContext(tree, resolve, file, sourcePaths, isExpress) {
  const info = ts.preProcessFile(tree.text, true, true);
  const modules = info.importedFiles.map((entry) => entry.fileName);
  const imports = new Set(modules.map((spec) => resolve(file, spec)).filter(Boolean));
  for (const ref of tree.referencedFiles) {
    const target = path.posix.join(path.posix.dirname(file), ref.fileName);
    if (sourcePaths.has(target)) imports.add(target);
  }
  const ambient = (!ts.isExternalModule(tree) && !isCommonJsModule(tree, file)) || tree.isDeclarationFile ||
    tree.statements.some((s) => ts.isModuleDeclaration(s) &&
      (ts.isStringLiteral(s.name) || (s.flags & ts.NodeFlags.GlobalAugmentation)));
  // Mount and test evidence can depend on imports in either direction.
  const framework = modules.some((m) =>
    /^(?:express|fastify|supertest)(?:\/|$)|^@nestjs\//.test(m) || isExpress(file, m));
  return { imports: [...imports].sort(), ambient: Boolean(ambient), framework };
}

function closure(roots, adjacent) {
  const seen = new Set(roots);
  for (const file of seen) {
    for (const other of adjacent(file)) seen.add(other);
  }
  return seen;
}

export function incrementalPlan(previous, changed, describe) {
  if (!previous) return null;
  for (const file of changed) {
    const old = previous[file], next = describe(file);
    if (!old || old.ambient || next.ambient || old.framework !== next.framework ||
        old.imports.length !== next.imports.length ||
        old.imports.some((name, i) => name !== next.imports[i])) return null;
  }
  const inverse = new Map(Object.keys(previous).map((file) => [file, []]));
  const dependencies = (file) => previous[file].dependencies;
  for (const file of inverse.keys()) {
    for (const dep of dependencies(file)) inverse.get(dep).push(file);
  }
  const dependents = (file) => inverse.get(file);
  const affected = closure(changed, dependents);
  if ([...affected].some((file) => previous[file].ambient)) return null;
  const component = closure(affected, (f) => [...dependencies(f), ...dependents(f)]);
  if ([...component].some((f) => previous[f].framework)) {
    // Registration and test evidence can flow both ways across imports. Rebind
    // the entire connected component for ordinary JS, including its ambient context.
    if (!changed.every(f => /\.(?:[cm]?js)$/.test(f))) return null;
    const ambient = [...inverse.keys()].filter(f => previous[f].ambient);
    return {affected:component, context:closure([...component, ...ambient], dependencies)};
  }
  const ambient = [...inverse.keys()].filter((f) => previous[f].ambient);
  const context = closure([...affected, ...ambient], dependencies);
  return { affected, context };
}
