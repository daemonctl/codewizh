import path from "node:path";

const lineAt = (source, offset) => source.slice(0, offset).split("\n").length;
const withoutComments = (source) =>
  source.replace(/<!--[\s\S]*?-->/g, (value) => value.replace(/[^\n]/g, " "));
const field = (source, name) =>
  source
    .match(new RegExp(`<${name}\\b[^>]*>\\s*([^<]+?)\\s*</${name}>`))?.[1]
    ?.trim();
const blocks = (source, name) =>
  source.matchAll(
    new RegExp(`<${name}(?:\\s[^>]*)?>[\\s\\S]*?</${name}>`, "g"),
  );
const literal = (value) =>
  typeof value === "string" && !/[${}<>\r\n&]/.test(value);

function webRoot(file) {
  return file.replace(/(?:src\/main\/webapp|web)\/WEB-INF\/web\.xml$/, "");
}

function webLocation(file) {
  const match = file.match(/^((?:.*\/)?(?:src\/main\/webapp|web)\/)/);
  return match?.[1];
}

function servletClass(cls, sources) {
  return (
    cls.parents.includes("HttpServlet") &&
    (cls.imports.some((item) =>
      /^(?:javax|jakarta)\.servlet\.http\.(?:HttpServlet|\*)$/.test(
        item.specifier,
      ),
    ) ||
      /extends\s+(?:javax|jakarta)\.servlet\.http\.HttpServlet\b/.test(
        sources[cls.module.path],
      ))
  );
}

function annotationPaths(annotation) {
  const body = annotation.value.slice(annotation.value.indexOf("(") + 1, -1);
  const expression =
    body.match(
      /\b(?:value|urlPatterns)\s*=\s*(\{[^}]*\}|"(?:[^"\\]|\\.)*")/,
    )?.[1] ?? (!body.includes("=") ? body : "");
  return [...expression.matchAll(/"((?:[^"\\]|\\.)*)"/g)]
    .map((match) => {
      try {
        return JSON.parse(`"${match[1]}"`);
      } catch {
        return null;
      }
    })
    .filter((value) => literal(value) && /^(?:\/|\*\.)/.test(value));
}

function addRoutes(cls, patterns, evidence) {
  for (const method of cls.methods) {
    const verb = {
      doGet: "GET",
      doPost: "POST",
      doPut: "PUT",
      doDelete: "DELETE",
      doHead: "HEAD",
      doOptions: "OPTIONS",
      doTrace: "TRACE",
      service: "ALL",
    }[method.symbol.name];
    if (!verb) continue;
    for (const pattern of patterns) {
      if (
        cls.module.endpoints.some(
          (endpoint) => endpoint.path === pattern && endpoint.method === verb,
        )
      )
        continue;
      cls.module.endpoints.push({
        path: pattern,
        method: verb,
        kind: "server_route",
        line: method.symbol.line,
        handler_symbol: method.symbol.qualified_name,
        handler_line: method.symbol.line,
        handler_end: method.symbol.end,
        path_resolution: "bounded_source_expression",
        ...evidence,
      });
    }
  }
}

function sourceModule(file, source, language) {
  return {
    path: file,
    language,
    symbols: [],
    imports: [],
    endpoints: [],
    style_tokens: [],
    parse_errors: 0,
    findings: [],
    lines: source.split("\n").length,
  };
}

// XML is treated as bounded source text. Entities and external declarations are
// never expanded. Descriptor paths bind only to an unambiguous local servlet.
export function javaEE(sources, classes) {
  const modules = [];
  const servlets = classes.filter((cls) => servletClass(cls, sources));
  for (const cls of servlets) {
    for (const annotation of cls.annotations.filter(
      (item) => item.name === "WebServlet",
    ))
      addRoutes(cls, annotationPaths(annotation), {
        provenance: "servlet_annotation",
      });
  }
  for (const [file, raw] of Object.entries(sources).filter(([file]) =>
    /\/WEB-INF\/web\.xml$/.test(file),
  )) {
    const module = sourceModule(file, raw, "xml");
    modules.push(module);
    const source = withoutComments(raw);
    if (/<!\s*(?:DOCTYPE|ENTITY)\b/i.test(source)) {
      module.findings.push({
        file,
        line: 1,
        reason: "servlet_descriptor_entities_unsupported",
      });
      continue;
    }
    const root = webRoot(file);
    const declared = new Map();
    for (const match of blocks(source, "servlet")) {
      const name = field(match[0], "servlet-name"),
        qualified = field(match[0], "servlet-class");
      if (name && qualified) {
        if (!declared.has(name)) declared.set(name, []);
        declared.get(name).push(qualified);
      }
    }
    for (const match of blocks(source, "servlet-mapping")) {
      const name = field(match[0], "servlet-name"),
        qualified = declared.get(name);
      const candidates =
        qualified?.length === 1
          ? servlets.filter(
              (cls) =>
                cls.qualified === qualified[0] &&
                cls.module.path.startsWith(root),
            )
          : [];
      const patterns = [...blocks(match[0], "url-pattern")]
        .map((item) => field(item[0], "url-pattern"))
        .filter((value) => literal(value) && /^(?:\/|\*\.)/.test(value));
      const line = lineAt(source, match.index);
      if (candidates.length !== 1 || !patterns.length) {
        module.findings.push({
          file,
          line,
          reason: "servlet_mapping_unresolved",
        });
        continue;
      }
      const cls = candidates[0];
      addRoutes(cls, patterns, {
        provenance: "servlet_web_xml",
        contract_file: file,
        contract_line: line,
      });
      module.imports.push({
        specifier: qualified[0],
        target: cls.module.path,
        line,
        kind: "servlet_mapping",
      });
      cls.module.imports.push({
        specifier: file,
        target: file,
        line: cls.methods[0]?.symbol.line ?? 1,
        kind: "servlet_descriptor",
      });
    }
  }
  const tables = [];
  for (const [file, source] of Object.entries(sources).filter(([file]) =>
    file.endsWith(".sql"),
  )) {
    const module = sourceModule(file, source, "sql");
    modules.push(module);
    const text = source.replace(/--[^\n]*|\/\*[\s\S]*?\*\//g, (value) =>
      value.replace(/[^\n]/g, " "),
    );
    for (const match of text.matchAll(
      /\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`"]?([\w]+)[`"]?/gi,
    )) {
      const line = lineAt(source, match.index);
      module.symbols.push({ name: match[1], kind: "table", line, end: line });
      tables.push({ name: match[1].toLowerCase(), file });
    }
  }
  for (const cls of classes) {
    const source = sources[cls.module.path];
    for (const match of source.matchAll(
      /@EJB\s+(?:(?:private|public|protected|final|static)\s+)*([\w.<>]+)\s+(\w+)\s*;/g,
    )) {
      const type = match[1],
        imported = cls.imports.find((item) =>
          item.specifier.endsWith("." + type),
        );
      const qualified =
        imported?.specifier ?? cls.qualified.slice(0, -cls.name.length) + type;
      const implementations = classes.filter(
        (candidate) =>
          candidate.parents.includes(type.split(".").at(-1)) &&
          candidate.annotations.some((annotation) =>
            /^(?:Stateless|Stateful|Singleton)$/.test(annotation.name),
          ) &&
          (candidate.imports.some((item) => item.specifier === qualified) ||
            candidate.qualified.slice(0, -candidate.name.length) + type ===
              qualified),
      );
      if (implementations.length === 1)
        cls.module.imports.push({
          specifier: type,
          target: implementations[0].module.path,
          line: lineAt(source, match.index),
          kind: "ejb_local_implementation_candidate",
        });
    }
    const descriptor = modules.find(
      (module) =>
        module.language === "xml" &&
        cls.module.imports.some((item) => item.target === module.path),
    );
    const root =
      descriptor &&
      path.posix.dirname(path.posix.dirname(descriptor.path)) + "/";
    if (root)
      for (const match of source.matchAll(
        /\bgetRequestDispatcher\s*\(\s*"([^"\r\n]+)"\s*\)/g,
      )) {
        const view = match[1];
        const target = path.posix.normalize(root + view.replace(/^\//, ""));
        if (
          literal(view) &&
          target.startsWith(root) &&
          sources[target] !== undefined
        )
          cls.module.imports.push({
            specifier: view,
            target,
            line: lineAt(source, match.index),
            kind: "servlet_view",
          });
      }
    const references = [
      ...source.matchAll(
        /\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM|FROM)\s+[`"]?([\w]+)\b/gi,
      ),
      ...source.matchAll(/@Table\s*\(\s*name\s*=\s*"([\w]+)"/g),
    ];
    for (const table of tables) {
      const reference = references.find(
        (match) => match[1].toLowerCase() === table.name,
      );
      if (reference)
        cls.module.imports.push({
          specifier: table.name,
          target: table.file,
          line: lineAt(source, reference.index),
          kind: "declared_sql_table",
        });
    }
  }
  for (const [file, source] of Object.entries(sources).filter(([file]) =>
    file.endsWith(".jsp"),
  )) {
    const module = sourceModule(file, source, "jsp");
    modules.push(module);
    const root = webLocation(file);
    if (!root) continue;
    const renderers = servlets.filter((cls) =>
      cls.module.imports.some(
        (item) => item.target === file && item.kind === "servlet_view",
      ),
    );
    const text = withoutComments(source).replace(/<%--[\s\S]*?--%>/g, (value) =>
      value.replace(/[^\n]/g, " "),
    );
    for (const match of text.matchAll(
      /<form\b[^>]*\baction\s*=\s*["']([^"']+)["'][^>]*>/gi,
    )) {
      const action = match[1];
      if (!literal(action) || /^(?:\w+:|\/\/)/.test(action)) continue;
      // Forwarding a request to a JSP preserves its browser URL. A relative
      // form action resolves against the servlet route, not the JSP disk path.
      const targets = action.startsWith("/")
        ? [action]
        : [
            ...new Set(
              renderers.flatMap((cls) =>
                cls.module.endpoints
                  .filter((endpoint) => !endpoint.path.includes("*"))
                  .map((endpoint) =>
                    path.posix.normalize(
                      path.posix.dirname(endpoint.path) + "/" + action,
                    ),
                  ),
              ),
            ),
          ];
      const method =
        match[0]
          .match(/\bmethod\s*=\s*["']([^"']+)["']/i)?.[1]
          ?.toUpperCase() ?? "GET";
      const line = lineAt(source, match.index);
      for (const target of targets.length ? targets : [action]) {
        module.endpoints.push({
          path: target,
          method,
          kind: "client_request",
          line,
          path_resolution: targets.length
            ? "servlet_forward_context_candidate"
            : "relative_request_path_unresolved",
          provenance: "jsp_form_action",
        });
        if (!targets.length) continue;
        for (const cls of servlets.filter(
          (cls) =>
            cls.module.path.startsWith(
              root.replace(/(?:src\/main\/webapp|web)\/$/, ""),
            ) &&
            cls.module.endpoints.some(
              (endpoint) =>
                endpoint.path === target &&
                [method, "ALL"].includes(endpoint.method),
            ),
        ))
          module.imports.push({
            specifier: action,
            target: cls.module.path,
            line,
            kind: "jsp_form_action",
          });
      }
    }
  }
  return modules;
}
