package main

import (
	"context"
	"encoding/json"
	"sync"
	"testing"
	"time"

	"github.com/fudan-se/kubeedge/datastub/types"
)

type fakePublisher struct {
	mu        sync.Mutex
	messages  []fakeMessage
	active    int
	maxActive int
	block     <-chan struct{}
}

type fakeMessage struct {
	topic   string
	payload []byte
}

func (p *fakePublisher) SendMessage(parts ...interface{}) (int, error) {
	p.mu.Lock()
	p.active++
	if p.active > p.maxActive {
		p.maxActive = p.active
	}
	p.mu.Unlock()
	if p.block != nil {
		<-p.block
	}
	p.mu.Lock()
	defer p.mu.Unlock()
	p.active--
	p.messages = append(p.messages, fakeMessage{
		topic:   parts[0].(string),
		payload: parts[1].([]byte),
	})
	return len(parts), nil
}

func TestFieldsCacheKeyNormalizesFields(t *testing.T) {
	left := fieldsCacheKey([]string{" gnss_rmc_lon ", "gnss_rmc_lat", "gnss_rmc_lat"})
	right := fieldsCacheKey([]string{"gnss_rmc_lat", "gnss_rmc_lon"})
	if left != right {
		t.Fatalf("fieldsCacheKey mismatch: %q != %q", left, right)
	}
}

func TestFilterH2905PayloadExtractsFieldsFromDeviceMsgString(t *testing.T) {
	raw := []byte(`{"parsed":{"device_msg":"{\"gnss_rmc_lat\":31.3487766667,\"gnss_rmc_lon\":121.7443616667,\"gnss_rmc_sog\":0,\"ignored\":true}","device_time":"2026-01-16 06:58:32.000"},"raw":"ignored"}`)

	filtered := filterH2905Payload(raw, []string{"gnss_rmc_lat", "gnss_rmc_lon"}, filterLogContext{
		DeviceName: "gnss",
		Topic:      "event_on_full_rmc",
		AppID:      "app_location",
	})

	var got h2905FilteredPayload
	if err := json.Unmarshal(filtered, &got); err != nil {
		t.Fatal(err)
	}
	if got.DeviceTime != "2026-01-16 06:58:32.000" {
		t.Fatalf("device_time = %q, want mapper time", got.DeviceTime)
	}
	if len(got.DeviceMsg) != 2 {
		t.Fatalf("device_msg = %#v, want 2 fields", got.DeviceMsg)
	}
	if got.DeviceMsg["gnss_rmc_lat"] != 31.3487766667 || got.DeviceMsg["gnss_rmc_lon"] != 121.7443616667 {
		t.Fatalf("unexpected device_msg: %#v", got.DeviceMsg)
	}
}

func TestFilterH2905PayloadExtractsFieldsFromDeviceMsgObject(t *testing.T) {
	raw := []byte(`{"parsed":{"device_msg":{"gnss_rmc_lat":31.3487766667,"gnss_rmc_lon":121.7443616667},"device_time":"2026-01-16 06:58:32.000"}}`)

	filtered := filterH2905Payload(raw, []string{"gnss_rmc_lon"}, filterLogContext{
		DeviceName: "gnss",
		Topic:      "event_on_full_rmc",
		AppID:      "app_location",
	})

	var got h2905FilteredPayload
	if err := json.Unmarshal(filtered, &got); err != nil {
		t.Fatal(err)
	}
	if len(got.DeviceMsg) != 1 || got.DeviceMsg["gnss_rmc_lon"] != 121.7443616667 {
		t.Fatalf("unexpected device_msg: %#v", got.DeviceMsg)
	}
}

func TestFilterH2905PayloadFullMarkerExtractsAllDeviceMsgFields(t *testing.T) {
	raw := []byte(`{"parsed":{"device_msg":"{\"gnss_rmc_type\":\"$GPRMC\",\"gnss_rmc_lat\":31.3487766667,\"gnss_rmc_lon\":121.7443616667,\"gnss_rmc_sog\":0,\"gnss_rmc_cog\":317.4}","device_time":"2026-01-16 06:58:32.000"}}`)

	filtered := filterH2905Payload(raw, []string{"*"}, filterLogContext{
		DeviceName: "gnss",
		Topic:      "event_on_full_rmc",
		AppID:      "app_location",
	})

	var got h2905FilteredPayload
	if err := json.Unmarshal(filtered, &got); err != nil {
		t.Fatal(err)
	}
	if got.DeviceTime != "2026-01-16 06:58:32.000" {
		t.Fatalf("device_time = %q, want mapper time", got.DeviceTime)
	}
	if len(got.DeviceMsg) != 5 {
		t.Fatalf("device_msg = %#v, want all 5 fields", got.DeviceMsg)
	}
	if got.DeviceMsg["gnss_rmc_type"] != "$GPRMC" || got.DeviceMsg["gnss_rmc_cog"] != 317.4 {
		t.Fatalf("unexpected full device_msg: %#v", got.DeviceMsg)
	}
}

func TestFilterH2905PayloadSupportsGlobAndExclusion(t *testing.T) {
	raw := []byte(`{"parsed":{"device_msg":{"gnss_lat":1,"gnss_lon":2,"gnss_debug_raw":3,"gyro_heading":4},"device_time":"2026-01-16 06:58:32.000"}}`)
	filtered := filterH2905Payload(raw, []string{"gnss_*", "!gnss_debug_*"}, filterLogContext{
		DeviceName: "gnss", Topic: "event_on_full_rmc", AppID: "app_location",
	})
	var got h2905FilteredPayload
	if err := json.Unmarshal(filtered, &got); err != nil {
		t.Fatal(err)
	}
	if len(got.DeviceMsg) != 2 || got.DeviceMsg["gnss_lat"] != float64(1) || got.DeviceMsg["gnss_lon"] != float64(2) {
		t.Fatalf("unexpected glob result: %#v", got.DeviceMsg)
	}
}

func TestFilterH2905PayloadOnlyExclusionStartsFromAllFields(t *testing.T) {
	raw := []byte(`{"parsed":{"device_msg":{"keep":1,"debug_one":2},"device_time":"2026-01-16 06:58:32"}}`)
	filtered := filterH2905Payload(raw, []string{"!debug_*"}, filterLogContext{})
	var got h2905FilteredPayload
	if err := json.Unmarshal(filtered, &got); err != nil {
		t.Fatal(err)
	}
	if len(got.DeviceMsg) != 1 || got.DeviceMsg["keep"] != float64(1) {
		t.Fatalf("unexpected exclusion result: %#v", got.DeviceMsg)
	}
}

func TestFilterH2905PayloadInvalidDeviceMsgSendsEmptyObject(t *testing.T) {
	raw := []byte(`{"parsed":{"device_msg":"{\"gnss_rmc_lat\":31.3487766667","device_time":"2026-01-16 06:58:32.000"}}`)

	filtered := filterH2905Payload(raw, []string{"gnss_rmc_lat"}, filterLogContext{
		DeviceName: "gnss",
		Topic:      "event_on_full_rmc",
		AppID:      "app_location",
	})

	var got h2905FilteredPayload
	if err := json.Unmarshal(filtered, &got); err != nil {
		t.Fatal(err)
	}
	if len(got.DeviceMsg) != 0 {
		t.Fatalf("device_msg = %#v, want empty object", got.DeviceMsg)
	}
}

func TestFilterH2905PayloadEmptyFieldsDoesNotReturnRawPayload(t *testing.T) {
	raw := []byte(`{"parsed":{"device_msg":"{\"gnss_rmc_lat\":31.3487766667}","device_time":"2026-01-16 06:58:32.000"},"raw":"large payload"}`)

	filtered := filterH2905Payload(raw, nil, filterLogContext{
		DeviceName: "gnss",
		Topic:      "event_on_full_rmc",
		AppID:      "app_location",
	})

	var got h2905FilteredPayload
	if err := json.Unmarshal(filtered, &got); err != nil {
		t.Fatal(err)
	}
	if len(got.DeviceMsg) != 0 {
		t.Fatalf("device_msg = %#v, want empty object", got.DeviceMsg)
	}
	if string(filtered) == string(raw) {
		t.Fatalf("empty fields should not return raw mapper payload")
	}
}

func TestBuildPublicationsUsesExpectedTopics(t *testing.T) {
	raw := []byte(`{"parsed":{"device_msg":"{\"gnss_rmc_lat\":31.3487766667}","device_time":"2026-01-16 06:58:32.000"},"raw":"large payload"}`)
	publications := buildPublications("gnss", "event_on_full_rmc", raw, nil)
	if len(publications) != 1 {
		t.Fatalf("got %d publications, want 1", len(publications))
	}
	if publications[0].topic != "gnss/event_on_full_rmc/__raw__" {
		t.Fatalf("topic = %q, want legacy raw topic", publications[0].topic)
	}
	if string(publications[0].payload) != string(raw) {
		t.Fatalf("raw payload changed: %s", publications[0].payload)
	}
}

func TestBuildPublicationsReusesSameFields(t *testing.T) {
	raw := []byte(`{"parsed":{"device_msg":"{\"gnss_rmc_lat\":31.3487766667,\"gnss_rmc_lon\":121.7443616667,\"gnss_rmc_sog\":0}","device_time":"2026-01-16 06:58:32.000"}}`)
	consumers := []types.ConsumerSubscription{
		{AppID: "app1", DeviceFields: []string{"gnss_rmc_lat", "gnss_rmc_lon"}},
		{AppID: "app2", DeviceFields: []string{"gnss_rmc_lon", "gnss_rmc_lat"}},
		{AppID: "app3", DeviceFields: []string{"gnss_rmc_sog"}},
	}

	publications := buildPublications("gnss", "event_on_full_rmc", raw, consumers)
	if len(publications) != 4 {
		t.Fatalf("got %d messages, want 4 including raw", len(publications))
	}
	if publications[1].topic != "gnss/event_on_full_rmc/app1" || publications[2].topic != "gnss/event_on_full_rmc/app2" {
		t.Fatalf("unexpected topics: %#v", publications)
	}
	if string(publications[1].payload) != string(publications[2].payload) {
		t.Fatalf("same fields should reuse equivalent payloads: %s != %s", publications[1].payload, publications[2].payload)
	}

	var third h2905FilteredPayload
	if err := json.Unmarshal(publications[3].payload, &third); err != nil {
		t.Fatal(err)
	}
	if _, ok := third.DeviceMsg["gnss_rmc_sog"]; !ok || len(third.DeviceMsg) != 1 {
		t.Fatalf("unexpected third payload: %s", publications[3].payload)
	}
}

func TestBuildPublicationsSkipsRawSubscriptions(t *testing.T) {
	raw := []byte(`{"parsed":{"device_msg":{"keep":1},"device_time":"2026-01-16 06:58:32"}}`)
	consumers := []types.ConsumerSubscription{
		{AppID: "raw", DataMode: types.DataModeRaw},
		{AppID: "filtered", DataMode: types.DataModeFiltered, DeviceFields: []string{"*"}},
	}
	publications := buildPublications("device", "event_on_data", raw, consumers)
	if len(publications) != 2 || publications[1].topic != "device/event_on_data/filtered" {
		t.Fatalf("unexpected publications: %#v", publications)
	}
}

func TestBuildPublicationsAddsFilteredRawPayloadForCombinedMode(t *testing.T) {
	raw := []byte(`{"parsed":{"device_msg":{"gnss_lat":1,"gnss_debug_raw":2},"device_time":"2026-01-16 06:58:32.000"},"raw":"$GPGGA,raw"}`)
	publications := buildPublications("gnss", "event_on_full_rmc", raw, []types.ConsumerSubscription{{
		AppID: "app_location", DataMode: types.DataModeFilteredRaw,
		DeviceFields: []string{"gnss_*", "!gnss_debug_*"},
	}})
	if len(publications) != 2 {
		t.Fatalf("got %d publications, want raw and combined", len(publications))
	}
	var combined h2905FilteredRawPayload
	if err := json.Unmarshal(publications[1].payload, &combined); err != nil {
		t.Fatal(err)
	}
	if combined.DeviceMsg["gnss_lat"] != float64(1) || len(combined.DeviceMsg) != 1 {
		t.Fatalf("unexpected filtered message: %#v", combined.DeviceMsg)
	}
	if string(combined.DeviceRaw) != `"$GPGGA,raw"` {
		t.Fatalf("device_raw = %s, want mapper raw", combined.DeviceRaw)
	}
}

func TestPublisherWorkerSerializesConcurrentPublishers(t *testing.T) {
	sender := &fakePublisher{}
	worker := newPublisherWorkerForTest(ChannelStructured, OverflowBackpressure, sender, 1024)
	const jobs = 10000
	var wg sync.WaitGroup
	for i := 0; i < jobs; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if _, err := worker.publish(context.Background(), []publication{{topic: "device/topic/__raw__", payload: []byte("payload")}}); err != nil {
				t.Errorf("publish: %v", err)
			}
		}()
	}
	wg.Wait()
	sender.mu.Lock()
	defer sender.mu.Unlock()
	if len(sender.messages) != jobs {
		t.Fatalf("published %d messages, want %d", len(sender.messages), jobs)
	}
	if sender.maxActive != 1 {
		t.Fatalf("SendMessage concurrency = %d, want 1", sender.maxActive)
	}
}

func TestPublisherWorkerQueueRespectsContextCancellation(t *testing.T) {
	block := make(chan struct{})
	sender := &fakePublisher{block: block}
	worker := newPublisherWorkerForTest(ChannelStructured, OverflowBackpressure, sender, 1)
	firstDone := make(chan error, 1)
	go func() {
		_, err := worker.publish(context.Background(), []publication{{topic: "a", payload: []byte("a")}})
		firstDone <- err
	}()
	deadline := time.Now().Add(time.Second)
	for len(worker.jobs) != 0 && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}
	secondDone := make(chan error, 1)
	go func() {
		_, err := worker.publish(context.Background(), []publication{{topic: "b", payload: []byte("b")}})
		secondDone <- err
	}()
	for len(worker.jobs) != 1 && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}
	if len(worker.jobs) != 1 {
		t.Fatal("second job did not fill the publish queue")
	}

	deadlineContext, cancel := context.WithTimeout(context.Background(), 20*time.Millisecond)
	defer cancel()
	if _, err := worker.publish(deadlineContext, []publication{{topic: "c", payload: []byte("c")}}); err == nil {
		t.Fatal("publish succeeded while queue was blocked")
	}
	close(block)
	if err := <-firstDone; err != nil {
		t.Fatalf("first publish: %v", err)
	}
	if err := <-secondDone; err != nil {
		t.Fatalf("second publish: %v", err)
	}
}

func TestPublisherWorkerDropsNewestForStreamAndLidar(t *testing.T) {
	block := make(chan struct{})
	sender := &fakePublisher{block: block}
	worker := newPublisherWorkerForTest(ChannelStream, OverflowDropNewest, sender, 1)
	firstDone := make(chan error, 1)
	go func() {
		_, err := worker.publish(context.Background(), []publication{{topic: "stream/a", payload: []byte("a")}})
		firstDone <- err
	}()
	deadline := time.Now().Add(time.Second)
	for len(worker.jobs) != 0 && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}
	secondDone := make(chan error, 1)
	go func() {
		_, err := worker.publish(context.Background(), []publication{{topic: "stream/b", payload: []byte("b")}})
		secondDone <- err
	}()
	for len(worker.jobs) != 1 && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}
	outcome, err := worker.publish(context.Background(), []publication{{topic: "stream/c", payload: []byte("c")}})
	if err != nil || !outcome.Dropped || worker.dropped.Load() != 1 {
		t.Fatalf("drop outcome=%#v err=%v dropped=%d", outcome, err, worker.dropped.Load())
	}
	close(block)
	if err := <-firstDone; err != nil {
		t.Fatal(err)
	}
	if err := <-secondDone; err != nil {
		t.Fatal(err)
	}
}
