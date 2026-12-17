package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/fudan-se/kubeedge/datastub/pkg/registryclient"
)

func TestWarmPublishDoesNotWaitForRegistrationOrRegistryOutage(t *testing.T) {
	oldConfig, oldRegistry, oldPublishers := config, registry, publishers
	defer func() { config, registry, publishers = oldConfig, oldRegistry, oldPublishers }()
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodPost {
			select {
			case <-r.Context().Done():
			case <-time.After(time.Second):
			}
			return
		}
		w.Write([]byte(`[{"app_id":"a","device_name":"d","device_topic":"event_t","device_fields":["*"]}]`))
	}))
	config = Config{CloudRegistryURL: s.URL, nodeIP: "192.0.2.1", parsedChannels: map[string]PublisherChannelConfig{ChannelStructured: {Port: 20000}}}
	registry = registryclient.NewService(context.Background(), s.URL, registryclient.Config{}, time.Minute)
	defer registry.Close()
	sender := &fakePublisher{}
	worker := newPublisherWorkerForTest(ChannelStructured, OverflowBackpressure, sender, 64)
	defer close(worker.jobs)
	publishers = map[string]*publisherWorker{ChannelStructured: worker}
	payload := []byte(`{"parsed":{"device_msg":{"x":1},"device_time":"2026-10-19 00:00:00.000"},"raw":"r"}`)
	started := time.Now()
	if err := publishDevicePayload(context.Background(), ChannelStructured, "d", "event_t", payload); err != nil {
		t.Fatal(err)
	}
	if time.Since(started) > 300*time.Millisecond {
		t.Fatal("registration blocked data path")
	}
	s.Close()
	before := registry.Client.Requests.Load()
	for i := 0; i < 100; i++ {
		if err := publishDevicePayload(context.Background(), ChannelStructured, "d", "event_t", payload); err != nil {
			t.Fatal(err)
		}
	}
	if registry.Client.Requests.Load() != before {
		t.Fatal("hot publications queried registry")
	}
	sender.mu.Lock()
	defer sender.mu.Unlock()
	if len(sender.messages) != 202 {
		t.Fatalf("raw/app messages=%d", len(sender.messages))
	}
}
