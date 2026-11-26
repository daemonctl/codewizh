package records

import "testing"

func TestReadStore(t *testing.T) {
	if ReadStore() != "Ada" { t.Fatal("record changed") }
}
