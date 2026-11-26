import ts from "typescript";

// A response name only identifies Express's response within its own callback.
export function renderedViews(callback, tree, literal) {
  const response = callback?.parameters?.[1]?.name;
  if (!response || !ts.isIdentifier(response)) return [];
  const name = response.text;
  const rows = [];
  let rebound = false;
  function binds(binding) {
    if (ts.isIdentifier(binding)) return binding.text === name;
    return (
      (ts.isObjectBindingPattern(binding) ||
        ts.isArrayBindingPattern(binding)) &&
      binding.elements.some(
        (entry) => ts.isBindingElement(entry) && binds(entry.name),
      )
    );
  }
  function visit(node) {
    if (ts.isFunctionLike(node) && node.parameters.some((p) => binds(p.name)))
      return;
    if (
      (ts.isVariableDeclaration(node) ||
        ts.isBindingElement(node) ||
        ts.isFunctionDeclaration(node)) &&
      node.name &&
      binds(node.name)
    )
      rebound = true;
    if (
      ts.isBinaryExpression(node) &&
      ((ts.isIdentifier(node.left) && node.left.text === name) ||
        (ts.isPropertyAccessExpression(node.left) &&
          ts.isIdentifier(node.left.expression) &&
          node.left.expression.text === name &&
          node.left.name.text === "render")) &&
      node.operatorToken.kind >= ts.SyntaxKind.FirstAssignment &&
      node.operatorToken.kind <= ts.SyntaxKind.LastAssignment
    )
      rebound = true;
    if (
      ts.isCallExpression(node) &&
      ts.isPropertyAccessExpression(node.expression) &&
      ts.isIdentifier(node.expression.expression) &&
      node.expression.expression.text === name &&
      node.expression.name.text === "render"
    ) {
      const view = literal(node.arguments[0]);
      if (rows.length < 8)
        rows.push({
          name: view,
          line:
            tree.getLineAndCharacterOfPosition(node.getStart(tree)).line + 1,
        });
    }
    ts.forEachChild(node, visit);
  }
  visit(callback.body);
  return rebound ? [] : rows;
}

// Resolve only CommonJS's verified path.join(__dirname, <literal>...) form.
export function directoryArgument(node, unit, literal) {
  const direct = literal(node);
  if (direct !== null) return direct;
  if (
    !node ||
    !ts.isCallExpression(node) ||
    !ts.isPropertyAccessExpression(node.expression) ||
    !ts.isIdentifier(node.expression.expression) ||
    node.expression.name.text !== "join"
  )
    return null;
  const name = node.expression.expression.text;
  const init = unit.declarations.get(name);
  const args = node.arguments;
  if (
    !init ||
    !ts.isCallExpression(init) ||
    !ts.isIdentifier(init.expression) ||
    init.expression.text !== "require" ||
    init.arguments.length !== 1 ||
    !["path", "node:path"].includes(literal(init.arguments[0])) ||
    unit.writes.get(name) !== 1 ||
    unit.writes.has("__dirname") ||
    args.length < 2 ||
    !ts.isIdentifier(args[0]) ||
    args[0].text !== "__dirname"
  )
    return null;
  const segments = args.slice(1).map(literal);
  return segments.every(
    (s) =>
      typeof s === "string" &&
      s.split("/").every((part) => /^[\w.-]+$/.test(part)),
  )
    ? { base: "module_directory", relative: segments.join("/") }
    : null;
}

export function staticDirectory(node, unit, literal) {
  if (
    !ts.isCallExpression(node) ||
    !ts.isPropertyAccessExpression(node.expression) ||
    node.expression.name.text !== "static" ||
    !ts.isIdentifier(node.expression.expression)
  )
    return undefined;
  const name = node.expression.expression.text;
  if (!unit.express.has(name) || unit.writes.get(name) !== 1) return undefined;
  return node.arguments.length === 1
    ? directoryArgument(node.arguments[0], unit, literal)
    : null;
}
