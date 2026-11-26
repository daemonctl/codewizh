// Parse public snapshot text as data. Never load, build, import or execute it.
package main

import (
	"encoding/json"
	"go/ast"
	"go/parser"
	"go/token"
	"io"
	"os"
	pathpkg "path"
	"sort"
	"strconv"
	"strings"
)

func inspectGo(sources map[string]string) []map[string]any {
	names := make([]string, 0, len(sources))
	for name := range sources {
		if strings.HasSuffix(name, ".go") {
			names = append(names, name)
		}
	}
	sort.Strings(names)
	modules := []map[string]any{}
	muxRoutes := mountedMuxRoutes(sources)
	ginRoutes := mountedGinRoutes(sources)
	dependencies := goSourceDependencies(sources)
	httpRoutes := standardHTTPRoutes(sources, dependencies)
	for _, name := range names {
		source := sources[name]
		positions := token.NewFileSet()
		tree, err := parser.ParseFile(positions, name, source, parser.AllErrors)
		symbols, imports, endpoints := []map[string]any{}, []map[string]any{}, []map[string]any{}
		callSites := []map[string]any{}
		errors := 0
		if err != nil {
			errors = 1
		}
		if tree != nil {
			callSites = append(goCallSites(name, tree, positions, dependencies[name]), outboundHTTP(tree, positions)...)
			ast.Inspect(tree, func(node ast.Node) bool {
				if node == nil {
					return true
				}
				line := positions.Position(node.Pos()).Line
				end := positions.Position(node.End()).Line
				switch item := node.(type) {
				case *ast.FuncDecl:
					qualified := item.Name.Name
					kind := "function"
					if item.Recv != nil && len(item.Recv.List) > 0 {
						if receiver := declarationReceiver(item.Recv.List[0].Type); receiver != "" {
							qualified = receiver + "." + qualified
							kind = "method"
						}
					}
					names := map[string]bool{}
					if item.Body != nil {
						budget := 5000
						ast.Inspect(item.Body, func(child ast.Node) bool {
							if child == nil || budget <= 0 {
								return false
							}
							budget--
							if _, nested := child.(*ast.FuncLit); nested {
								return false
							}
							if identifier, ok := child.(*ast.Ident); ok {
								names[identifier.Name] = true
							}
							return true
						})
					}
					identifiers := []string{}
					for identifier := range names {
						identifiers = append(identifiers, identifier)
					}
					sort.Strings(identifiers)
					if len(identifiers) > 256 {
						identifiers = identifiers[:256]
					}
					symbols = append(symbols, map[string]any{"name": item.Name.Name, "qualified_name": qualified, "line": line, "end": end, "kind": kind, "body_identifiers": identifiers, "start_offset": positions.Position(item.Pos()).Offset, "end_offset": positions.Position(item.End()).Offset, "offset_unit": "utf8_bytes"})
				case *ast.TypeSpec:
					symbols = append(symbols, map[string]any{"name": item.Name.Name, "line": line, "end": end, "kind": "type"})
				case *ast.ImportSpec:
					spec, e := strconv.Unquote(item.Path.Value)
					if e == nil {
						imports = append(imports, map[string]any{"specifier": spec, "target": nil, "line": line})
					}
				case *ast.CallExpr:
					for _, route := range ginRoutes[name] {
						if route["_position"] == int(item.Pos()) {
							return true
						}
					}
					selected, ok := item.Fun.(*ast.SelectorExpr)
					if !ok || len(item.Args) < 2 {
						break
					}
					method := strings.ToUpper(selected.Sel.Name)
					if !strings.Contains("|GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|CONNECT|TRACE|", "|"+method+"|") {
						break
					}
					literal, ok := item.Args[0].(*ast.BasicLit)
					if !ok || literal.Kind != token.STRING {
						break
					}
					route, e := strconv.Unquote(literal.Value)
					if e != nil || !strings.HasPrefix(route, "/") {
						break
					}
					endpoints = append(endpoints, map[string]any{"path": route, "method": method, "line": line, "kind": "server_route", "mount_resolution": "unknown_router_mount", "basis": "Go_AST_method_signature_candidate"})
				}
				return true
			})
		}
		endpoints = append(endpoints, muxRoutes[name]...)
		endpoints = append(endpoints, httpRoutes[name]...)
		for _, route := range ginRoutes[name] {
			delete(route, "_position")
		}
		endpoints = append(endpoints, ginRoutes[name]...)

		modules = append(modules, map[string]any{"path": name, "language": "go", "symbols": symbols, "imports": imports, "call_sites": callSites, "endpoints": endpoints, "style_tokens": []any{}, "lines": strings.Count(source, "\n") + 1, "parse_errors": errors})
	}
	return modules
}

func main() {
	var input struct {
		Sources map[string]string `json:"sources"`
	}
	decoder := json.NewDecoder(io.LimitReader(os.Stdin, 24*1024*1024))
	if decoder.Decode(&input) != nil {
		os.Exit(2)
	}
	if json.NewEncoder(os.Stdout).Encode(inspectGo(input.Sources)) != nil {
		os.Exit(3)
	}
}

// A method declaration belongs to the generic type definition. Runtime router
// resolution continues to require its own constructor and dispatch evidence.
func declarationReceiver(value ast.Expr) string {
	switch item := value.(type) {
	case *ast.StarExpr:
		return declarationReceiver(item.X)
	case *ast.IndexExpr:
		return receiverName(item.X)
	case *ast.IndexListExpr:
		return receiverName(item.X)
	default:
		return receiverName(value)
	}
}

// A bounded source-level chain: literal mux prefix -> typed handler constructor -> method.
// Ambiguous constructors, dynamic prefixes and dispatch remain unresolved.
func receiverName(value ast.Expr) string {
	switch item := value.(type) {
	case *ast.StarExpr:
		return receiverName(item.X)
	case *ast.Ident:
		return item.Name
	}
	return ""
}

type goRouteScope struct {
	path      string
	file      *ast.File
	function  *ast.FuncDecl
	positions *token.FileSet
	values    map[string]ast.Expr
	key       string
	receiver  string
}

type goMount struct {
	prefix string
	file   string
	line   int
}

func receiverHandler(scope goRouteScope, call *ast.CallExpr) string {
	if len(call.Args) != 1 || scope.receiver == "" || scope.function.Recv == nil || len(scope.function.Recv.List[0].Names) != 1 {
		return ""
	}
	named, ok := call.Args[0].(*ast.SelectorExpr)
	if !ok {
		return ""
	}
	object, ok := named.X.(*ast.Ident)
	if !ok || object.Name != scope.function.Recv.List[0].Names[0].Name || object.Name == "_" {
		return ""
	}
	if _, rebound := scope.values[object.Name]; rebound {
		return ""
	}
	known := true
	ast.Inspect(scope.function.Body, func(node ast.Node) bool {
		if nested, ok := node.(*ast.FuncLit); ok && nested.Pos() <= call.Pos() && call.End() <= nested.End() {
			known = false // Nested lexical scopes can shadow the receiver.
			return false
		}
		return known
	})
	if !known {
		return ""
	}
	return scope.receiver + "." + named.Sel.Name
}

func mountedMuxRoutes(sources map[string]string) map[string][]map[string]any {
	modulePath, moduleRoot := "", ""
	moduleDepth := 100000
	for file, text := range sources {
		if pathpkg.Base(file) == "go.mod" {
			for _, line := range strings.Split(text, "\n") {
				fields := strings.Fields(line)
				if len(fields) == 2 && fields[0] == "module" && strings.Count(file, "/") < moduleDepth {
					moduleDepth = strings.Count(file, "/")
					modulePath = fields[1]
					moduleRoot = pathpkg.Dir(file)
				}
			}
		}
	}
	scopes := []goRouteScope{}
	constructors := map[string][]string{}
	for path, source := range sources {
		if !strings.HasSuffix(path, ".go") {
			continue
		}
		positions := token.NewFileSet()
		file, _ := parser.ParseFile(positions, path, source, parser.AllErrors)
		if file == nil {
			continue
		}
		for _, decl := range file.Decls {
			function, ok := decl.(*ast.FuncDecl)
			if !ok || function.Body == nil {
				continue
			}
			receiver := ""
			if function.Recv != nil && len(function.Recv.List) > 0 {
				receiver = receiverName(function.Recv.List[0].Type)
			}
			if receiver == "" && function.Type.Results != nil && len(function.Type.Results.List) == 1 {
				result := receiverName(function.Type.Results.List[0].Type)
				if result != "" {
					key := pathpkg.Dir(path) + "::" + function.Name.Name
					constructors[key] = append(constructors[key], pathpkg.Dir(path)+"::"+result)
				}
			}
			values := map[string]ast.Expr{}
			ast.Inspect(function.Body, func(node ast.Node) bool {
				if assignment, ok := node.(*ast.AssignStmt); ok && len(assignment.Lhs) == len(assignment.Rhs) {
					for i, left := range assignment.Lhs {
						if name, ok := left.(*ast.Ident); ok {
							if _, duplicate := values[name.Name]; duplicate {
								values[name.Name] = nil
							} else {
								values[name.Name] = assignment.Rhs[i]
							}
						}
					}
				}
				return true
			})
			scopes = append(scopes, goRouteScope{path, file, function, positions, values, pathpkg.Dir(path) + "::" + receiver + "." + function.Name.Name, receiver})
		}
	}
	sort.Slice(scopes, func(i, j int) bool {
		if scopes[i].path != scopes[j].path {
			return scopes[i].path < scopes[j].path
		}
		return scopes[i].function.Pos() < scopes[j].function.Pos()
	})
	mounts := map[string][]goMount{}
	var prefix func(goRouteScope, ast.Expr, map[string]bool, int) (string, bool)
	prefix = func(scope goRouteScope, expr ast.Expr, seen map[string]bool, depth int) (string, bool) {
		if depth > 12 || expr == nil {
			return "", false
		}
		switch item := expr.(type) {
		case *ast.Ident:
			if seen[item.Name] {
				return "", false
			}
			next := map[string]bool{}
			for k, v := range seen {
				next[k] = v
			}
			next[item.Name] = true
			if value, exists := scope.values[item.Name]; exists {
				return prefix(scope, value, next, depth+1)
			}
			candidates := mounts[scope.key]
			if len(candidates) == 1 && scope.function.Type.Params != nil && len(scope.function.Type.Params.List) > 0 {
				for _, name := range scope.function.Type.Params.List[0].Names {
					if item.Name == name.Name {
						return candidates[0].prefix, true
					}
				}
			}
		case *ast.CallExpr:
			if selector, ok := item.Fun.(*ast.SelectorExpr); ok {
				if selector.Sel.Name == "NewRouter" {
					alias, ok := selector.X.(*ast.Ident)
					if !ok {
						return "", false
					}
					for _, imp := range scope.file.Imports {
						imported, _ := strconv.Unquote(imp.Path.Value)
						local := "mux"
						if imp.Name != nil {
							local = imp.Name.Name
						}
						if imported == "github.com/gorilla/mux" && local == alias.Name {
							return "", true
						}
					}
				}
				if selector.Sel.Name == "StrictSlash" || selector.Sel.Name == "Subrouter" {
					return prefix(scope, selector.X, seen, depth+1)
				}
				if selector.Sel.Name == "PathPrefix" && len(item.Args) == 1 {
					parent, ok := prefix(scope, selector.X, seen, depth+1)
					literal, isLiteral := item.Args[0].(*ast.BasicLit)
					if !ok || !isLiteral || literal.Kind != token.STRING {
						return "", false
					}
					value, err := strconv.Unquote(literal.Value)
					return strings.TrimSuffix(parent, "/") + value, err == nil
				}
			}
		}
		return "", false
	}
	// Only calls whose receiver has a unique statically declared constructor return type.
	for _, scope := range scopes {
		ast.Inspect(scope.function.Body, func(node ast.Node) bool {
			call, ok := node.(*ast.CallExpr)
			if !ok || len(call.Args) != 1 {
				return true
			}
			selector, ok := call.Fun.(*ast.SelectorExpr)
			if !ok {
				return true
			}
			object, ok := selector.X.(*ast.Ident)
			if !ok {
				return true
			}
			creation, ok := scope.values[object.Name].(*ast.CallExpr)
			if !ok {
				return true
			}
			constructor := ""
			switch named := creation.Fun.(type) {
			case *ast.SelectorExpr:
				alias, ok := named.X.(*ast.Ident)
				if !ok || modulePath == "" {
					return true
				}
				for _, imp := range scope.file.Imports {
					imported, _ := strconv.Unquote(imp.Path.Value)
					local := pathpkg.Base(imported)
					if imp.Name != nil {
						local = imp.Name.Name
					}
					if local == alias.Name && strings.HasPrefix(imported, modulePath+"/") {
						constructor = pathpkg.Join(moduleRoot, strings.TrimPrefix(imported, modulePath+"/")) + "::" + named.Sel.Name
					}
				}
			case *ast.Ident:
				constructor = pathpkg.Dir(scope.path) + "::" + named.Name
			}
			types := constructors[constructor]
			if len(types) != 1 {
				return true
			}
			mounted, known := prefix(scope, call.Args[0], map[string]bool{}, 0)
			if !known {
				return true
			}
			key := types[0] + "." + selector.Sel.Name
			mounts[key] = append(mounts[key], goMount{mounted, scope.path, scope.positions.Position(call.Pos()).Line})
			return true
		})
	}
	result := map[string][]map[string]any{}
	for _, scope := range scopes {
		ast.Inspect(scope.function.Body, func(node ast.Node) bool {
			call, ok := node.(*ast.CallExpr)
			if !ok || len(call.Args) != 1 {
				return true
			}
			selected, ok := call.Fun.(*ast.SelectorExpr)
			if !ok || selected.Sel.Name != "HandlerFunc" {
				return true
			}
			methodCall, ok := selected.X.(*ast.CallExpr)
			if !ok {
				return true
			}
			methodSelector, ok := methodCall.Fun.(*ast.SelectorExpr)
			if !ok || methodSelector.Sel.Name != "Methods" {
				return true
			}
			pathCall, ok := methodSelector.X.(*ast.CallExpr)
			if !ok || len(pathCall.Args) != 1 {
				return true
			}
			pathSelector, ok := pathCall.Fun.(*ast.SelectorExpr)
			if !ok || pathSelector.Sel.Name != "Path" {
				return true
			}
			literal, ok := pathCall.Args[0].(*ast.BasicLit)
			if !ok || literal.Kind != token.STRING {
				return true
			}
			route, err := strconv.Unquote(literal.Value)
			if err != nil || !strings.HasPrefix(route, "/") {
				return true
			}
			mounted, known := prefix(scope, pathSelector.X, map[string]bool{}, 0)
			resolution := "unknown_router_mount"
			if known {
				route = strings.TrimSuffix(mounted, "/") + route
				resolution = "static_default_mount_chain"
			}
			handler := receiverHandler(scope, call)
			for _, arg := range methodCall.Args {
				method := ""
				switch value := arg.(type) {
				case *ast.BasicLit:
					method, _ = strconv.Unquote(value.Value)
				case *ast.SelectorExpr:
					method = strings.ToUpper(strings.TrimPrefix(value.Sel.Name, "Method"))
				}
				if !strings.Contains("|GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|CONNECT|TRACE|", "|"+method+"|") {
					continue
				}
				result[scope.path] = append(result[scope.path], map[string]any{"path": route, "method": method, "line": scope.positions.Position(call.Pos()).Line, "kind": "server_route", "handler": handler, "mount_resolution": resolution, "basis": "Go_AST_fluent_mux_registration", "mount_evidence": func() []map[string]any {
					out := []map[string]any{}
					for _, mount := range mounts[scope.key] {
						out = append(out, map[string]any{"prefix": mount.prefix, "file": mount.file, "line": mount.line})
					}
					return out
				}()})
			}
			return true
		})
	}
	return result
}
