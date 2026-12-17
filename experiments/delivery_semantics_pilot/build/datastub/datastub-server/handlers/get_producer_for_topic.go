package handlers

import (
	"encoding/json"
	"fmt"
	"math/rand"
	"net/http"

	"github.com/fudan-se/kubeedge/datastub/datastub-server/config"
	reg "github.com/fudan-se/kubeedge/datastub/datastub-server/registry"
	"github.com/fudan-se/kubeedge/datastub/datastub-server/utils"
	"github.com/fudan-se/kubeedge/datastub/types"
)

// Get producer data-source address by device_name and device_topic.
func GetProducerForTopic(w http.ResponseWriter, r *http.Request, conf *config.DataStubServerConfig) {
	// 在处理请求前进行惰性 prune
	reg.PruneProducersSync(conf)

	if r.Method != http.MethodGet {
		http.Error(w, "Method Not Allowed", http.StatusMethodNotAllowed)
		return
	}

	if err := rejectUnsupportedQuery(r, map[string]struct{}{
		"device_name":  {},
		"device_topic": {},
	}); err != nil {
		writeConsumerError(w, err)
		return
	}

	var TopicKey = "device_topic"
	var DeviceNameKey = "device_name"

	// 解析查询参数
	interested_keys := []string{TopicKey, DeviceNameKey}
	parsedQuery := utils.ParseQueryString(r.URL, interested_keys)

	if !parsedQuery[DeviceNameKey].Exists {
		http.Error(w, "Missing device_name query parameter", http.StatusBadRequest)
		return
	}
	if !parsedQuery[TopicKey].Exists {
		http.Error(w, "Missing device_topic query parameter", http.StatusBadRequest)
		return
	}

	reg.RegistryMutex.RLock()
	defer reg.RegistryMutex.RUnlock()

	// 1. 根据 device_topic 获取所有的生产者
	producers := reg.ProducerRegistry[parsedQuery[TopicKey].Value]
	// 2. 根据device_name过滤
	producers = utils.FilterItems(producers, func(p types.ProducerInfo) bool {
		return p.DeviceName == parsedQuery[DeviceNameKey].Value
	})

	if len(producers) == 0 {
		msg := fmt.Sprintf("No producer available given the condition: %s", parsedQuery.String())
		http.Error(w, msg, http.StatusNotFound)
		return
	}

	// 随机选择一个生产者地址返回给消费者
	selectedProducer := producers[rand.Intn(len(producers))]

	response, err := json.Marshal(selectedProducer)
	if err != nil {
		http.Error(w, "Failed to encode JSON data", http.StatusInternalServerError)
		return
	}

	w.Header().Set("Content-Type", "application/json")
	w.Write(response)
}
