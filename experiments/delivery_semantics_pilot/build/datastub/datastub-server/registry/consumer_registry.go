package registry

import (
	"sync"
	"time"

	"github.com/fudan-se/kubeedge/datastub/types"
)

var (
	// ConsumerRegistryCache is the single in-memory view of the currently effective consumer config.
	ConsumerRegistryCache = make(map[string]map[string][]types.ConsumerSubscription)
	ConsumerRegistryMutex sync.RWMutex
)

func indexSubscriptions(subs []types.ConsumerSubscription) map[string]map[string][]types.ConsumerSubscription {
	registry := make(map[string]map[string][]types.ConsumerSubscription)
	for _, sub := range subs {
		if sub.AppID == "" || sub.DeviceName == "" || sub.DeviceTopic == "" {
			continue
		}
		if registry[sub.DeviceName] == nil {
			registry[sub.DeviceName] = make(map[string][]types.ConsumerSubscription)
		}
		registry[sub.DeviceName][sub.DeviceTopic] = upsertSubscription(registry[sub.DeviceName][sub.DeviceTopic], sub)
	}
	return registry
}

func upsertSubscription(subs []types.ConsumerSubscription, sub types.ConsumerSubscription) []types.ConsumerSubscription {
	for i, old := range subs {
		if old.AppID == sub.AppID {
			subs[i] = sub
			return subs
		}
	}
	return append(subs, sub)
}

// ReplaceConsumerRegistryCache replaces the effective runtime cache from ConfigMap-backed config.
func ReplaceConsumerRegistryCache(subs []types.ConsumerSubscription) {
	ConsumerRegistryMutex.Lock()
	defer ConsumerRegistryMutex.Unlock()
	ConsumerRegistryCache = indexSubscriptions(subs)
}

// GetConsumers returns the cached effective config for one device_name + device_topic.
func GetConsumers(deviceName, deviceTopic string) []types.ConsumerSubscription {
	ConsumerRegistryMutex.RLock()
	defer ConsumerRegistryMutex.RUnlock()
	subs := ConsumerRegistryCache[deviceName][deviceTopic]
	copied := make([]types.ConsumerSubscription, len(subs))
	copy(copied, subs)
	return copied
}

// GetConsumersByAppID returns all cached subscriptions for one app.
func GetConsumersByAppID(appID string) []types.ConsumerSubscription {
	ConsumerRegistryMutex.RLock()
	defer ConsumerRegistryMutex.RUnlock()
	var result []types.ConsumerSubscription
	for _, topics := range ConsumerRegistryCache {
		for _, subs := range topics {
			for _, sub := range subs {
				if sub.AppID == appID {
					result = append(result, sub)
				}
			}
		}
	}
	return result
}

// PruneConsumersSync 清理过期的 Consumer (可选)
func PruneConsumersSync(timeout time.Duration) {
	// 先简单留着，如有需要可以清理
}
