package main

import (
	"go/ast"
	"go/token"
)

// Infer concrete receivers from declarations in the snapshot. No module loader
// or execution of target code is needed. Ambiguous build variants stay unknown.
type packageValueTypes struct {
	types     map[string][]*ast.TypeSpec
	factories map[string][]ast.Expr
	methods   map[string][]ast.Expr
	globals   map[string][]*ast.ValueSpec
}

func newPackageValueTypes() *packageValueTypes {
	return &packageValueTypes{
		types: make(map[string][]*ast.TypeSpec), factories: make(map[string][]ast.Expr),
		methods: make(map[string][]ast.Expr), globals: make(map[string][]*ast.ValueSpec),
	}
}

func (p *packageValueTypes) collect(file *ast.File) {
	for _, decl := range file.Decls {
		switch decl := decl.(type) {
		case *ast.FuncDecl:
			var result ast.Expr
			if fields := decl.Type.Results; fields != nil && fields.NumFields() == 1 {
				result = fields.List[0].Type
			}
			if decl.Recv == nil {
				p.factories[decl.Name.Name] = append(p.factories[decl.Name.Name], result)
			} else if len(decl.Recv.List) == 1 {
				key := declarationReceiver(decl.Recv.List[0].Type) + "." + decl.Name.Name
				p.methods[key] = append(p.methods[key], result)
			}
		case *ast.GenDecl:
			for _, spec := range decl.Specs {
				switch spec := spec.(type) {
				case *ast.TypeSpec:
					p.types[spec.Name.Name] = append(p.types[spec.Name.Name], spec)
				case *ast.ValueSpec:
					for _, name := range spec.Names {
						p.globals[name.Name] = append(p.globals[name.Name], spec)
					}
				}
			}
		}
	}
}

func (p *packageValueTypes) concrete(expr ast.Expr) string {
	switch t := expr.(type) {
	case *ast.ParenExpr:
		return p.concrete(t.X)
	case *ast.StarExpr:
		return p.concrete(t.X)
	case *ast.IndexExpr:
		return p.concrete(t.X)
	case *ast.IndexListExpr:
		return p.concrete(t.X)
	case *ast.Ident:
		decls := p.types[t.Name]
		if len(decls) != 1 || decls[0].Assign.IsValid() || (t.Obj != nil && t.Obj.Decl != decls[0]) {
			return ""
		}
		switch decls[0].Type.(type) {
		case *ast.StructType, *ast.ArrayType, *ast.MapType, *ast.ChanType, *ast.FuncType:
			return t.Name
		}
	}
	return ""
}

func (p *packageValueTypes) fromExpression(expr ast.Expr, depth int) string {
	if depth > 12 {
		return ""
	}
	switch e := expr.(type) {
	case *ast.Ident:
		return p.receiver(e, depth+1)
	case *ast.TypeAssertExpr:
		return p.concrete(e.Type)
	case *ast.ParenExpr:
		return p.fromExpression(e.X, depth+1)
	case *ast.UnaryExpr:
		if e.Op == token.AND {
			return p.fromExpression(e.X, depth+1)
		}
	case *ast.CompositeLit:
		return p.concrete(e.Type)
	case *ast.CallExpr:
		if sel, ok := e.Fun.(*ast.SelectorExpr); ok {
			owner := p.fromExpression(sel.X, depth+1)
			if results := p.methods[owner+"."+sel.Sel.Name]; owner != "" && len(results) == 1 {
				return p.concrete(results[0])
			}
			return ""
		}
		fn, ok := e.Fun.(*ast.Ident)
		if !ok || (fn.Obj != nil && fn.Obj.Kind != ast.Fun) {
			return ""
		}
		if candidates := p.factories[fn.Name]; len(candidates) == 1 {
			return p.concrete(candidates[0])
		}
	}
	return ""
}

func (p *packageValueTypes) receiver(id *ast.Ident, depth int) string {
	if depth > 12 {
		return ""
	}
	var decl any
	if id.Obj != nil {
		if id.Obj.Kind != ast.Var {
			return ""
		}
		decl = id.Obj.Decl
	} else if globals := p.globals[id.Name]; len(globals) == 1 {
		decl = globals[0]
	}
	switch d := decl.(type) {
	case *ast.Field:
		return p.concrete(d.Type)
	case *ast.ValueSpec:
		if d.Type != nil {
			return p.concrete(d.Type)
		}
		if len(d.Names) == len(d.Values) {
			for i, n := range d.Names {
				if n.Name == id.Name {
					return p.fromExpression(d.Values[i], depth+1)
				}
			}
		}
	case *ast.AssignStmt:
		if d.Tok == token.DEFINE && len(d.Lhs) == len(d.Rhs) {
			for i, lhs := range d.Lhs {
				if n, ok := lhs.(*ast.Ident); ok && n.Obj == id.Obj {
					return p.fromExpression(d.Rhs[i], depth+1)
				}
			}
		}
	}
	return ""
}
