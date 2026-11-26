package main

import (
	"go/ast"
	"go/parser"
	"go/token"
	pathpkg "path"
	"sort"
	"strconv"
	"strings"
)

// Only literal Gin roots/groups and uniquely bound package functions are resolved.
// Unknown calls, rebinding, closures and dynamic prefixes retain uncertainty.
func mountedGinRoutes(sources map[string]string) map[string][]map[string]any {
	moduleRoots := map[string]string{}
	for file, text := range sources {
		if pathpkg.Base(file) == "go.mod" {
			for _, line := range strings.Split(text, "\n") {
				words := strings.Fields(line)
				if len(words) == 2 && words[0] == "module" {
					moduleRoots[words[1]] = pathpkg.Dir(file)
				}
			}
		}
	}
	scopes := []goRouteScope{}
	functions := map[string][]int{}
	parameters := map[int]string{}
	files := map[string]*ast.File{}
	packageFor := func(imported string) string {
		best, target := "", ""
		for module, root := range moduleRoots {
			if (imported == module || strings.HasPrefix(imported, module+"/")) && len(module) > len(best) {
				best, target = module, pathpkg.Join(root, strings.TrimPrefix(strings.TrimPrefix(imported, module), "/"))
			}
		}
		return target
	}
	aliasFor := func(file *ast.File, name string) string {
		for _, imported := range file.Imports {
			value, _ := strconv.Unquote(imported.Path.Value)
			alias := pathpkg.Base(value)
			if imported.Name != nil {
				alias = imported.Name.Name
			}
			if alias == name {
				return value
			}
		}
		return ""
	}
	names := make([]string, 0, len(sources))
	for name := range sources {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		if !strings.HasSuffix(name, ".go") {
			continue
		}
		positions := token.NewFileSet()
		file, _ := parser.ParseFile(positions, name, sources[name], parser.AllErrors)
		if file == nil {
			continue
		}
		files[name] = file
		for _, declaration := range file.Decls {
			function, ok := declaration.(*ast.FuncDecl)
			if !ok || function.Body == nil {
				continue
			}
			values := map[string]ast.Expr{}
			assign := func(name string, expression ast.Expr) {
				if _, exists := values[name]; exists {
					values[name] = &ast.BadExpr{}
				} else {
					values[name] = expression
				}
			}
			for _, parameter := range function.Type.Params.List {
				for _, item := range parameter.Names {
					values[item.Name] = nil
				}
			}
			ast.Inspect(function.Body, func(node ast.Node) bool {
				if _, closure := node.(*ast.FuncLit); closure {
					return false
				}
				switch statement := node.(type) {
				case *ast.AssignStmt:
					for i, left := range statement.Lhs {
						if identifier, ok := left.(*ast.Ident); ok {
							var value ast.Expr
							if len(statement.Lhs) == len(statement.Rhs) {
								value = statement.Rhs[i]
							}
							assign(identifier.Name, value)
						}
					}
				case *ast.ValueSpec:
					for i, identifier := range statement.Names {
						var value ast.Expr
						if len(statement.Names) == len(statement.Values) {
							value = statement.Values[i]
						}
						assign(identifier.Name, value)
					}
				}
				return true
			})
			qualified := function.Name.Name
			if function.Recv != nil && len(function.Recv.List) == 1 {
				qualified = receiverName(function.Recv.List[0].Type) + "." + qualified
			}
			key := pathpkg.Dir(name) + "::" + qualified
			index := len(scopes)
			scopes = append(scopes, goRouteScope{name, file, function, positions, values, key, ""})
			functions[key] = append(functions[key], index)
			if len(function.Type.Params.List) == 1 && len(function.Type.Params.List[0].Names) == 1 {
				parameter := function.Type.Params.List[0]
				star, ok := parameter.Type.(*ast.StarExpr)
				if !ok {
					continue
				}
				selected, ok := star.X.(*ast.SelectorExpr)
				if !ok {
					continue
				}
				alias, ok := selected.X.(*ast.Ident)
				if ok && aliasFor(file, alias.Name) == "github.com/gin-gonic/gin" && (selected.Sel.Name == "RouterGroup" || selected.Sel.Name == "Engine") {
					parameters[index] = parameter.Names[0].Name
				}
			}
		}
	}
	// A literal registry supplies a bounded set of concrete receiver types. Any
	// reassignment withdraws this evidence; runtime registration is never assumed.
	var registryLiteral func(ast.Expr, string, map[string]bool) *ast.CompositeLit
	registryLiteral = func(expression ast.Expr, path string, seen map[string]bool) *ast.CompositeLit {
		if literal, ok := expression.(*ast.CompositeLit); ok {
			return literal
		}
		call, ok := expression.(*ast.CallExpr)
		if !ok || len(call.Args) != 0 || len(seen) >= 8 {
			return nil
		}
		name, ok := call.Fun.(*ast.Ident)
		if !ok {
			return nil
		}
		key := pathpkg.Dir(path) + "::" + name.Name
		matches := functions[key]
		if seen[key] || len(matches) != 1 {
			return nil
		}
		function := scopes[matches[0]].function
		if function.Recv != nil || len(function.Type.Params.List) != 0 || len(function.Body.List) != 1 {
			return nil
		}
		returned, ok := function.Body.List[0].(*ast.ReturnStmt)
		if !ok || len(returned.Results) != 1 {
			return nil
		}
		seen[key] = true
		return registryLiteral(returned.Results[0], scopes[matches[0]].path, seen)
	}
	declarations := map[string]int{}
	for name, file := range files {
		for _, declaration := range file.Decls {
			if group, ok := declaration.(*ast.GenDecl); ok {
				for _, spec := range group.Specs {
					if value, ok := spec.(*ast.ValueSpec); ok {
						for _, identifier := range value.Names {
							declarations[pathpkg.Dir(name)+"::"+identifier.Name]++
						}
					}
				}
			}
		}
	}
	registries := map[string][]string{}
	for name, file := range files {
		for _, declaration := range file.Decls {
			group, ok := declaration.(*ast.GenDecl)
			if !ok {
				continue
			}
			for _, spec := range group.Specs {
				value, ok := spec.(*ast.ValueSpec)
				if !ok || len(value.Names) != 1 || len(value.Values) != 1 {
					continue
				}
				key := pathpkg.Dir(name) + "::" + value.Names[0].Name
				literal := registryLiteral(value.Values[0], name, map[string]bool{})
				if literal == nil || declarations[key] != 1 {
					continue
				}
				if _, ok := literal.Type.(*ast.ArrayType); !ok {
					continue
				}
				types := []string{}
				for _, element := range literal.Elts {
					if address, ok := element.(*ast.UnaryExpr); ok && address.Op == token.AND {
						element = address.X
					}
					instance, ok := element.(*ast.CompositeLit)
					if !ok {
						types = nil
						break
					}
					typeName, ok := instance.Type.(*ast.Ident)
					if !ok {
						types = nil
						break
					}
					types = append(types, pathpkg.Dir(name)+"::"+typeName.Name)
				}
				if _, duplicate := registries[key]; duplicate {
					types = nil
				}
				registries[key] = types
			}
		}
	}
	registryKey := func(file *ast.File, path string, expression ast.Expr) string {
		if indexed, ok := expression.(*ast.IndexExpr); ok {
			expression = indexed.X
		}
		if name, ok := expression.(*ast.Ident); ok {
			return pathpkg.Dir(path) + "::" + name.Name
		}
		if selected, ok := expression.(*ast.SelectorExpr); ok {
			if alias, ok := selected.X.(*ast.Ident); ok {
				if target := packageFor(aliasFor(file, alias.Name)); target != "" {
					return target + "::" + selected.Sel.Name
				}
			}
		}
		return ""
	}
	for name, file := range files {
		ast.Inspect(file, func(node ast.Node) bool {
			if assignment, ok := node.(*ast.AssignStmt); ok {
				for _, left := range assignment.Lhs {
					key := registryKey(file, name, left)
					if _, exists := registries[key]; exists {
						registries[key] = nil
					}
				}
			}
			return true
		})
	}
	dispatch := map[*ast.CallExpr][]string{}
	for _, scope := range scopes {
		ast.Inspect(scope.function.Body, func(node ast.Node) bool {
			if _, closure := node.(*ast.FuncLit); closure {
				return false
			}
			loop, ok := node.(*ast.RangeStmt)
			if !ok {
				return true
			}
			name, ok := loop.Value.(*ast.Ident)
			if !ok {
				return true
			}
			if _, rebound := scope.values[name.Name]; rebound {
				return true
			}
			key := registryKey(scope.file, scope.path, loop.X)
			if selected, ok := loop.X.(*ast.SelectorExpr); ok {
				if alias, ok := selected.X.(*ast.Ident); ok {
					if _, shadowed := scope.values[alias.Name]; shadowed {
						return true
					}
				}
			}
			if identifier, ok := loop.X.(*ast.Ident); ok {
				if _, shadowed := scope.values[identifier.Name]; shadowed {
					return true
				}
			}
			ast.Inspect(loop.Body, func(child ast.Node) bool {
				if _, nested := child.(*ast.RangeStmt); nested {
					return false
				}
				if _, closure := child.(*ast.FuncLit); closure {
					return false
				}
				call, ok := child.(*ast.CallExpr)
				if !ok {
					return true
				}
				selected, ok := call.Fun.(*ast.SelectorExpr)
				if !ok {
					return true
				}
				receiver, ok := selected.X.(*ast.Ident)
				if !ok || receiver.Name != name.Name {
					return true
				}
				for _, typeName := range registries[key] {
					dispatch[call] = append(dispatch[call], typeName+"."+selected.Sel.Name)
				}
				return true
			})
			return true
		})
	}
	join := func(parent, child string) string {
		full := pathpkg.Join(parent, child)
		if !strings.HasPrefix(full, "/") {
			full = "/" + full
		}
		if strings.HasSuffix(child, "/") && full != "/" {
			full += "/"
		}
		return full
	}
	// Mount evidence includes the caller location; no source bodies leave this parser.
	mounts := map[int][]goMount{}
	var prefix func(int, ast.Expr, map[string]bool, int) []goMount
	prefix = func(index int, expr ast.Expr, seen map[string]bool, depth int) []goMount {
		if depth > 12 || expr == nil {
			return nil
		}
		scope := scopes[index]
		switch value := expr.(type) {
		case *ast.Ident:
			if seen[value.Name] {
				return nil
			}
			if value.Name == parameters[index] && scope.values[value.Name] == nil {
				return mounts[index]
			}
			next := map[string]bool{}
			for k, v := range seen {
				next[k] = v
			}
			next[value.Name] = true
			return prefix(index, scope.values[value.Name], next, depth+1)
		case *ast.CallExpr:
			selected, ok := value.Fun.(*ast.SelectorExpr)
			if !ok {
				return nil
			}
			if identifier, ok := selected.X.(*ast.Ident); ok && (selected.Sel.Name == "Default" || selected.Sel.Name == "New") && aliasFor(scope.file, identifier.Name) == "github.com/gin-gonic/gin" {
				if _, shadowed := scope.values[identifier.Name]; !shadowed && len(value.Args) == 0 {
					return []goMount{{"", scope.path, scope.positions.Position(value.Pos()).Line}}
				}
			}
			if selected.Sel.Name != "Group" || len(value.Args) < 1 {
				return nil
			}
			literal, ok := value.Args[0].(*ast.BasicLit)
			if !ok || literal.Kind != token.STRING {
				return nil
			}
			child, err := strconv.Unquote(literal.Value)
			if err != nil {
				return nil
			}
			parents := prefix(index, selected.X, seen, depth+1)
			result := []goMount{}
			for _, parent := range parents {
				result = append(result, goMount{join(parent.prefix, child), scope.path, scope.positions.Position(value.Pos()).Line})
			}
			return result
		}
		return nil
	}
	// Resolve bounded forwarding through typed helper functions until no new mounts appear.
	for pass := 0; pass < 8; pass++ {
		changed := false
		for index, scope := range scopes {
			ast.Inspect(scope.function.Body, func(node ast.Node) bool {
				if _, closure := node.(*ast.FuncLit); closure {
					return false
				}
				call, ok := node.(*ast.CallExpr)
				if !ok || len(call.Args) != 1 {
					return true
				}
				key := ""
				switch name := call.Fun.(type) {
				case *ast.Ident:
					if _, shadowed := scope.values[name.Name]; !shadowed {
						key = pathpkg.Dir(scope.path) + "::" + name.Name
					}
				case *ast.SelectorExpr:
					if alias, ok := name.X.(*ast.Ident); ok {
						imported := aliasFor(scope.file, alias.Name)
						_, shadowed := scope.values[alias.Name]
						if target := packageFor(imported); !shadowed && target != "" {
							key = target + "::" + name.Sel.Name
						}
					}
				}
				keys := append([]string{key}, dispatch[call]...)
				for _, key := range keys {
					targets := functions[key]
					if len(targets) != 1 || parameters[targets[0]] == "" {
						continue
					}
					for _, parent := range prefix(index, call.Args[0], map[string]bool{}, 0) {
						mount := goMount{parent.prefix, scope.path, scope.positions.Position(call.Pos()).Line}
						found := false
						for _, old := range mounts[targets[0]] {
							if old.prefix == mount.prefix {
								found = true
							}
						}
						if !found && len(mounts[targets[0]]) < 20 {
							mounts[targets[0]] = append(mounts[targets[0]], mount)
							changed = true
						}
					}
				}
				return true
			})
		}
		if !changed {
			break
		}
	}
	result := map[string][]map[string]any{}
	for index, scope := range scopes {
		ast.Inspect(scope.function.Body, func(node ast.Node) bool {
			if _, closure := node.(*ast.FuncLit); closure {
				return false
			}
			call, ok := node.(*ast.CallExpr)
			if !ok || len(call.Args) < 2 {
				return true
			}
			selected, ok := call.Fun.(*ast.SelectorExpr)
			if !ok {
				return true
			}
			method := selected.Sel.Name
			if !strings.Contains("|GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|", "|"+method+"|") {
				return true
			}
			literal, ok := call.Args[0].(*ast.BasicLit)
			if !ok || literal.Kind != token.STRING {
				return true
			}
			route, err := strconv.Unquote(literal.Value)
			if err != nil {
				return true
			}
			parents := prefix(index, selected.X, map[string]bool{}, 0)
			if len(parents) == 0 {
				return true
			}
			for _, parent := range parents {
				row := map[string]any{"path": join(parent.prefix, route), "method": method, "line": scope.positions.Position(call.Pos()).Line, "_position": int(call.Pos()), "kind": "server_route", "basis": "Go_AST_typed_Gin_registration", "mount_resolution": "static_default_mount_chain", "mount_evidence": []map[string]any{{"file": parent.file, "line": parent.line, "prefix": parent.prefix}}}
				if handler, ok := call.Args[len(call.Args)-1].(*ast.Ident); ok {
					if _, shadowed := scope.values[handler.Name]; !shadowed {
						matches := functions[pathpkg.Dir(scope.path)+"::"+handler.Name]
						if len(matches) == 1 && scopes[matches[0]].path == scope.path {
							row["handler"] = handler.Name
						}
					}
				}
				result[scope.path] = append(result[scope.path], row)
			}
			return true
		})
	}
	return result
}
