package handlers

import (
	"encoding/json"
	"net/http"

	"github.com/fudan-se/kubeedge/datastub/datastub-server/config"
	reg "github.com/fudan-se/kubeedge/datastub/datastub-server/registry"
)

// Get producer address registry snapshot.
func GetAllProducers(w http.ResponseWriter, r *http.Request, conf *config.DataStubServerConfig) {
	// 在处理请求前进行惰性 prune
	reg.PruneProducersSync(conf)

	if r.Method != http.MethodGet {
		http.Error(w, "Method Not Allowed", http.StatusMethodNotAllowed)
		return
	}

	reg.RegistryMutex.Lock()
	defer reg.RegistryMutex.Unlock()

	response, err := json.Marshal(reg.ProducerRegistry)
	if err != nil {
		http.Error(w, "Failed to encode JSON data", http.StatusInternalServerError)
		return
	}

	w.Header().Set("Content-Type", "application/json")
	w.Write(response)
}
