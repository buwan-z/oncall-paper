package handlers

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/fudan-se/kubeedge/datastub/datastub-server/config"
	reg "github.com/fudan-se/kubeedge/datastub/datastub-server/registry"
	"github.com/fudan-se/kubeedge/datastub/types"
)

func testServerConfig() *config.DataStubServerConfig {
	return &config.DataStubServerConfig{
		Address:     "0.0.0.0",
		Port:        7141,
		ProducerTTL: "5m",
	}
}

func resetProducerRegistry() {
	reg.RegistryMutex.Lock()
	defer reg.RegistryMutex.Unlock()
	reg.ProducerRegistry = make(map[string][]types.ProducerInfo)
}

func TestRegisterAndGetProducerAddressUsesDeviceFieldNames(t *testing.T) {
	resetProducerRegistry()
	t.Cleanup(resetProducerRegistry)

	body := []byte(`{"device_name":"gnss","device_topic":"event_on_full_rmc","device_address":"tcp://10.192.48.41:41668"}`)
	req := httptest.NewRequest(http.MethodPost, "/register_producer_address", bytes.NewReader(body))
	rec := httptest.NewRecorder()
	RegisterProducer(rec, req, testServerConfig())
	if rec.Code != http.StatusOK {
		t.Fatalf("register status = %d, want 200: %s", rec.Code, rec.Body.String())
	}

	req = httptest.NewRequest(http.MethodGet, "/get_producer_address?device_name=gnss&device_topic=event_on_full_rmc", nil)
	rec = httptest.NewRecorder()
	GetProducerForTopic(rec, req, testServerConfig())
	if rec.Code != http.StatusOK {
		t.Fatalf("get status = %d, want 200: %s", rec.Code, rec.Body.String())
	}

	var raw map[string]interface{}
	if err := json.Unmarshal(rec.Body.Bytes(), &raw); err != nil {
		t.Fatal(err)
	}
	if raw["device_topic"] != "event_on_full_rmc" || raw["device_address"] != "tcp://10.192.48.41:41668" {
		t.Fatalf("unexpected producer response: %#v", raw)
	}
	for _, oldKey := range []string{"topic", "address"} {
		if _, ok := raw[oldKey]; ok {
			t.Fatalf("response contains old key %s: %#v", oldKey, raw)
		}
	}
}

func TestRegisterProducerAddressRejectsOldFieldNames(t *testing.T) {
	resetProducerRegistry()
	t.Cleanup(resetProducerRegistry)

	body := []byte(`{"device_name":"gnss","topic":"event_on_full_rmc","address":"tcp://10.192.48.41:41668"}`)
	req := httptest.NewRequest(http.MethodPost, "/register_producer_address", bytes.NewReader(body))
	rec := httptest.NewRecorder()
	RegisterProducer(rec, req, testServerConfig())
	if rec.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want 400", rec.Code)
	}
}

func TestRegisterProducerAllowsSharedNodeAddressAcrossTopics(t *testing.T) {
	resetProducerRegistry()
	t.Cleanup(resetProducerRegistry)

	for _, body := range [][]byte{
		[]byte(`{"device_name":"gnss","device_topic":"event_on_full_rmc","device_address":"tcp://10.192.48.41:20000"}`),
		[]byte(`{"device_name":"gyro","device_topic":"event_on_full_hdt","device_address":"tcp://10.192.48.41:20000"}`),
	} {
		req := httptest.NewRequest(http.MethodPost, "/register_producer_address", bytes.NewReader(body))
		rec := httptest.NewRecorder()
		RegisterProducer(rec, req, testServerConfig())
		if rec.Code != http.StatusOK {
			t.Fatalf("register status = %d, want 200: %s", rec.Code, rec.Body.String())
		}
	}

	for _, query := range []string{
		"device_name=gnss&device_topic=event_on_full_rmc",
		"device_name=gyro&device_topic=event_on_full_hdt",
	} {
		req := httptest.NewRequest(http.MethodGet, "/get_producer_address?"+query, nil)
		rec := httptest.NewRecorder()
		GetProducerForTopic(rec, req, testServerConfig())
		if rec.Code != http.StatusOK {
			t.Fatalf("get %q status = %d, want 200: %s", query, rec.Code, rec.Body.String())
		}
		var producer types.ProducerInfo
		if err := json.Unmarshal(rec.Body.Bytes(), &producer); err != nil {
			t.Fatal(err)
		}
		if producer.DeviceAddress != "tcp://10.192.48.41:20000" {
			t.Fatalf("address = %q, want shared node address", producer.DeviceAddress)
		}
	}
}

func TestRegisterProducerUpdatesAddressForSameDeviceAndTopic(t *testing.T) {
	resetProducerRegistry()
	t.Cleanup(resetProducerRegistry)
	for _, address := range []string{"tcp://10.192.48.41:20000", "tcp://10.192.48.41:20001"} {
		body := []byte(`{"device_name":"gnss","device_topic":"event_on_full_rmc","device_address":"` + address + `"}`)
		req := httptest.NewRequest(http.MethodPost, "/register_producer_address", bytes.NewReader(body))
		rec := httptest.NewRecorder()
		RegisterProducer(rec, req, testServerConfig())
		if rec.Code != http.StatusOK {
			t.Fatalf("register status = %d, want 200: %s", rec.Code, rec.Body.String())
		}
	}

	req := httptest.NewRequest(http.MethodGet, "/get_producer_address?device_name=gnss&device_topic=event_on_full_rmc", nil)
	rec := httptest.NewRecorder()
	GetProducerForTopic(rec, req, testServerConfig())
	var producer types.ProducerInfo
	if err := json.Unmarshal(rec.Body.Bytes(), &producer); err != nil {
		t.Fatal(err)
	}
	if producer.DeviceAddress != "tcp://10.192.48.41:20001" {
		t.Fatalf("address = %q, want latest address", producer.DeviceAddress)
	}
}

func TestGetProducerAddressRejectsOldTopicQuery(t *testing.T) {
	req := httptest.NewRequest(http.MethodGet, "/get_producer_address?device_name=gnss&topic=event_on_full_rmc", nil)
	rec := httptest.NewRecorder()
	GetProducerForTopic(rec, req, testServerConfig())
	if rec.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want 400", rec.Code)
	}
}
