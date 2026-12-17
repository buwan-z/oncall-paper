package handlers

import (
	"encoding/json"
	"net/http"
	"strings"
	"time"

	"github.com/fudan-se/kubeedge/datastub/datastub-server/config"
	"github.com/fudan-se/kubeedge/datastub/datastub-server/consumerconfig"
	reg "github.com/fudan-se/kubeedge/datastub/datastub-server/registry"
	"github.com/fudan-se/kubeedge/datastub/types"
	"k8s.io/klog/v2"
)

type RegisterProducerResponse struct {
	Success bool   `json:"success"`
	Message string `json:"message"`
	Error   string `json:"error,omitempty"`
}

// Register producer data-source address.
func RegisterProducer(w http.ResponseWriter, r *http.Request, conf *config.DataStubServerConfig) {
	// 在处理请求前进行惰性 prune
	reg.PruneProducersSync(conf)

	w.Header().Set("Content-Type", "application/json")

	if r.Method != http.MethodPost {
		response := RegisterProducerResponse{
			Success: false,
			Message: "Method Not Allowed",
			Error:   "Only POST method is allowed",
		}
		w.WriteHeader(http.StatusMethodNotAllowed)
		json.NewEncoder(w).Encode(response)
		return
	}

	var producer types.ProducerInfo
	decoder := json.NewDecoder(r.Body)
	decoder.DisallowUnknownFields()
	err := decoder.Decode(&producer)
	if err != nil {
		response := RegisterProducerResponse{
			Success: false,
			Message: "Failed to decode JSON data",
			Error:   err.Error(),
		}
		w.WriteHeader(http.StatusBadRequest)
		json.NewEncoder(w).Encode(response)
		return
	}
	if err := validateProducerInfo(producer); err != nil {
		response := RegisterProducerResponse{
			Success: false,
			Message: "Invalid producer data-source address",
			Error:   err.Error(),
		}
		w.WriteHeader(http.StatusBadRequest)
		json.NewEncoder(w).Encode(response)
		return
	}

	reg.RegistryMutex.Lock()
	defer reg.RegistryMutex.Unlock()

	// Set the registration time
	producer.LastRegisteredTime = types.NewAPITime(time.Now())

	deviceTopic := producer.DeviceTopic

	flag := false
	for i, p := range reg.ProducerRegistry[deviceTopic] {
		if p.DeviceName == producer.DeviceName {
			flag = true
			reg.ProducerRegistry[deviceTopic][i].DeviceAddress = producer.DeviceAddress
			reg.ProducerRegistry[deviceTopic][i].DeviceTopic = producer.DeviceTopic
			reg.ProducerRegistry[deviceTopic][i].DeviceName = producer.DeviceName
			reg.ProducerRegistry[deviceTopic][i].LastRegisteredTime = producer.LastRegisteredTime
			break
		}
	}

	if !flag {
		reg.ProducerRegistry[deviceTopic] = append(reg.ProducerRegistry[deviceTopic], producer)
	}

	response := RegisterProducerResponse{
		Success: true,
		Message: "Producer registered successfully",
	}
	w.WriteHeader(http.StatusOK)
	json.NewEncoder(w).Encode(response)

	klog.V(4).Infof("Producer registered successfully: (%v, %v, %v)", producer.DeviceName, producer.DeviceTopic, producer.DeviceAddress)
}

func validateProducerInfo(producer types.ProducerInfo) error {
	if strings.TrimSpace(producer.DeviceName) == "" {
		return consumerconfig.NewHTTPError(http.StatusBadRequest, "device_name is required")
	}
	if strings.TrimSpace(producer.DeviceTopic) == "" {
		return consumerconfig.NewHTTPError(http.StatusBadRequest, "device_topic is required")
	}
	if strings.TrimSpace(producer.DeviceAddress) == "" {
		return consumerconfig.NewHTTPError(http.StatusBadRequest, "device_address is required")
	}
	return nil
}
