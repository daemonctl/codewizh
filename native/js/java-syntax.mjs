// The grammar and lexer are from the same locked java-parser package.
import JavaLexer from "./node_modules/java-parser/src/lexer.js";
import JavaParser from "./node_modules/java-parser/src/parser.js";
const parser = new JavaParser();

export function syntax(source, bodies) {
  const lexed = JavaLexer.tokenize(source);
  if (lexed.errors.length) throw Error("Invalid Java token");
  const tokens = lexed.tokens;
  const projected = [];
  let i = 0;
  for (const [start, end] of bodies ?? []) {
    while (i < tokens.length && tokens[i].startOffset <= start)
      projected.push(tokens[i++]);
    while (i < tokens.length && tokens[i].startOffset < end) i++;
  }
  function parse(input) {
    parser.input = input;
    const cst = parser.compilationUnit();
    if (parser.errors.length) throw Error("Invalid Java syntax");
    return cst;
  }
  if (bodies?.length) {
    for (; i < tokens.length; i++) projected.push(tokens[i]);
    try {
      return {
        tokens,
        cst: parse(projected),
        locals: new Map(bodies.map(([start, , facts]) => [start, facts])),
      };
    } catch {
      /* Reparse with all body tokens when declaration projection is unsuitable. */
    }
  }
  return { tokens, cst: parse(tokens), locals: new Map() };
}
