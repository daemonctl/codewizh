// Only a call already resolved to a unique workspace route can seed a witness.
import ts from "typescript";

export function responseFields(files) {
  const hits = [];
  for (const {file, source, sites} of files) {
    const tree = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true);
    if (tree.parseDiagnostics.length) continue;
    const line = n => tree.getLineAndCharacterOfPosition(n.getStart(tree)).line + 1;
    const calls = new Map();
    function collect(n) {
      if (ts.isCallExpression(n) && n.arguments.length && ts.isStringLiteral(n.arguments[0])) {
        const key = JSON.stringify([line(n), n.arguments[0].text]);
        calls.set(key, calls.has(key) ? null : n);
      }
      ts.forEachChild(n, collect);
    }
    collect(tree);
    const seeds = new Map();
    for (const s of sites) {
      const n = calls.get(JSON.stringify([s.line, s.url]));
      if (n) seeds.set(n, {...s, client:ts.isIdentifier(n.expression) && n.expression.text === "fetch" ? "fetch" : "axios"});
    }
    function examine(block) {
      const variables = new Map();
      function trace(n) {
        if (!n) return;
        if (ts.isParenthesizedExpression(n) || ts.isAsExpression(n) || ts.isNonNullExpression(n))
          return trace(n.expression);
        if (seeds.has(n)) return {site:seeds.get(n), type:"request", path:[]};
        if (ts.isAwaitExpression(n)) {
          const v = trace(n.expression);
          if (v?.type === "request") return {...v, type:"response"};
          if (v?.type === "decoding") return {...v, type:"json"};
          return v;
        }
        if (ts.isIdentifier(n)) return variables.get(n.text);
        if (ts.isCallExpression(n) && !n.arguments.length && ts.isPropertyAccessExpression(n.expression)
            && n.expression.name.text === "json") {
          const v = trace(n.expression.expression);
          if (v?.type === "response" && v.site.client === "fetch") return {...v, type:"decoding"};
        }
        if (ts.isPropertyAccessExpression(n) || ts.isElementAccessExpression(n)) {
          const key = ts.isPropertyAccessExpression(n) ? n.name.text :
            ts.isStringLiteral(n.argumentExpression) ? n.argumentExpression.text : null;
          const v = trace(n.expression);
          if (v?.type === "response" && v.site.client === "axios" && key === "data")
            return {...v,type:"json"};
          if (v?.type === "json" && key !== null) return {...v,path:[...v.path,key]};
        }
      }
      function inspect(n) {
        if (ts.isFunctionLike(n) || ts.isClassLike(n)) return;
        if (ts.isPropertyAccessExpression(n) || ts.isElementAccessExpression(n)) {
          const value = trace(n);
          if (value?.type === "json" && value.path.length)
            hits.push({site:value.site.id, field:value.path, line:line(n)});
          else if (ts.isElementAccessExpression(n) && !ts.isStringLiteral(n.argumentExpression)) {
            const container = trace(n.expression);
            if (container?.type === "json")
              hits.push({site:container.site.id, field:null, line:line(n)});
          }
        }
        ts.forEachChild(n, inspect);
      }
      for (const stmt of block.statements) {
        if (ts.isVariableStatement(stmt)) {
          for (const decl of stmt.declarationList.declarations) {
            if (decl.initializer) inspect(decl.initializer);
            if (!ts.isIdentifier(decl.name)) {variables.clear();continue;}
            const v = trace(decl.initializer);
            if (v && (stmt.declarationList.flags & ts.NodeFlags.Const)) variables.set(decl.name.text,v);
            else variables.delete(decl.name.text);
          }
        } else if (ts.isReturnStatement(stmt) && stmt.expression) {
          inspect(stmt.expression);
          break;
        } else {
          // A branch, mutation or arbitrary statement invalidates existing bindings.
          variables.clear();
        }
      }
    }
    function visit(n) {
      if (ts.isBlock(n) || ts.isSourceFile(n)) examine(n);
      if (ts.isArrowFunction(n) && !ts.isBlock(n.body)) {
        examine({statements:[ts.factory.createReturnStatement(n.body)]});
      }
      ts.forEachChild(n,visit);
    }
    visit(tree);
  }
  return hits;
}
