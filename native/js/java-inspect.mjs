import { leafType } from "./java-cache.mjs";
import { syntax } from "./java-syntax.mjs";
import { graphqlBindings } from "./java-graphql.mjs";
import { javaOpenApi } from "./java-openapi.mjs";
import { javaEE } from "./java-ee.mjs";

const restMethods = new Map([
  ["getForObject", "GET"], ["getForEntity", "GET"],
  ["postForObject", "POST"], ["postForEntity", "POST"],
  ["put", "PUT"], ["delete", "DELETE"],
]);
const webMethods = new Set(["get", "post", "put", "patch", "delete"]);
const restType = "org.springframework.web.client.RestTemplate";
const webType = "org.springframework.web.reactive.function.client.WebClient";

const noConstants = new Map();

function recordHttpClient(cls, method, vars, ts, i, before, receiver) {
  const name = ts[i].image;
  let verb;
  if (restMethods.has(name) && ts[before]?.image === "." &&
      (ts[before - 2]?.image !== "." || ts[before - 3]?.image === "this")) {
    const type = vars.get(receiver);
    if (type === restType || (type === "RestTemplate" && cls.imports.some(imp => !imp.is_static && imp.specifier === restType))) verb = restMethods.get(name);
  } else if (name === "uri" && ts[i - 1]?.image === "." && ts[i - 2]?.image === ")" &&
             ts[i - 3]?.image === "(" && webMethods.has(ts[i - 4]?.image) &&
             ts[i - 5]?.image === "." && ts[i - 7]?.image !== ".") {
    const type = vars.get(ts[i - 6]?.image);
    if (type === webType || (type === "WebClient" && cls.imports.some(imp => !imp.is_static && imp.specifier === webType))) verb = ts[i - 4].image.toUpperCase();
  }
  if (verb) {
    const literal = ts[i + 2]?.image;
    const url = literal?.startsWith('"') && [",", ")"].includes(ts[i + 3]?.image)
      ? stringExpression(literal, noConstants) : null;
    (cls.module.call_sites ??= []).push({
      owner: method.symbol.qualified_name, label: verb + " " + (url ?? "?"),
      line: ts[i].startLine, targets: [], rule: "java_http_client", kind: "http_request",
    });
  }
}

const mvcBuilders = "org.springframework.test.web.servlet.request.MockMvcRequestBuilders";
const mvcTestAnnotations = new Set([
  "org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest",
  "org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest",
]);
function mockController(cls, resolveClass) {
  const annotation = cls.annotations.find(a => a.name === "WebMvcTest");
  if (!annotation || !cls.imports.some(i => !i.is_static && mvcTestAnnotations.has(i.specifier))) return null;
  const selector = /^@WebMvcTest\(\s*([\w$.]+)\.class\s*\)$/.exec(annotation.value);
  if (!selector) return null;
  const types = resolveClass(cls, selector[1]);
  return types.length === 1 ? types[0].qualified : null;
}

function recordMvcRequest(cls, method, ts, i, vars, controller) {
  if (ts[i].image !== "perform" || ts[i-1]?.image !== "." || ts[i-3]?.image === ".") return;
  const type = vars.get(ts[i-2]?.image);
  const mvc = "org.springframework.test.web.servlet.MockMvc";
  if (type !== mvc && !(type === "MockMvc" && cls.imports.some(k => !k.is_static && k.specifier === mvc))) return;
  let j = i + 2;
  const qualified = ts[j]?.image === "MockMvcRequestBuilders" && ts[j+1]?.image === ".";
  if (qualified) {
    if (vars.has(ts[j].image) || !cls.imports.some(k => !k.is_static && k.specifier === mvcBuilders)) return;
    j += 2;
  }
  const verb = ts[j]?.image;
  if (!/^(get|post|put|patch|delete|head|options)$/.test(verb) || ts[j+1]?.image !== "(") return;
  if (!qualified && (cls.methods.some(m => m.symbol.name === verb) || !cls.imports.some(k =>
      k.is_static && k.specifier === mvcBuilders + "." + verb))) return;
  const literal = ts[j+2]?.image;
  if (!literal?.startsWith('"') || ![",", ")"].includes(ts[j+3]?.image)) return;
  const path = stringExpression(literal, noConstants);
  if (!path?.startsWith("/") || path.startsWith("//") || path.includes("{")) return;
  (cls.module.test_requests ??= []).push({owner: method.symbol.qualified_name,
    line: ts[j].startLine, name: verb.toUpperCase() + " " + path.split("?")[0],
    controller, rule: "spring_mockmvc_test", support: [{file: cls.module.path,
      line: cls.annotations.find(a => a.name === "WebMvcTest").line, basis:"web_mvc_test_controller"}]});
}

// Parse source only. Never load classes, resolve remote artifacts, or run build scripts.
// Give each CST subtree a half-open preorder interval. The Java adapter asks
// many declaration questions about the same method. One traversal per file
// avoids rescanning expression trees for each absent optional declaration.
let syntaxNames;
function indexSyntax(root) {
  syntaxNames = new Map();
  let next = 0;
  function visit(n, parent) {
    n.cwStart = next++;
    n.cwParent = parent;
    let rows = syntaxNames.get(n.name);
    if (!rows) syntaxNames.set(n.name, rows=[]);
    rows.push(n);
    for (const group of Object.values(n.children))
      for (const child of group) if (child.children) visit(child,n);
    n.cwEnd = next;
  }
  visit(root,null);
}
function lower(rows, position) {
  let lo=0, hi=rows.length;
  while (lo < hi) {
    const middle=(lo+hi) >>> 1;
    if (rows[middle].cwStart < position) lo=middle+1; else hi=middle;
  }
  return lo;
}
function descendants(node, name, stop) {
  const rows=syntaxNames.get(name);
  if (!node?.children || !rows) return [];
  const found=[];
  for (let i=lower(rows,node.cwStart); i<rows.length;) {
    const candidate=rows[i];
    if (candidate.cwStart >= node.cwEnd) break;
    let skipped;
    if (stop) for (let n=candidate.cwParent; n && n.cwStart>=node.cwStart; n=n.cwParent) {
      if (stop.has(n.name)) { skipped=n; break; }
    }
    if (!skipped) found.push(candidate);
    const end=(skipped ?? candidate).cwEnd;
    do {i++;} while(i<rows.length && rows[i].cwStart<end);
  }
  return found;
}
function first(node,name) {
  const rows=syntaxNames.get(name);
  if (!node?.children || !rows) return;
  const candidate=rows[lower(rows,node.cwStart)];
  if (candidate && candidate.cwStart<node.cwEnd) return candidate;
}
const textAt = (source, n) => n ? source.slice(n.location.startOffset, n.location.endOffset + 1) : "";
function inside(tokens, node) {
  if (!node) return [];
  const { startOffset, endOffset } = node.location;
  if (!Number.isFinite(startOffset) || !Number.isFinite(endOffset)) return [];
  let start = 0, stop = tokens.length;
  while (start < stop) {
    const mid = (start + stop) >>> 1;
    if (tokens[mid].startOffset < startOffset) start = mid + 1;
    else stop = mid;
  }
  let end = start;
  stop = tokens.length;
  while (end < stop) {
    const mid=(end+stop) >>> 1;
    if (tokens[mid].endOffset <= endOffset) end=mid+1; else stop=mid;
  }
  return tokens.slice(start, end);
}
const simple = value => value.replace(/<.*>/g, "").replace(/\[\]/g, "").split(".").at(-1).trim();
// Public types with a unique simple name across these three JDK namespaces.
// A project type, explicit import or an unknown wildcard must take precedence.
const jdkPackages = new Set(["java.lang", "java.lang.reflect", "java.util"]);
const jdkTypes = new Map(Object.entries({
  "java.lang": ["Class", "Object", "String", "Number", "Boolean", "Integer", "Long"],
  "java.lang.reflect": ["Type", "ParameterizedType", "GenericArrayType", "TypeVariable", "WildcardType"],
  "java.util": ["List", "Map", "Set", "Collection", "Optional", "Iterator", "Comparator"],
}).flatMap(([pkg, names]) => names.map(name => [name, pkg])));
function annotations(node, source) {
  const modifiers = Object.entries(node.children).filter(([key]) => /Modifier$/.test(key)).flatMap(([, value]) => value);
  return modifiers.flatMap(n => descendants(n, "annotation")).map(n => ({
    name: textAt(source, first(n, "typeName")).split(".").at(-1),
    value: textAt(source, n), line: n.location.startLine,
  }));
}
function stringExpression(value, constants, seen = new Set()) {
  value = value.trim();
  if (/^"(?:[^"\\]|\\.)*"$/.test(value)) {
    try { const result = JSON.parse(value); return /\$\{|#\{/.test(result) ? null : result; } catch { return null; }
  }
  if (seen.size > 8 || seen.has(value)) return null;
  if (constants.has(value)) return stringExpression(constants.get(value), constants, new Set([...seen, value]));
  // Split concatenation outside string literals only.
  const parts = value.match(/"(?:[^"\\]|\\.)*"|[\w.]+|\+|\S/g) ?? [];
  if (parts.length > 1 && parts.length % 2 && parts.every((p, i) => i % 2 ? p === "+" : true)) {
    const resolved = parts.filter((_, i) => i % 2 === 0).map(p => stringExpression(p, constants, seen));
    return resolved.every(p => p !== null) ? resolved.join("") : null;
  }
  return null;
}
function mapping(annotation, routeConstants, imports = []) {
  if (!/^(Request|Get|Post|Put|Patch|Delete|Head|Options)Mapping$/.test(annotation.name)) return null;
  const body = annotation.value.slice(annotation.value.indexOf("(") + 1, annotation.value.lastIndexOf(")"));
  const match = body.match(/(?:^|,)\s*(?:value|path)\s*=\s*(\{[^}]*\}|[^,]*)/);
  let expr = match?.[1] ?? (!body.includes("=") && annotation.value.includes("(") ? body : '""');
  const values = expr.trim().startsWith("{") ? expr.trim().slice(1, -1).split(",") : [expr];
  const constants = routeConstants();
  const paths = values.map(value => stringExpression(value, constants));
  const methodExpression = body.match(/(?:^|,)\s*method\s*=\s*(\{[^}]*\}|[^,]*)/)?.[1];
  const methods = annotation.name !== "RequestMapping" ? [annotation.name.replace("Mapping", "").toUpperCase()] : methodExpression === undefined ? ["ALL"] : methodExpression.replace(/[{}]/g, "").split(",").map(value => {
    const term = value.trim(), verb = term.split(".").at(-1);
    const qualified = /^(?:org\.springframework\.web\.bind\.annotation\.)?RequestMethod\.\w+$/.test(term);
    const bound = !term.includes(".") && imports.some(i => i.is_static && ["org.springframework.web.bind.annotation.RequestMethod." + term, "org.springframework.web.bind.annotation.RequestMethod.*"].includes(i.specifier));
    return (qualified || bound) && /^(GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS|TRACE)$/.test(verb) ? verb : null;
  });
  return { paths, methods: methods.length ? methods : ["ALL"], line: annotation.line };
}

function declarationName(source, declaration) {
  if (declaration.name === "enumConstant") return declaration.children.Identifier[0].image;
  if (declaration.name === "unqualifiedClassInstanceCreationExpression")
    return `<anonymous:${textAt(source, first(declaration, "classOrInterfaceTypeToInstantiate"))}@${declaration.location.startOffset}>`;
  return textAt(source, first(declaration, "typeIdentifier"));
}

export function javaModules(sources, { sourceOffsets = false, fileCache, stats, focus, bodies } = {}) {
  const modules = [], classes = [];
  const lombokConfigs = Object.keys(sources).filter(path => path.split("/").at(-1) === "lombok.config");
  const operations = javaOpenApi(sources);
  const graphql = graphqlBindings(sources);
  for (const path of Object.keys(sources).filter(p => p.endsWith(".java")).sort()) {
    const source = sources[path];
    const configured = lombokConfigs.some(config => path.startsWith(config.slice(0, -"lombok.config".length)));
    const key = fileCache?.key(path, source, configured);
    if (focus && path !== focus.file) {
      const headers = fileCache.headers(path, key);
      if (!headers) return null;
      classes.push(...headers);
      stats.reused++;
      continue;
    }
    const cached = fileCache?.read(path, key);
    if (cached) {
      if (focus && leafType(cached) !== focus.name) return null;
      modules.push(cached.module);
      classes.push(...cached.classes);
      stats.reused++;
      continue;
    }
    const firstClass = classes.length;
    const vocabulary = [], tokenIds = new Map();
    function pack(tokens) {
      const packed = new Uint32Array(tokens.length * 2);
      for (let i=0; i<tokens.length; i++) {
        const t=tokens[i];
        let id=tokenIds.get(t.image);
        if (id===undefined) { id=vocabulary.length; tokenIds.set(t.image,id); vocabulary.push(t.image); }
        packed[i*2]=2*id + Number(t.tokenType.name==="Identifier");
        packed[i*2+1]=t.startLine;
      }
      return packed;
    }
    const module = { path, language: "java", symbols: [], imports: [], endpoints: [], style_tokens: [], parse_errors: 0, findings: [], function_edges: [] };
    modules.push(module);
    try {
      const { cst, tokens, locals: projectedLocals } = syntax(source,bodies?.[path]);
      indexSyntax(cst);
      const pkg = textAt(source, first(cst, "packageDeclaration")).replace(/^package\s+|;$/g, "").trim();
      const imports = descendants(cst, "importDeclaration").map(n => ({ specifier: textAt(source, n).replace(/^import\s+(?:static\s+)?|;$/g, "").trim(), is_static: /^import\s+static\b/.test(textAt(source, n)), target: null, line: n.location.startLine }));
      module.imports = imports;
      // A Java anonymous adapter owns its methods. Walking only named classes
      // incorrectly attributed field-initializer adapter methods to the outer
      // class, and never saw adapters constructed inside a factory method.
      const declarations = [
        ...(syntaxNames.get("classDeclaration") ?? []),
        ...(syntaxNames.get("interfaceDeclaration") ?? []),
        ...["unqualifiedClassInstanceCreationExpression","enumConstant"].flatMap(
          name=>(syntaxNames.get(name) ?? []).filter(n=>n.children.classBody))
      ];
      declarations.sort((a, b) => a.location.startOffset - b.location.startOffset);
      for (const declaration of declarations) {
        const anonymous = declaration.name === "unqualifiedClassInstanceCreationExpression";
        const enumConstant = declaration.name === "enumConstant";
        const name = declarationName(source, declaration);
        if (!name) continue;
        const owners = declarations.filter(parent => parent !== declaration &&
          parent.location.startOffset < declaration.location.startOffset &&
          parent.location.endOffset > declaration.location.endOffset).map(parent => declarationName(source, parent));
        const qualified = [pkg, ...owners, name].filter(Boolean).join(".");
        const cls = { name, qualified, pkg, enumConstant, isInterface: declaration.name === "interfaceDeclaration", module, imports, constants: new Map(), fields: new Map(), methods: [], annotations: annotations(declaration, source) };
        classes.push(cls);
        module.symbols.push({name, qualified_name: qualified, kind: declaration.name === "interfaceDeclaration" ? "interface" : "class",
          line: declaration.location.startLine, end: declaration.location.endLine});
        // A recursive search can find a nested class's body before this type's
        // enum/record/interface body, attributing its members to both owners.
        // Select the concrete declaration and its own direct body instead.
        const concrete = anonymous || enumConstant ? declaration : Object.values(declaration.children)
          .flat().find(node => ["normalClassDeclaration", "enumDeclaration",
            "recordDeclaration", "normalInterfaceDeclaration", "annotationInterfaceDeclaration"].includes(node.name));
        cls.generic = Boolean(concrete?.children.typeParameters);
        const bodyRoot = concrete && ["classBody", "enumBody", "recordBody", "interfaceBody", "annotationInterfaceBody"]
          .flatMap(key => concrete.children[key] ?? [])[0];
        const base = concrete?.children.classExtends?.[0].children.classType ?? [];
        const interfaces = ["classImplements", "interfaceExtends"].flatMap(key =>
          concrete?.children[key]?.[0].children.interfaceTypeList?.[0].children.interfaceType ?? []);
        cls.parentTypes = [...base, ...interfaces].map(n => textAt(source, n).replace(/<.*>/gs, "").trim());
        if (enumConstant) cls.parentTypes = [[pkg, ...owners].filter(Boolean).join(".")];
        cls.parents = cls.parentTypes.map(simple);
        const ownChildren = Object.values(bodyRoot?.children ?? {}).flat();
        const stopNested = new Set(["classDeclaration", "interfaceDeclaration", "classBody"]);
        const generated = [];
        const lombokGetter = cls.annotations.some(a => a.value === "@lombok.Getter" ||
          a.value === "@Getter" && imports.some(i => !i.is_static && i.specifier === "lombok.Getter"));
        const defaultGetters = lombokGetter && concrete?.name === "normalClassDeclaration" &&
          !owners.length && !cls.annotations.some(a => a.name === "Accessors") &&
          !configured;
        for (const field of ownChildren.flatMap(child => descendants(child, "fieldDeclaration", new Set([...stopNested, "methodDeclaration", "constructorDeclaration"])))) {
          const type = textAt(source, first(field, "unannType"));
          const getter = defaultGetters &&
            !annotations(field, source).some(a => ["Getter", "Accessors"].includes(a.name)) &&
            !(field.children.fieldModifier ?? []).some(n => textAt(source, n) === "static");
          for (const variable of field.children.variableDeclaratorList[0].children.variableDeclarator) {
            const id = textAt(source, first(variable, "variableDeclaratorId"));
            cls.fields.set(id, type);
            if (getter && /^[a-z][a-zA-Z0-9_]*$/.test(id) && !/^[a-z][A-Z]/.test(id)) {
              const prefix = type === "boolean" ? "is" : "get";
              const getterName = prefix === "is" && /^is[A-Z]/.test(id)
                ? id : prefix + id[0].toUpperCase() + id.slice(1);
              generated.push({ name: getterName, type, location: first(variable, "variableDeclaratorId").location });
            }
            const raw = textAt(source, variable);
            if (/\bstatic\b/.test(textAt(source, field)) && /\bfinal\b/.test(textAt(source, field)) && raw.includes("=")) cls.constants.set(id, raw.slice(raw.indexOf("=") + 1).trim());
          }
        }
        if (descendants(bodyRoot, "classDeclaration").length) module.findings.push({file: path, line: declaration.location.startLine, reason: "java_nested_type_unresolved"});
        const stopMembers = new Set([...stopNested, "methodDeclaration", "interfaceMethodDeclaration", "constructorDeclaration", "fieldDeclaration"]);
        const methods = ownChildren.flatMap(child => [
          ...descendants(child, "methodDeclaration", stopMembers),
          ...descendants(child, "interfaceMethodDeclaration", stopMembers),
          ...descendants(child, "constructorDeclaration", stopMembers),
        ]);
        for (const method of methods) {
          const declarator = first(method, "methodDeclarator") ?? first(method, "constructorDeclarator");
          if (!declarator) continue;
          const mt = inside(tokens, declarator);
          const methodName = mt[0]?.image;
          const params = descendants(declarator, "formalParameter").map(p => ({ name: textAt(source, first(p, "variableDeclaratorId")), type: textAt(source, first(p, "unannType")), varargs: textAt(source, p).includes("...") }));
          const body = first(method, "methodBody") ?? first(method, "constructorBody");
          const nestedBodies = declarations.filter(other => other !== declaration && body &&
            other.location.startOffset > body.location.startOffset && other.location.endOffset < body.location.endOffset);
          const bodyTokens = inside(tokens, body).filter(token => !nestedBodies.some(other =>
            token.startOffset >= other.location.startOffset && token.endOffset <= other.location.endOffset));
          const methodAnnotations = annotations(method, source);
          const kind = method.name === "constructorDeclaration" ? "constructor" : "method";
          const symbol = { name: methodName, qualified_name: `${qualified}.${methodName}(${params.map(p => p.type).join(",")})`, name_line: mt[0].startLine, class_name: qualified, parameter_types: params.map(p => p.type), is_static: (method.children.methodModifier || method.children.interfaceMethodModifier || []).some(n => textAt(source,n) === "static"), line: method.location.startLine, end: method.location.endLine, kind, annotations: methodAnnotations.map(a => a.name), roles: [] };
          if (sourceOffsets) Object.assign(symbol, { start_offset: method.location.startOffset, end_offset: method.location.endOffset + 1 });
          const result = textAt(source, first(method, "result"));
          if (/\bSecurityFilterChain\b/.test(result)) symbol.roles.push("security_configuration");
          if (/\bAuthenticationManagerBuilder\b/.test(params.map(p => p.type).join(" "))) symbol.roles.push("authentication_configuration");
          if (/loadUserByUsername|authenticate|login|signin/i.test(methodName)) symbol.roles.push("authentication");
          if (/\bJwt(?:Decoder|Encoder)\b/.test(result) || /\bjwt\b/i.test(methodName)) symbol.roles.push("jwt");
          if (/\bJwtDecoder\b/.test(result)) symbol.roles.push("jwt_validation");
          if (/\bJwtEncoder\b/.test(result)) symbol.roles.push("jwt_issuance");
          if (/\bPasswordEncoder\b/.test(result)) symbol.roles.push("password_encoder");
          if (symbol.annotations.some(a => /^(Test|ParameterizedTest|RepeatedTest|TestFactory)$/.test(a))) symbol.roles.push("test");
          if (symbol.annotations.includes("PreAuthorize")) symbol.roles.push("authorization");
          if (cls.annotations.some(a => /^(Rest)?ControllerAdvice$/.test(a.name)) && methodAnnotations.some(a => a.name === "ExceptionHandler" && /\b(?:Exception|RuntimeException)\s*\.\s*class\b/.test(a.value))) symbol.roles.push("exception_boundary");
          if (symbol.roles.includes("security_configuration")) {
            const bodyText = bodyTokens.map(t => t.image).join(" ");
            symbol.security_scope = /\banyRequest\s*\(/.test(bodyText) && !/\b(?:securityMatcher|securityMatchers)\s*\(/.test(bodyText) ? "all_requests_candidate" : "matcher_scope_unresolved";
            symbol.conditional = [...cls.annotations, ...methodAnnotations].some(a => /Conditional|Profile/.test(a.name));
          }
          symbol.conditions = [...cls.annotations, ...methodAnnotations].filter(a => /Conditional|Profile/.test(a.name));
          module.symbols.push(symbol);
          // Resolve compact local bindings while this file's CST is alive.
          // Keeping method nodes retained every file's parse tree until linking.
          const locals = [];
          for (const variable of descendants(method, "localVariableDeclaration")) {
            const type = textAt(source, first(variable, "localVariableType"));
            for (const v of descendants(variable, "variableDeclaratorId")) locals.push([textAt(source, v), type]);
          }
          const directLocals = [];
          for (const statement of body?.children.block?.[0]?.children.blockStatements?.[0]?.children.blockStatement ?? []) {
            const declaration = statement.children.localVariableDeclarationStatement?.[0];
            if (!declaration) continue;
            const variable = first(declaration, "localVariableDeclaration");
            const type = textAt(source, first(variable, "localVariableType"));
            for (const id of descendants(variable, "variableDeclaratorId")) {
              directLocals.push([textAt(source, id), type, id.location.startLine]);
            }
          }
          for (const [name,type,line,direct] of projectedLocals.get(body?.location.startOffset) ?? []) {
            locals.push([name,type]);
            if (direct && method.children.methodBody) directLocals.push([name,type,line]);
          }
          const modifiers = (method.children.methodModifier ?? method.children.interfaceMethodModifier ?? []).map(n => textAt(source, n));
          const access = modifiers.find(m => ["private", "public", "protected"].includes(m)) ?? (cls.isInterface ? "public" : "package");
          const generic = Boolean(first(method, "methodHeader")?.children.typeParameters);
          const packed = pack(bodyTokens);
          cls.methods.push({ owner: cls, access, symbol, packed, vocabulary, params, locals, directLocals, annotations: methodAnnotations, returnType: result, generic });
        }
        for (const { name, type, location } of generated) {
          if (cls.methods.some(m => m.symbol.name.toLowerCase() === name.toLowerCase() &&
              (!m.params.length || m.params.length === 1 && m.params[0].varargs))) continue;
          const symbol = { name, qualified_name: qualified + "." + name + "()", class_name: qualified,
            kind: "method", parameter_types: [], annotations: [], roles: [], is_static: false,
            line: location.startLine, end: location.endLine, body_identifiers: [] };
          if (sourceOffsets) Object.assign(symbol, { start_offset: location.startOffset, end_offset: location.endOffset + 1 });
          module.symbols.push(symbol);
          cls.methods.push({ owner: cls, symbol, params: [], bodyTokens: [], locals: [], annotations: [],
            returnType: type, access: "public", lombokGetter: true });
        }
      }
    } catch {
      module.parse_errors = 1;
      module.findings.push({ file: path, line: 1, reason: "java_parse_failed" });
    }
    syntaxNames = undefined;
    const facts = { module, classes: classes.slice(firstClass) };
    if (focus && leafType(facts) !== focus.name) return null;
    fileCache?.write(path, key, facts);
  }
  // Class identities and import specifiers are fixed after parsing. Keep all
  // matches (including ambiguous declarations) in their original source order.
  // Re-scanning every class and normalizing the same type for each constant
  // became cubic in repositories with many anonymous adapters.
  const byQualified = new Map(), byName = new Map(), resolutions = new Map();
  const byMethodName = new Map(), signatures = new Map();
  for (const cls of classes) {
    const methods = new Map();
    for (const method of cls.methods) {
      const name = method.symbol.name;
      if (!methods.has(name)) methods.set(name, []);
      methods.get(name).push(method);
    }
    byMethodName.set(cls, methods);
    for (const [index, key] of (cls.enumConstant ? [[byQualified, cls.qualified]] : [[byQualified, cls.qualified], [byName, cls.name]])) {
      if (!index.has(key)) index.set(key, []);
      index.get(key).push(cls);
    }
  }
  function resolveClass(cls, type) {
    const exact = byQualified.get(type) ?? [];
    if (exact.length) return exact;
    if (!resolutions.has(cls)) resolutions.set(cls, new Map());
    const cached = resolutions.get(cls);
    if (cached.has(type)) return cached.get(type);
    const name = simple(type);
    const imported = cls.imports.find(i => i.specifier.endsWith("." + name));
    const matches = (byName.get(name) ?? []).filter(c => imported ? c.qualified === imported.specifier : c.qualified.slice(0, -(c.name.length + 1)) === cls.qualified.slice(0, -(cls.name.length + 1)) || cls.imports.some(i => i.specifier.endsWith(".*") && c.qualified.startsWith(i.specifier.slice(0, -1))));
    cached.set(type, matches);
    return matches;
  }
  function inheritedNamePossible(cls, name, trail = new Set()) {
    if (["toString","equals","hashCode","getClass","wait","notify","notifyAll","finalize","clone"].includes(name)) return true;
    if (trail.has(cls) || trail.size > 24) return true;
    for (const parent of cls.parents) {
      const bases=resolveClass(cls,parent);
      if (!bases.length) {
        // java.lang.Cloneable adds no methods. A project declaration or conflicting import takes priority.
        if (parent==="Cloneable" && !cls.imports.some(i=>i.specifier.endsWith(".Cloneable") && i.specifier!=="java.lang.Cloneable")) continue;
        return true;
      }
      if (bases.some(base=>base.methods.some(m=>m.symbol.name===name) || inheritedNamePossible(base,name,new Set([...trail,cls])))) return true;
    }
    return false;
  }
  // Keep distinct declarations from unrelated interfaces as candidates. A nearer
  // override hides only the same signature on its own branch of the hierarchy.
  function methodsOn(receiver, methodName, applicable, caller, budget, ancestors = new Set(), hidden = new Set()) {
    if (--budget.remaining < 0) return [];
    if (ancestors.has(receiver) || ancestors.size >= 24) return [];
    const visible = (byMethodName.get(receiver).get(methodName) ?? []).filter(m => applicable(m) && (
      !ancestors.size || (m.symbol.kind !== "constructor" && m.access !== "private" &&
        !(receiver.isInterface && m.symbol.is_static) &&
        (m.access !== "package" || receiver.pkg === caller.pkg &&
          [...ancestors].every(c => c.pkg === receiver.pkg)))
    ));
    const signature = m => {
      if (!signatures.has(m)) signatures.set(m, JSON.stringify(m.params.map(p => overloadType(receiver, p.type) ?? p.type)));
      return signatures.get(m);
    };
    const direct = visible.filter(m => !hidden.has(signature(m)));
    const nextHidden = new Set([...hidden, ...visible.map(signature)]);
    const trail = new Set([...ancestors, receiver]);
    const inherited = receiver.parentTypes.flatMap(type => {
      const bases = resolveClass(receiver, type);
      return bases.length === 1 ? methodsOn(bases[0], methodName, applicable, caller, budget, trail, nextHidden) : [];
    });
    return [...new Set([...direct, ...inherited])];
  }
  // Java overloads cannot differ solely by generic arguments. Preserve the
  // declaration's owner/imports so unrelated types with equal names stay apart.
  function overloadType(owner, type) {
    const raw = type.replace(/<.*>/gs, "").trim();
    if (!/^[\w$.]+$/.test(raw)) return null;
    if (/^(boolean|byte|char|short|int|long|float|double)$/.test(raw) || raw.includes(".")) return raw;
    const local = resolveClass(owner, raw);
    if (local.length) return local.length === 1 ? local[0].qualified : null;
    const imported = owner.imports.filter(imp => !imp.is_static && imp.specifier.endsWith("." + raw));
    if (imported.length) return imported.length === 1 ? imported[0].specifier : null;
    if (raw === "String") return "java.lang.String";
    const wildcards = owner.imports.filter(imp => !imp.is_static && imp.specifier.endsWith(".*")).map(imp => imp.specifier).sort();
    const standard = jdkTypes.get(raw);
    if (standard && (standard === "java.lang" || wildcards.includes(standard + ".*")) &&
        wildcards.every(wildcard => jdkPackages.has(wildcard.slice(0, -2)))) return standard + "." + raw;
    return JSON.stringify([owner.pkg, wildcards, raw]);
  }
  function nestedReturnType(cls, method, parts) {
    if (parts.length < 3 || !/^[\w$]+$/.test(parts[0]) || parts[1] !== "(" || parts.at(-1) !== ")") return null;
    const name = parts[0];
    // Names overloaded in a superclass, a generic declaration or an external
    // receiver require argument typing beyond this local source evidence.
    if (cls.generic || inheritedNamePossible(cls, name)) return null;
    const local = cls.methods.filter(candidate => candidate.symbol.name === name);
    if (local.length !== 1) return null;
    const callee = local[0];
    if (!callee.returnType || callee.generic || (method.symbol.is_static && !callee.symbol.is_static)) return null;
    let depth = 0, count = parts.length === 3 ? 0 : 1;
    for (const token of parts.slice(2, -1)) {
      if (["(", "[", "{"].includes(token)) depth++;
      else if ([")", "]", "}"].includes(token) && --depth < 0) return null;
      else if (token === "," && depth === 0) count++;
      else if (token === "<" || token === ">") return null;
    }
    if (depth || (callee.params.at(-1)?.varargs ? count < callee.params.length - 1 : count !== callee.params.length)) return null;
    const type = overloadType(cls, callee.returnType);
    return type && !type.startsWith("[") ? type : null;
  }
  for (const cls of classes) {
    if (focus && cls.module.path !== focus.file) continue;
    // Resolution callers below share this owner; do not retain a quadratic
    // cache of owner/type pairs after moving on to the next class.
    resolutions.clear();
    for (const imp of cls.imports) imp.target = byQualified.get(imp.specifier)?.[0]?.module.path ?? null;
    let constants;
    function routeConstants() {
      if (constants) return constants;
      constants = new Map(cls.constants);
      for (const other of classes) for (const [name, value] of other.constants) {
        constants.set(`${other.qualified}.${name}`, value);
        if (resolveClass(cls, other.name).length === 1) constants.set(`${other.name}.${name}`, value);
        if (cls.imports.some(i => i.specifier === `${other.qualified}.${name}`)) constants.set(name, value);
      }
      return constants;
    }
    const testController = mockController(cls, resolveClass);
    const httpClientSource = /RestTemplate|WebClient/.test(sources[cls.module.path]);
    const classMapping = cls.annotations.map(a => mapping(a, routeConstants, cls.imports)).find(Boolean);
    for (const method of cls.methods) {
      for (const parent of cls.parents) for (const base of resolveClass(cls, parent)) {
        const matches = base.methods.filter(m => m.symbol.name === method.symbol.name && m.symbol.parameter_types.map(simple).join() === method.symbol.parameter_types.map(simple).join());
        if (matches.length === 1) cls.module.function_edges.push({from: cls.module.path, to: base.module.path, from_symbol: method.symbol.qualified_name, to_symbol: matches[0].symbol.qualified_name, line: method.symbol.line, target_line: matches[0].symbol.line, kind: "implements", provenance: "java_local_type_declaration"});
      }
      let mappings = method.annotations.map(a => mapping(a, routeConstants, cls.imports)).filter(Boolean);
      const ownMappings = mappings.length > 0;
      const graphRoutes = method.annotations.map(a => graphql(cls, method, a)).filter(Boolean);
      cls.module.endpoints.push(...graphRoutes);
      if (!graphRoutes.length && method.annotations.some(a => /^(DgsData|DgsQuery|DgsMutation)$/.test(a.name))) {
        cls.module.findings.push({file: cls.module.path, line: method.symbol.line, reason: "java_graphql_transport_unresolved"});
      }
      if (!mappings.length) for (const parent of cls.parents) {
        for (const base of resolveClass(cls, parent)) {
          const matches = base.methods.filter(m => m.symbol.name === method.symbol.name && m.symbol.parameter_types.join() === method.symbol.parameter_types.join());
          if (matches.length === 1) mappings.push(...matches[0].annotations.map(a => mapping(a, routeConstants, base.imports)).filter(Boolean));
        }
      }
      for (const map of mappings) {
        if (map.methods.some(m => m === null)) {
          cls.module.findings.push({file: cls.module.path, line: method.symbol.line, reason: "spring_http_method_unresolved"}); continue;
        }
        if ([...(classMapping?.paths ?? [""]), ...map.paths].some(p => p === null)) {
          cls.module.findings.push({ file: cls.module.path, line: method.symbol.line, reason: "spring_route_expression_unresolved" }); continue;
        }
        for (const prefix of classMapping?.paths ?? [""]) for (const suffix of map.paths) for (const verb of map.methods) cls.module.endpoints.push({ path: ("/" + prefix + "/" + suffix).replace(/\/{2,}/g, "/").replace(/\/$/, "") || "/", method: verb, line: ownMappings ? map.line : method.symbol.line, kind: "server_route", handler_symbol: method.symbol.qualified_name, handler_line: method.symbol.name_line, handler_end: method.symbol.end, path_resolution: "bounded_source_expression", provenance: "spring_annotation" });
      }
      if (!mappings.length && cls.parents.some(p => /Api$/.test(p) && !resolveClass(cls, p).length)) {
        const matches = operations.filter(o => o.operation === method.symbol.name && cls.parents.includes(simple(o.api)) && cls.imports.some(i => i.specifier === o.api) && (o.root === "." || cls.module.path.startsWith(o.root + "/")));
        if (matches.length === 1 && (classMapping?.paths ?? []).every(p => p !== null)) {
          const op = matches[0];
          for (const prefix of classMapping?.paths ?? [""]) cls.module.endpoints.push({ path: ("/" + prefix + "/" + op.path).replace(/\/{2,}/g, "/"), method: op.method, line: method.symbol.line, kind: "server_route", handler_symbol: method.symbol.qualified_name, handler_line: method.symbol.line, handler_end: method.symbol.end, path_resolution: "openapi_generated_interface_candidate", provenance: "maven_openapi_operation_binding", contract_file: op.file, contract_line: op.line });
        } else if (method.symbol.annotations.includes("Override")) cls.module.findings.push({ file: cls.module.path, line: method.symbol.line, reason: "spring_generated_interface_unavailable" });
      }
      const vars = new Map([...cls.fields, ...method.params.map(p => [p.name, p.type]), ...method.locals]);
      const ts = method.bodyTokens ?? Array.from({length:method.packed.length / 2}, (_,i) => ({
        image: method.vocabulary[method.packed[i*2] >>> 1], identifier: Boolean(method.packed[i*2] & 1),
        startLine: method.packed[i*2+1]
      }));
      for (let i = 0; i < ts.length - 1; i++) {
        if (ts[i + 1].image !== "(" || !ts[i].identifier || ts[i - 1]?.image === "new") continue;
        let before = i - 1;
        if (ts[before]?.image === ">") {
          let depth = 1;
          while (before > 0 && depth) {
            const token = ts[--before].image;
            if (token === ">") depth++;
            if (token === "<") depth--;
          }
          if (depth || ts[before - 1]?.image !== ".") continue;
          before--;
        }
        const receiver = ts[before]?.image === "." ? ts[before - 1]?.image : "this";
        if (testController && method.symbol.roles?.includes("test")) recordMvcRequest(cls, method, ts, i, vars, testController);
        if (httpClientSource) recordHttpClient(cls, method, vars, ts, i, before, receiver);
        if (!receiver || receiver === ")") continue;
        let targets;
        if (ts[before]?.image === "." && ts[before - 2]?.image === "." && ts[before - 3]?.image !== "this") {
          const owner = ts[before - 3]?.image;
          if (!owner || vars.has(owner) || ts[before - 4]?.image === ".") continue;
          const types = resolveClass(cls, owner);
          if (types.length !== 1) continue;
          targets = (byQualified.get(types[0].qualified + "." + receiver) ?? []).filter(c => c.enumConstant);
        } else {
          targets = receiver === "this" ? [cls] : resolveClass(cls, vars.get(receiver) ?? receiver);
        }
        let depth = 0, argument = [];
        const arguments_ = [];
        for (let j = i + 2; j < ts.length; j++) {
          if (ts[j].image === ")" && depth === 0) { if (argument.length) arguments_.push(argument); break; }
          if (ts[j].image === "," && depth === 0) { arguments_.push(argument); argument = []; continue; }
          argument.push(ts[j].image);
          if (["(", "[", "{"].includes(ts[j].image)) depth++;
          if ([")", "]", "}"].includes(ts[j].image)) depth--;
        }
        const count = arguments_.length;
        const applicable = m => m.symbol.name === ts[i].image &&
          (m.params.at(-1)?.varargs ? count >= m.params.length - 1 : m.params.length === count);
        const budget = { remaining: 96 };
        let matches = [...new Set(targets.flatMap(c => methodsOn(c, ts[i].image, applicable, cls, budget)))];
        if (budget.remaining < 0) matches = [];
        if (!matches.length && ts[before]?.image !== "." && !inheritedNamePossible(cls,ts[i].image) && !vars.has(ts[i].image) &&
            !cls.methods.some(m => m.symbol.name === ts[i].image)) {
          const imported = cls.imports.filter(imp => imp.is_static &&
            (imp.specifier.endsWith("."+ts[i].image) || imp.specifier.endsWith(".*")));
          const owners = imported.map(imp => imp.specifier.slice(0,imp.specifier.lastIndexOf(".")));
          if (owners.every(name => byQualified.has(name))) {
            targets = [...new Set(owners.flatMap(name => byQualified.get(name)))];
            matches = targets.flatMap(c => c.methods.filter(m => m.symbol.is_static && applicable(m)));
          }
        }
        if (matches.length > 1) {
          // A method reference needs a functional interface. A declared class
          // (including the element type of a vararg) cannot accept it. Unknown
          // external interfaces stay in contention.
          const refs = arguments_.map(parts => /^(?:[\w$]+\.)*[\w$]+::[\w$]+$/.test(parts.join("")));
          const ownerOf = m => m.owner;
          const parameter = (m, n) => m.params[Math.min(n, m.params.length - 1)]?.type ?? "";
          if (refs.some(Boolean)) matches = matches.filter(m => refs.every((isRef, n) => {
            if (!isRef) return true;
            const type = parameter(m, n);
            if (/\[\]|^(boolean|byte|char|short|int|long|float|double)$/.test(type.replace(/<.*>/gs, ""))) return false;
            const local = resolveClass(ownerOf(m), type);
            return !local.length || local.some(c => c.isInterface);
          }));
          const types = arguments_.map(parts => {
            const literal = parts.join("");
            if (parts.length === 1 && literal.startsWith('"')) return "java.lang.String";
            if (parts.length === 1 && literal.startsWith("'")) return "char";
            if (/^(?:true|false)$/.test(literal)) return "boolean";
            if (/^[+-]?\d+[lL]$/.test(literal)) return "long";
            if (/^[+-]?\d+$/.test(literal)) return "int";
            if (parts.length === 1 && !method.locals.some(([name]) => name === literal)) {
              const param = method.params.find(p => p.name === literal);
              if (param) return overloadType(cls, param.type);
            }
            if (parts.length === 1) {
              const local = method.directLocals?.find(([name, , line]) => name === literal && line < ts[i].startLine);
              if (local && local[1] !== "var" && method.locals.filter(([name]) => name === literal).length === 1)
                return overloadType(cls, local[1]);
            }
            return nestedReturnType(cls, method, parts);
          });
          if (matches.length > 1 && types.every(Boolean)) {
            const typed = matches.filter(m => types.every((type, n) =>
              type === overloadType(ownerOf(m), parameter(m, n))));
            const fixed = typed.filter(m => !m.params.at(-1)?.varargs);
            if (typed.length) matches = fixed.length ? fixed : typed;
          }
        }
        if (matches.length === 1) {
          const destination = matches[0].symbol;
          cls.module.function_edges.push({ from_symbol: method.symbol.qualified_name, to_symbol: destination.qualified_name, from: cls.module.path, to: matches[0].owner.module.path, line: ts[i].startLine, target_line: destination.line, kind: "calls", provenance: matches[0].lombokGetter ? "java_lombok_getter" : "java_local_type_resolution" });
        } else {
          cls.module.call_sites ??= [];
          cls.module.call_sites.push({owner: method.symbol.qualified_name, label:ts[i].image, line:ts[i].startLine, kind:"calls",
            rule: matches.length ? "java_overload_candidates" : "java_target_unresolved",
            targets: matches.map(m => [m.owner.module.path, m.symbol.qualified_name])});
          if (matches.length) cls.module.findings.push({ file: cls.module.path, line: ts[i].startLine, reason: "java_call_ambiguous" });
        }
      }
    }
  }
  if (!focus) modules.push(...javaEE(sources, classes));
  return modules;
}
