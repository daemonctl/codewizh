package main

import (
	"go/ast"
	"go/token"
	"strconv"
	"strings"
)

// Accept package calls, or a DefaultClient.Do using a request assigned exactly once.
func outboundHTTP(tree *ast.File, positions *token.FileSet) []map[string]any {
	packages := map[string]bool{}
	for _, imp := range tree.Imports {
		path, _ := strconv.Unquote(imp.Path.Value)
		if path == "net/http" {
			name := "http"
			if imp.Name != nil {
				name = imp.Name.Name
			}
			packages[name] = true
		}
	}
	if len(packages) == 0 {
		return nil
	}
	member := func(expr ast.Expr) string {
		sel, ok := expr.(*ast.SelectorExpr)
		if !ok {
			return ""
		}
		id, ok := sel.X.(*ast.Ident)
		if !ok || id.Obj != nil || !packages[id.Name] || tree.Scope.Lookup(id.Name) != nil {
			return ""
		}
		return sel.Sel.Name
	}
	literal := func(expr ast.Expr) string {
		if l, ok := expr.(*ast.BasicLit); ok && l.Kind == token.STRING {
			if s, e := strconv.Unquote(l.Value); e == nil {
				return s
			}
		}
		return "?"
	}
	var rows []map[string]any
	for _, decl := range tree.Decls {
		fn, ok := decl.(*ast.FuncDecl)
		if !ok || fn.Body == nil {
			continue
		}
		owner := fn.Name.Name
		if fn.Recv != nil {
			owner = declarationReceiver(fn.Recv.List[0].Type) + "." + owner
		}
		requests := map[*ast.Object]*ast.CallExpr{}
		writes := map[*ast.Object]int{}
		ast.Inspect(fn.Body, func(n ast.Node) bool {
			if _, ok := n.(*ast.FuncLit); ok {
				return false
			}
			if a, ok := n.(*ast.AssignStmt); ok {
				for i, e := range a.Lhs {
					// A mutation through req.Method or req.URL.Path invalidates the literal.
					if sel, ok := e.(*ast.SelectorExpr); ok {
						var base ast.Expr = sel.X
						for {
							nested, ok := base.(*ast.SelectorExpr)
							if !ok {
								break
							}
							base = nested.X
						}
						if id, ok := base.(*ast.Ident); ok && id.Obj != nil {
							writes[id.Obj]++
						}
					}
					if id, ok := e.(*ast.Ident); ok && id.Obj != nil {
						writes[id.Obj]++
						if i == 0 && len(a.Rhs) == 1 {
							if c, ok := a.Rhs[0].(*ast.CallExpr); ok && member(c.Fun) == "NewRequest" && len(c.Args) == 3 {
								requests[id.Obj] = c
							}
						}
					}
				}
			}
			return true
		})
		ast.Inspect(fn.Body, func(n ast.Node) bool {
			if _, ok := n.(*ast.FuncLit); ok {
				return false
			}
			call, ok := n.(*ast.CallExpr)
			if !ok || len(call.Args) == 0 {
				return true
			}
			verb, url := "", "?"
			switch member(call.Fun) {
			case "Get", "Head", "Post":
				verb = strings.ToUpper(member(call.Fun))
				url = literal(call.Args[0])
			}
			if fn, ok := call.Fun.(*ast.SelectorExpr); ok && fn.Sel.Name == "Do" && member(fn.X) == "DefaultClient" && len(call.Args) == 1 {
				if id, ok := call.Args[0].(*ast.Ident); ok && writes[id.Obj] == 1 {
					if req := requests[id.Obj]; req != nil && req.Pos() < call.Pos() {
						verb = literal(req.Args[0])
						if m := member(req.Args[0]); strings.HasPrefix(m, "Method") {
							verb = strings.ToUpper(strings.TrimPrefix(m, "Method"))
						}
						url = literal(req.Args[1])
					}
				}
			}
			if verb != "" {
				rows = append(rows, map[string]any{"owner": owner, "line": positions.Position(call.Pos()).Line, "label": verb + " " + url, "kind": "http_request", "rule": "go_http_client", "targets": [][]string{}})
			}
			return true
		})
	}
	return rows
}
