// Keep syntax and declaration headers together. Only an isolated leaf may
// reuse the resolved facts of other files from the same committed generation.
import { createHash } from "node:crypto";
import { DatabaseSync } from "node:sqlite";
import { deserialize, serialize } from "node:v8";

export function openFileCache({ path, version, full, previous, generation, changed }) {
  const db = new DatabaseSync(path);
  db.exec("PRAGMA trusted_schema=OFF");
  db.exec("CREATE TABLE IF NOT EXISTS facts(path TEXT PRIMARY KEY, digest TEXT, data BLOB); BEGIN");
  db.exec("CREATE TABLE IF NOT EXISTS declarations(path TEXT PRIMARY KEY, digest TEXT, data BLOB, leaf TEXT); CREATE TABLE IF NOT EXISTS generation(id INTEGER PRIMARY KEY, digest TEXT)");
  const header = db.prepare("SELECT data FROM declarations WHERE path=? AND digest=?");
  const saveHeader = db.prepare("INSERT OR REPLACE INTO declarations VALUES(?,?,?,?)");
  const read = db.prepare("SELECT data FROM facts WHERE path=? AND digest=?");
  const write = db.prepare("INSERT OR REPLACE INTO facts VALUES(?,?,?)");
  const remove = db.prepare("DELETE FROM facts WHERE path=?");
  const seen = new Set();
  return {
    focus(sources) {
      if (full || !previous || changed?.length !== 1 || !changed[0].endsWith(".java") ||
          db.prepare("SELECT digest FROM generation WHERE id=1").get()?.digest !== previous) return null;
      const file = changed[0];
      const name = db.prepare("SELECT leaf FROM declarations WHERE path=?").get(file)?.leaf;
      if (!name || !Object.hasOwn(sources, file)) return null;
      const simple = name.split(".").at(-1);
      // An untouched class cannot resolve this type, its members or its subclasses
      // without naming it somewhere in the remaining source or configuration.
      if (Object.entries(sources).some(([p, source]) => p !== file &&
          (source.includes(simple) || p.endsWith("web.xml")))) return null;
      return {file, name};
    },
    headers(file, key) {
      const row = header.get(file, key);
      if (row) {
        try { return deserialize(row.data); } catch { /* Rebuild the complete declaration set. */ }
      }
    },
    key(file, source, configured) {
      seen.add(file);
      return createHash("sha256").update(version + "/" + configured + "/").update(source).digest("hex");
    },
    read(file, key) {
      const row = !full && read.get(file, key);
      if (row) {
        try { return deserialize(row.data); } catch { /* Rebuild incompatible cached facts. */ }
      }
    },
    write(file, key, facts) {
      write.run(file, key, serialize(facts));
      const classes = facts.classes.map(cls => {
        const header = {...cls, module: {path:file}, methods: []};
        header.methods = cls.methods.map(({bodyTokens, packed, vocabulary, locals, directLocals, owner, ...m}) => ({...m, owner:header}));
        return header;
      });
      const leaf = leafType(facts);
      saveHeader.run(file, key, serialize(classes), leaf);
    },
    finish() {
      for (const { path } of db.prepare("SELECT path FROM facts").all())
        if (!seen.has(path)) { remove.run(path); db.prepare("DELETE FROM declarations WHERE path=?").run(path); }
      db.prepare("INSERT OR REPLACE INTO generation VALUES(1,?)").run(generation ?? null);
      db.exec("COMMIT");
    },
    close() { db.close(); },
  };
}


const junitMethods = new Map([
  ["RepeatedTest", "org.junit.jupiter.api.RepeatedTest"],
  ["ParameterizedTest", "org.junit.jupiter.params.ParameterizedTest"],
  ["BeforeEach", "org.junit.jupiter.api.BeforeEach"],
  ["AfterEach", "org.junit.jupiter.api.AfterEach"],
  ["BeforeAll", "org.junit.jupiter.api.BeforeAll"],
  ["AfterAll", "org.junit.jupiter.api.AfterAll"],
]);

function localMethodAnnotation(annotation, imports) {
  if (["Override", "Test"].includes(annotation.name)) return true;
  const qualified = junitMethods.get(annotation.name);
  if (!qualified) return false;
  const spelling = annotation.value.slice(1).split("(", 1)[0].trim();
  return spelling === qualified || (spelling === annotation.name &&
    imports.some(i => !i.is_static && i.specifier === qualified));
}

// Framework metadata may contribute routes to other files. Use full linking
// for such declarations, multiple types, parse failures and implicit adapters.
export function leafType({module, classes}) {
  if (module.parse_errors || classes.length !== 1) return null;
  const [cls] = classes;
  if (!/^[A-Za-z_$][A-Za-z0-9_$]*$/.test(cls.name) || cls.isInterface || cls.enumConstant ||
      cls.annotations.length || cls.constants.size || cls.parents.some(p => p.endsWith("HttpServlet")) ||
      cls.methods.some(m => m.annotations?.some(a => !localMethodAnnotation(a, cls.imports)))) return null;
  return cls.qualified;
}
