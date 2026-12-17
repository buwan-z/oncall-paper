package main

import (
	"context"
	"fmt"
	"github.com/fudan-se/kubeedge/datastub/pkg/registryclient"
	"github.com/fudan-se/kubeedge/datastub/types"
	"net/url"
	"sync/atomic"
	"time"
)

var registry *registryclient.Service
var skippedPolicies atomic.Uint64

// Registration never holds up a device publication.
func registerProducer(deviceName, topic string, port int) {
	key := url.Values{"device": {deviceName}, "topic": {topic}, "address": {fmt.Sprintf("tcp://%s:%d", config.nodeIP, port)}}
	registry.Registrations.Touch(key.Encode())
}

func getConsumersForTopic(ctx context.Context, deviceName, topic string) []types.ConsumerSubscription {
	q := url.Values{"device_name": {deviceName}, "device_topic": {topic}}
	wait, cancel := context.WithTimeout(ctx, min(config.RegistryClient.Defaults().RequestTimeout, 500*time.Millisecond))
	defer cancel()
	subs, err := registry.Subscriptions.Get(wait, registry.SubKey(q))
	if err != nil {
		skippedPolicies.Add(1)
		return nil
	}
	return subs
}
