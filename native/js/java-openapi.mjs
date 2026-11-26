import path from "node:path";
import { parse } from "yaml";

// A generated interface is evidence only when the repository's build configuration
// binds a local OpenAPI document to Spring interface generation using operation IDs.
export function javaOpenApi(sources) {
  const operations = [];
  for (const [file, pom] of Object.entries(sources).filter(([p]) => p.endsWith("/pom.xml") || p === "pom.xml")) {
    for (const plugin of pom.matchAll(/<plugin>[\s\S]*?<\/plugin>/g)) {
      const config = plugin[0];
      if (!/<artifactId>openapi-generator-maven-plugin<\/artifactId>/.test(config) || !/<generatorName>spring<\/generatorName>/.test(config) || !/<interfaceOnly>true<\/interfaceOnly>/.test(config) || !/<useTags>true<\/useTags>/.test(config)) continue;
      const spec = config.match(/<inputSpec>([^<]+)<\/inputSpec>/)?.[1];
      const apiPackage = config.match(/<apiPackage>([^<]+)<\/apiPackage>/)?.[1];
      if (!spec || !apiPackage || /<apiNameSuffix>|<operationIdNameMappings>/.test(config)) continue;
      const root = path.posix.dirname(file);
      const relative = spec.replace(/^\$\{(?:project\.basedir|basedir)\}\//, "");
      if (/\$\{|^\/|\.\./.test(relative)) continue;
      const target = path.posix.join(root, relative);
      if (!sources[target]) continue;
      try {
        const document = parse(sources[target], { maxAliasCount: 0 });
        if (!/^3\./.test(document?.openapi)) continue;
        for (const [route, item] of Object.entries(document.paths ?? {})) {
          for (const [method, operation] of Object.entries(item ?? {})) {
            if (!/^(get|post|put|patch|delete|head|options)$/.test(method) || !operation?.operationId || !Array.isArray(operation.tags) || operation.tags.length !== 1) continue;
            const api = operation.tags[0].split(/[^a-zA-Z0-9]+/).map(p => p[0]?.toUpperCase() + p.slice(1)).join("") + "Api";
            operations.push({ root, file: target, api: `${apiPackage}.${api}`, operation: operation.operationId, path: route, method: method.toUpperCase(), line: sources[target].slice(0, sources[target].indexOf(`operationId: ${operation.operationId}`)).split("\n").length });
          }
        }
      } catch { /* Unreadable contracts cannot establish routes. */ }
    }
  }
  return operations;
}
