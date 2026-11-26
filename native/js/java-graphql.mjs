import path from "node:path";
import { parse } from "graphql/language/parser.mjs";

// Load each SDL once. An annotation is evidence only when its imported
// annotation type, GraphQL operation and a unique schema field all agree.
export function graphqlBindings(sources) {
  const fields = new Map();
  const projects = [];
  for (const [file, text] of Object.entries(sources)) {
    if (/\.(graphqls|graphql)$/.test(file)) {
      let document;
      try {
        document = parse(text);
      } catch {
        continue;
      }
      for (const def of document.definitions) {
        if (!["ObjectTypeDefinition", "ObjectTypeExtension"].includes(def.kind))
          continue;
        for (const field of def.fields || []) {
          const key = def.name.value + "." + field.name.value;
          const records = fields.get(key) || [];
          records.push({ file, line: field.loc.startToken.line });
          fields.set(key, records);
        }
      }
    } else if (
      /(?:^|\/)build\.gradle(?:\.kts)?$/.test(file) &&
      /["']com\.netflix\.dgs\.codegen["']/.test(text)
    ) {
      const pkg = text.match(/\bpackageName\s*=\s*["']([.\w]+)["']/)?.[1];
      const dir = text.match(
        /\bschemaPaths\s*=\s*\[\s*["']\$\{projectDir\}\/([^"'$]+)["']\s*\]/,
      )?.[1];
      if (pkg && dir)
        projects.push({
          root: path.posix.dirname(file),
          pkg,
          dir: path.posix.join(path.posix.dirname(file), dir) + "/",
        });
    }
  }
  return function bind(cls, method, annotation) {
    const a = annotation.name,
      text = annotation.value;
    const names = {
      QueryMapping: "Query",
      MutationMapping: "Mutation",
      DgsQuery: "Query",
      DgsMutation: "Mutation",
    };
    if (!(a in names) && a !== "DgsData") return null;
    const prefix = a.startsWith("Dgs")
      ? "com.netflix.graphql.dgs."
      : "org.springframework.graphql.data.method.annotation.";
    if (
      !cls.imports.some(
        (i) => i.specifier === prefix + a || i.specifier === prefix + "*",
      )
    )
      return null;
    let type = names[a],
      field = method.symbol.name,
      dir = "";
    if (a === "DgsData") {
      const literal = text.match(/\bparentType\s*=\s*"(Mutation|Query)"/);
      const named = text.match(/\bfield\s*=\s*"([_A-Za-z][_\w]*)"/);
      if (literal && named) {
        type = literal[1];
        field = named[1];
      } else {
        const owner = text.match(
          /\bparentType\s*=\s*(MUTATION|QUERY)\.TYPE_NAME\b/,
        )?.[1];
        const value = text.match(
          /\bfield\s*=\s*(MUTATION|QUERY)\.([A-Z][_\w]*)\b/,
        );
        if (!owner || value?.[1] !== owner) return null;
        const matches = projects.filter(
          (p) =>
            (p.root === "." || cls.module.path.startsWith(p.root + "/")) &&
            cls.imports.some(
              (i) => i.specifier === p.pkg + ".DgsConstants." + owner,
            ),
        );
        if (matches.length !== 1) return null;
        dir = matches[0].dir;
        type = owner === "MUTATION" ? "Mutation" : "Query";
        field = value[2][0].toLowerCase() + value[2].slice(1);
      }
    } else {
      const explicit = text.match(
        /(?:value\s*=\s*|name\s*=\s*|field\s*=\s*|\(\s*)"([_A-Za-z][_\w]*)"/,
      );
      if (text.includes("(") && !explicit && !/\(\s*\)/.test(text)) return null;
      field = explicit?.[1] || field;
    }
    const key = type + "." + field;
    const evidence = (fields.get(key) || []).filter(
      (s) => !dir || s.file.startsWith(dir),
    );
    if (evidence.length !== 1) return null;
    return {
      method: "GRAPHQL",
      path: key,
      line: method.symbol.line,
      handler_symbol: method.symbol.qualified_name,
      provenance: "graphql_schema_and_mapping",
      contract_file: evidence[0].file,
      contract_line: evidence[0].line,
    };
  };
}
