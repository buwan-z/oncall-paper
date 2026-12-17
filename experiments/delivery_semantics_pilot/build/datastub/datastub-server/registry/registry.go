package registry

import (
	"sync"
	"time"

	"github.com/fudan-se/kubeedge/datastub/datastub-server/config"
	"github.com/fudan-se/kubeedge/datastub/datastub-server/utils"
	"github.com/fudan-se/kubeedge/datastub/types"
	"k8s.io/klog/v2"
)

var (
	ProducerRegistry = make(map[string][]types.ProducerInfo) // 按 topic 维护的生产者注册表
	RegistryMutex    sync.RWMutex
)

func UnregisterProducer(deviceName string) {
	RegistryMutex.Lock()
	defer RegistryMutex.Unlock()

	for topic, producers := range ProducerRegistry {
		ProducerRegistry[topic] = utils.FilterItems(
			producers,
			func(p types.ProducerInfo) bool {
				return p.DeviceName != deviceName
			},
		)

		if len(ProducerRegistry[topic]) == 0 {
			delete(ProducerRegistry, topic)
		}
	}
}

func realPruneProducers(timeout time.Duration) error {
	RegistryMutex.Lock()
	defer RegistryMutex.Unlock()

	now := time.Now()
	prunedCount := 0

	for topic, producers := range ProducerRegistry {
		var validProducers []types.ProducerInfo
		for _, producer := range producers {
			// Check if the producer registration has exceeded its TTL
			if now.Sub(producer.LastRegisteredTime.Time) <= timeout {
				validProducers = append(validProducers, producer)
			} else {
				klog.Infof("Pruning producer %s for topic %s (last registered: %v, TTL: %v)",
					producer.DeviceName, topic, producer.LastRegisteredTime, timeout)
				prunedCount++
			}
		}

		if len(validProducers) == 0 {
			delete(ProducerRegistry, topic)
		} else {
			ProducerRegistry[topic] = validProducers
		}
	}

	if prunedCount > 0 {
		klog.Infof("Pruned %d producers based on TTL expiration", prunedCount)
	}

	return nil
}

// PruneProducersSync 同步执行 prune 操作，用于在处理请求时调用
func PruneProducersSync(conf *config.DataStubServerConfig) {
	timeout, err := time.ParseDuration(conf.ProducerTTL)
	if err != nil {
		klog.Errorf("PruneProducersSync: Failed to parse producer TTL: %v", err)
		return
	}

	err = realPruneProducers(timeout)
	if err != nil {
		klog.Errorf("PruneProducersSync: Failed to prune producers: %v", err)
	}
}
