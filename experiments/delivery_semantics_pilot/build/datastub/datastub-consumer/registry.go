package main

import (
	"context"
	"github.com/fudan-se/kubeedge/datastub/pkg/registryclient"
	"sync"
	"time"
)

var registryMu sync.Mutex
var registry *registryclient.Service
var serviceContext = context.Background()

func getRegistry() *registryclient.Service {
	registryMu.Lock()
	defer registryMu.Unlock()
	if registry == nil || registry.Base != config.CloudRegistryURL {
		if registry != nil {
			registry.Close()
		}
		registry = registryclient.NewService(serviceContext, config.CloudRegistryURL, config.RegistryClient, time.Minute)
	}
	return registry
}
