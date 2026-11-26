package main

import (
	"go/ast"
	"go/parser"
	"go/token"
	"strconv"
	"strings"
)

// Standard-library ServeMux registrations. A handler argument is a source
// candidate, not proof that an arbitrary middleware wrapper invokes it.
func standardHTTPRoutes(sources map[string]string, dependencies map[string][]map[string]any) map[string][]map[string]any {
	result := map[string][]map[string]any{}
	for file, text := range sources {
		if !strings.HasSuffix(file, ".go") || strings.HasSuffix(file, "_test.go") {
			continue
		}
		positions := token.NewFileSet()
		tree, err := parser.ParseFile(positions, file, text, parser.AllErrors)
		if err != nil || tree == nil {
			continue
		}
		aliases := map[string]bool{}
		for _, imp := range tree.Imports {
			name, _ := strconv.Unquote(imp.Path.Value)
			if name == "net/http" {
				alias := "http"
				if imp.Name != nil {
					alias = imp.Name.Name
				}
				aliases[alias] = true
			}
		}
		packageMember := func(expr ast.Expr, member string) bool {
			s, ok := expr.(*ast.SelectorExpr)
			if !ok || s.Sel.Name != member {
				return false
			}
			id, ok := s.X.(*ast.Ident)
			return ok && id.Obj == nil && aliases[id.Name] && tree.Scope.Lookup(id.Name) == nil
		}
		// Object identity handles local shadowing; fields require the same receiver.
		type binding struct {
			object *ast.Object
			field  string
		}
		identity := func(expr ast.Expr) binding {
			switch n := expr.(type) {
			case *ast.Ident:
				return binding{n.Obj, ""}
			case *ast.SelectorExpr:
				if id, ok := n.X.(*ast.Ident); ok {
					return binding{id.Obj, n.Sel.Name}
				}
			}
			return binding{}
		}
		for _, declaration := range tree.Decls {
			function, ok := declaration.(*ast.FuncDecl)
			if !ok || function.Body == nil {
				continue
			}
			writes := map[binding]int{}
			constructors := map[binding]token.Pos{}
			for _, param := range function.Type.Params.List {
				if ptr, ok := param.Type.(*ast.StarExpr); ok && packageMember(ptr.X, "ServeMux") {
					for _, n := range param.Names {
						key := identity(n)
						writes[key] = 1
						constructors[key] = function.Pos()
					}
				}
			}
			topLevel := map[ast.Node]bool{}
			for _, statement := range function.Body.List {
				topLevel[statement] = true
				if group, ok := statement.(*ast.DeclStmt); ok {
					if declaration, ok := group.Decl.(*ast.GenDecl); ok {
						for _, spec := range declaration.Specs {
							topLevel[spec] = true
						}
					}
				}
			}
			ast.Inspect(function.Body, func(node ast.Node) bool {
				if assignment, ok := node.(*ast.AssignStmt); ok {
					for i, left := range assignment.Lhs {
						id := identity(left)
						if id.object == nil {
							continue
						}
						writes[id]++
						if topLevel[assignment] && len(assignment.Lhs) == len(assignment.Rhs) {
							if call, ok := assignment.Rhs[i].(*ast.CallExpr); ok && len(call.Args) == 0 && packageMember(call.Fun, "NewServeMux") {
								constructors[id] = assignment.End()
							}
						}
					}
				}
				if value, ok := node.(*ast.ValueSpec); ok {
					for i, name := range value.Names {
						id := identity(name)
						writes[id]++
						if topLevel[value] && len(value.Names) == len(value.Values) {
							if call, ok := value.Values[i].(*ast.CallExpr); ok && len(call.Args) == 0 && packageMember(call.Fun, "NewServeMux") {
								constructors[id] = value.End()
							}
						}
					}
				}
				// A field on a rebound receiver cannot retain its previous mux identity.
				return true
			})
			ast.Inspect(function.Body, func(node ast.Node) bool {
				if _, nested := node.(*ast.FuncLit); nested {
					return false
				}
				call, ok := node.(*ast.CallExpr)
				if !ok || len(call.Args) != 2 {
					return true
				}
				selected, ok := call.Fun.(*ast.SelectorExpr)
				if !ok || selected.Sel.Name != "HandleFunc" && selected.Sel.Name != "Handle" {
					return true
				}
				id := identity(selected.X)
				global := packageMember(call.Fun, selected.Sel.Name)
				if !global && (id.object == nil || writes[id] != 1 || constructors[id] == 0 || constructors[id] >= call.Pos() || id.field != "" && writes[binding{id.object, ""}] != 0) {
					return true
				}
				literal, ok := call.Args[0].(*ast.BasicLit)
				if !ok || literal.Kind != token.STRING {
					return true
				}
				pattern, err := strconv.Unquote(literal.Value)
				if err != nil {
					return true
				}
				method, route := "ALL", pattern
				if parts := strings.Fields(pattern); len(parts) == 2 {
					method, route = parts[0], parts[1]
				} else if len(parts) != 1 {
					return true
				}
				if !strings.HasPrefix(route, "/") || !strings.Contains("|ALL|GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|CONNECT|TRACE|", "|"+method+"|") {
					return true
				}
				methods := []string{method}
				if method == "GET" {
					methods = append(methods, "HEAD")
				}
				argumentPositions := map[[2]int]bool{}
				ast.Inspect(call.Args[1], func(node ast.Node) bool {
					if node == nil {
						return false
					}
					if _, nested := node.(*ast.FuncLit); nested {
						return false
					}
					p := positions.Position(node.Pos())
					argumentPositions[[2]int{p.Line, p.Column}] = true
					return true
				})
				candidates := map[string]map[string]any{}
				for _, ref := range dependencies[file] {
					if argumentPositions[[2]int{ref["line"].(int), ref["column"].(int)}] {
						candidates[ref["target"].(string)+"::"+ref["symbol"].(string)] = ref
					}
				}
				for _, verb := range methods {
					row := map[string]any{"path": route, "method": verb, "line": positions.Position(call.Pos()).Line, "kind": "server_route", "mount_resolution": "static_default_mount_chain", "basis": "Go_AST_net_http_registration", "method_basis": "declared_pattern", "mount_evidence": []map[string]any{{"file": file, "line": positions.Position(call.Pos()).Line, "prefix": "", "basis": "source_default_not_runtime_configuration"}}}
					if verb != method {
						row["method_basis"] = "net_http_GET_includes_HEAD"
					}
					if id, ok := call.Args[1].(*ast.Ident); ok && id.Obj != nil && id.Obj.Kind == ast.Fun {
						row["handler"], row["handler_file"], row["handler_binding"] = id.Name, file, "direct_source_argument"
					} else if len(candidates) == 1 {
						for _, ref := range candidates {
							row["handler"] = ref["symbol"]
							row["handler_file"] = ref["target"]
							row["handler_binding"] = "source_argument_candidate"
							if _, ok := call.Args[1].(*ast.SelectorExpr); ok {
								row["handler_binding"] = "direct_source_argument"
							}
						}
					}
					result[file] = append(result[file], row)
				}
				return true
			})
		}
	}
	return result
}
