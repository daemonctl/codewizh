package records

import "net/http"

func WriteRecords(w http.ResponseWriter, r *http.Request) {
	_, _ = w.Write([]byte(ReadStore()))
}

func Routes(mux *http.ServeMux) {
	mux.HandleFunc("GET /records", WriteRecords)
}
