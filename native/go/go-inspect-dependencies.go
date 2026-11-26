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

// Source references are review candidates, never proof of a runtime call or edit.
// Resolve only declarations in the supplied snapshot. No downloads or execution.
func goSourceDependencies(sources map[string]string) map[string][]map[string]any {
	type unit struct {
		name, pkg, importPath string
		tree                  *ast.File
		positions             *token.FileSet
	}
	type declaration struct {
		file, symbol string
		line         int
		function     bool
	}
	modules := map[string]string{}
	for name, text := range sources {
		if pathpkg.Base(name) != "go.mod" {
			continue
		}
		for _, line := range strings.Split(text, "\n") {
			fields := strings.Fields(line)
			if len(fields) >= 2 && fields[0] == "module" {
				value := fields[1]
				if unquoted, err := strconv.Unquote(value); err == nil {
					value = unquoted
				}
				modules[pathpkg.Dir(name)] = value
				break
			}
		}
	}
	units := []unit{}
	packages := map[string]map[string]bool{}
	decls := map[string][]declaration{}
	valueTypes := make(map[string]*packageValueTypes)
	for name, text := range sources {
		if !strings.HasSuffix(name, ".go") {
			continue
		}
		positions := token.NewFileSet()
		tree, err := parser.ParseFile(positions, name, text, parser.AllErrors)
		if err != nil || tree == nil {
			continue
		}
		dir, root, modulePath := pathpkg.Dir(name), "", ""
		for candidate, value := range modules {
			if (candidate == "." || dir == candidate || strings.HasPrefix(dir, candidate+"/")) && (modulePath == "" || len(candidate) > len(root)) {
				root, modulePath = candidate, value
			}
		}
		importPath := ""
		if modulePath != "" {
			relative := strings.TrimPrefix(strings.TrimPrefix(dir, root), "/")
			if root == "." {
				relative = dir
			}
			importPath = modulePath
			if relative != "" && relative != "." {
				importPath += "/" + relative
			}
		}
		// Directory identity keeps independent modules and equal package names apart.
		pkg := dir + "::" + tree.Name.Name
		if valueTypes[pkg] == nil {
			valueTypes[pkg] = newPackageValueTypes()
		}
		valueTypes[pkg].collect(tree)
		units = append(units, unit{name, pkg, importPath, tree, positions})
		// Only ordinary files establish an importable package. An external
		// test package shares its directory and module path with the package under test.
		if importPath != "" && !strings.HasSuffix(name, "_test.go") {
			if packages[importPath] == nil {
				packages[importPath] = map[string]bool{}
			}
			packages[importPath][pkg] = true
		}
		add := func(symbol string, node ast.Node, function bool) {
			key := pkg + "::" + symbol
			decls[key] = append(decls[key], declaration{name, symbol, positions.Position(node.Pos()).Line, function})
		}
		for _, node := range tree.Decls {
			switch item := node.(type) {
			case *ast.FuncDecl:
				name := item.Name.Name
				if item.Recv != nil && len(item.Recv.List) == 1 {
					name = declarationReceiver(item.Recv.List[0].Type) + "." + name
				}
				add(name, item, true)
			case *ast.GenDecl:
				for _, spec := range item.Specs {
					switch value := spec.(type) {
					case *ast.TypeSpec:
						add(value.Name.Name, value, false)
					case *ast.ValueSpec:
						for _, named := range value.Names {
							add(named.Name, value, false)
						}
					}
				}
			}
		}
	}
	sort.Slice(units, func(i, j int) bool { return units[i].name < units[j].name })
	result := map[string][]map[string]any{}
	for _, u := range units {
		aliases := map[string][]string{}
		importNames := map[string]bool{}
		dotImport := false
		for _, spec := range u.tree.Imports {
			value, err := strconv.Unquote(spec.Path.Value)
			if err != nil {
				continue
			}
			if spec.Name != nil && spec.Name.Name == "." {
				dotImport = true
				continue
			}
			if spec.Name != nil && spec.Name.Name == "_" {
				continue
			}
			importName := pathpkg.Base(value)
			if spec.Name != nil {
				importName = spec.Name.Name
			}
			importNames[importName] = true
			if len(packages[value]) != 1 {
				continue
			}
			for pkg := range packages[value] {
				alias := pkg[strings.LastIndex(pkg, "::")+2:]
				if spec.Name != nil {
					alias = spec.Name.Name
				}
				aliases[alias] = append(aliases[alias], pkg)
			}
		}
		seen := map[string]bool{}
		emit := func(pkg, symbol, owner string, node ast.Node, call bool) {
			found := decls[pkg+"::"+symbol]
			if len(found) != 1 || !found[0].function {
				return
			}
			d := found[0]
			if strings.HasSuffix(d.file, "_test.go") &&
				(!strings.HasSuffix(u.name, "_test.go") || pathpkg.Dir(d.file) != pathpkg.Dir(u.name)) {
				return
			}
			pos := u.positions.Position(node.Pos())
			line := pos.Line
			key := d.file + "::" + owner + "::" + symbol + "::" + strconv.Itoa(pos.Offset) + "::" + strconv.FormatBool(call)
			if seen[key] {
				return
			}
			seen[key] = true
			result[u.name] = append(result[u.name], map[string]any{"target": d.file, "line": line, "column": u.positions.Position(node.Pos()).Column, "target_line": d.line, "symbol": symbol, "from_symbol": owner, "kind": "Go_AST_source_reference", "direct_call": call})
		}
		for _, top := range u.tree.Decls {
			owner, receiver, receiverType := "", (*ast.Ident)(nil), ""
			if group, ok := top.(*ast.GenDecl); ok {
				for _, spec := range group.Specs {
					if value, ok := spec.(*ast.ValueSpec); ok {
						for _, named := range value.Names {
							owner += " " + named.Name
						}
					}
				}
				owner = strings.TrimSpace(owner)
			}
			if function, ok := top.(*ast.FuncDecl); ok {
				owner = function.Name.Name
				if function.Recv != nil && len(function.Recv.List) == 1 && len(function.Recv.List[0].Names) == 1 {
					receiver, receiverType = function.Recv.List[0].Names[0], declarationReceiver(function.Recv.List[0].Type)
					owner = receiverType + "." + owner
					ast.Inspect(function.Body, func(node ast.Node) bool {
						var targets []ast.Expr
						switch assignment := node.(type) {
						case *ast.AssignStmt:
							targets = assignment.Lhs
						case *ast.RangeStmt:
							if assignment.Tok == token.ASSIGN {
								targets = []ast.Expr{assignment.Key, assignment.Value}
							}
						}
						for _, lhs := range targets {
							if id, ok := lhs.(*ast.Ident); ok && id.Obj == receiver.Obj {
								receiverType = ""
							}
						}
						return true
					})
				}
			}
			invoked := map[*ast.SelectorExpr]bool{}
			ast.Inspect(top, func(node ast.Node) bool {
				switch item := node.(type) {
				case *ast.FuncLit:
					return false
				case *ast.CallExpr:
					if sel, ok := item.Fun.(*ast.SelectorExpr); ok {
						invoked[sel] = true
					}
					if id, ok := item.Fun.(*ast.Ident); ok && !dotImport && (id.Obj == nil || id.Obj == u.tree.Scope.Lookup(id.Name)) {
						emit(u.pkg, id.Name, owner, item, true)
					}
				case *ast.SelectorExpr:
					id, ok := item.X.(*ast.Ident)
					if !ok {
						if !dotImport {
							if concrete := valueTypes[u.pkg].fromExpression(item.X, 0); concrete != "" {
								emit(u.pkg, concrete+"."+item.Sel.Name, owner, item, invoked[item])
							}
						}
						break
					}
					if receiver != nil && receiverType != "" && id.Obj != nil && id.Obj == receiver.Obj {
						emit(u.pkg, receiverType+"."+item.Sel.Name, owner, item, invoked[item])
						break
					}
					if !dotImport && !(id.Obj == nil && (importNames[id.Name] || len(aliases[id.Name]) != 0)) {
						if concrete := valueTypes[u.pkg].receiver(id, 0); concrete != "" {
							emit(u.pkg, concrete+"."+item.Sel.Name, owner, item, invoked[item])
							break
						}
					}
					// Local bindings and package-level declarations shadow imported names.
					if id.Obj == nil && len(decls[u.pkg+"::"+id.Name]) == 0 && len(aliases[id.Name]) == 1 && ast.IsExported(item.Sel.Name) {
						emit(aliases[id.Name][0], item.Sel.Name, owner, item, invoked[item])
					}
				}
				return true
			})
		}
	}
	return result
}
