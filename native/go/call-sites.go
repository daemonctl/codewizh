package main

import (
	"go/ast"
	"go/token"
	"strings"
)

// Match the exact callee token and owner. An indirect callback or a selector
// without a locally proven receiver stays visible as an unresolved call site.
func goCallSites(file string, tree *ast.File, positions *token.FileSet, refs []map[string]any) []map[string]any {
	type site struct {
		line, column int
		owner, label string
	}
	targets := map[site][][]string{}
	for _, ref := range refs {
		if ref["direct_call"] != true {
			continue
		}
		symbol := ref["symbol"].(string)
		key := site{ref["line"].(int), ref["column"].(int), ref["from_symbol"].(string), symbol[strings.LastIndex(symbol, ".")+1:]}
		targets[key] = append(targets[key], []string{ref["target"].(string), ref["symbol"].(string)})
	}
	var rows []map[string]any
	for _, decl := range tree.Decls {
		fn, ok := decl.(*ast.FuncDecl)
		if !ok || fn.Body == nil {
			continue
		}
		owner := fn.Name.Name
		if fn.Recv != nil && len(fn.Recv.List) != 0 {
			owner = declarationReceiver(fn.Recv.List[0].Type) + "." + owner
		}
		ast.Inspect(fn.Body, func(n ast.Node) bool {
			if _, nested := n.(*ast.FuncLit); nested {
				return false
			}
			call, ok := n.(*ast.CallExpr)
			if !ok {
				return true
			}
			label := "<dynamic>"
			switch c := call.Fun.(type) {
			case *ast.Ident:
				label = c.Name
			case *ast.SelectorExpr:
				label = c.Sel.Name
			}
			pos := positions.Position(call.Fun.Pos())
			found := targets[site{pos.Line, pos.Column, owner, label}]
			if found == nil {
				found = [][]string{}
			}
			rows = append(rows, map[string]any{"owner": owner, "label": label, "line": pos.Line,
				"targets": found, "rule": "go_scoped_call", "kind": "calls"})
			return true
		})
	}
	return rows
}
