package handlers

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/fudan-se/kubeedge/datastub/datastub-server/config"
	"github.com/fudan-se/kubeedge/datastub/datastub-server/consumerconfig"
	reg "github.com/fudan-se/kubeedge/datastub/datastub-server/registry"
	"github.com/fudan-se/kubeedge/datastub/types"
	v1 "k8s.io/api/core/v1"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/client-go/kubernetes/fake"
)

func TestGetConsumerSubscriptionsByAppID(t *testing.T) {
	reg.ReplaceConsumerRegistryCache([]types.ConsumerSubscription{
		{AppID: "app_location", DeviceName: "gnss", DeviceTopic: "event_on_full_rmc", DeviceFields: []string{"gnss_rmc_lat", "gnss_rmc_lon"}},
		{AppID: "app_location", DeviceName: "gyro", DeviceTopic: "event_on_full_hdt", DeviceFields: []string{"gyro_hdt_heading"}},
		{AppID: "other_app", DeviceName: "gnss", DeviceTopic: "event_on_full_rmc", DeviceFields: []string{"gnss_rmc_sog"}},
	})
	t.Cleanup(func() { reg.ReplaceConsumerRegistryCache(nil) })

	req := httptest.NewRequest(http.MethodGet, "/get_consumer_subscriptions?app_id=app_location", nil)
	rec := httptest.NewRecorder()
	GetConsumersForTopic(rec, req)

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	bodyBytes := rec.Body.Bytes()
	var got []types.ConsumerSubscription
	if err := json.Unmarshal(bodyBytes, &got); err != nil {
		t.Fatal(err)
	}
	if len(got) != 2 {
		t.Fatalf("got %d subscriptions, want 2: %#v", len(got), got)
	}
	var raw []map[string]interface{}
	if err := json.Unmarshal(bodyBytes, &raw); err != nil {
		t.Fatal(err)
	}
	for _, item := range raw {
		for _, oldKey := range []string{"topic", "fields", "source", "updated_at", "last_registered_time"} {
			if _, ok := item[oldKey]; ok {
				t.Fatalf("response contains old key %s: %#v", oldKey, item)
			}
		}
		if _, ok := item["device_topic"]; !ok {
			t.Fatalf("response missing device_topic: %#v", item)
		}
		if _, ok := item["device_fields"]; !ok {
			t.Fatalf("response missing device_fields: %#v", item)
		}
	}
}

func newHandlerTestStore() *consumerconfig.Store {
	serverConfig := &config.DataStubServerConfig{
		Address: "0.0.0.0", Port: 7141, ProducerTTL: "5m",
		ConsumerConfigMapNamespace: "kubeedge",
		ConsumerConfigMapName:      "datastub-server-new",
		ConsumerConfigMapKey:       "config.yaml",
	}
	client := fake.NewSimpleClientset(&v1.ConfigMap{
		ObjectMeta: metav1.ObjectMeta{Name: "datastub-server-new", Namespace: "kubeedge", ResourceVersion: "7"},
		Data: map[string]string{"config.yaml": `address: 0.0.0.0
port: 7141
producer_ttl: 5m
consumer_defaults:
  version: 1
  subscriptions: []
`},
	})
	return consumerconfig.NewStoreForClients(client, serverConfig)
}

func TestConsumerConfigAndSubscriptionCreate(t *testing.T) {
	store := newHandlerTestStore()
	getRec := httptest.NewRecorder()
	GetConsumerConfig(getRec, httptest.NewRequest(http.MethodGet, "/consumer_config", nil), store)
	if getRec.Code != http.StatusOK {
		t.Fatalf("GET status=%d body=%s", getRec.Code, getRec.Body.String())
	}

	body := []byte(`{"app_id":"app_raw","device_name":"camera","device_topic":"event_on_frame","data_mode":"raw","config_updated_at":{"ignored":"even when not a time"}}`)
	createRec := httptest.NewRecorder()
	ManageConsumerSubscriptions(createRec, httptest.NewRequest(http.MethodPost, "/consumer_subscriptions", bytes.NewReader(body)), store)
	if createRec.Code != http.StatusCreated {
		t.Fatalf("POST status=%d body=%s", createRec.Code, createRec.Body.String())
	}
	var response consumerconfig.DefaultsResponse
	if err := json.Unmarshal(createRec.Body.Bytes(), &response); err != nil {
		t.Fatal(err)
	}
	if len(response.ConsumerDefaults.Subscriptions) != 1 {
		t.Fatalf("unexpected response: %#v", response)
	}
	sub := response.ConsumerDefaults.Subscriptions[0]
	if sub.ConfigUpdatedAt.String() == "2000-01-01 00:00:00" || sub.ConfigUpdatedAt.IsZero() {
		t.Fatalf("client-controlled config_updated_at was not replaced: %#v", sub)
	}
}

func TestReloadConsumerConfigDoesNotRequireAuthorization(t *testing.T) {
	store := newHandlerTestStore()
	rec := httptest.NewRecorder()
	ReloadConsumerConfig(rec, httptest.NewRequest(http.MethodPost, "/reload_consumer_config", nil), store)
	if rec.Code != http.StatusOK {
		t.Fatalf("reload status=%d body=%s", rec.Code, rec.Body.String())
	}
}

func TestGetConsumerSubscriptionsRejectsMixedQuery(t *testing.T) {
	req := httptest.NewRequest(http.MethodGet, "/get_consumer_subscriptions?app_id=app_location&device_name=gnss&device_topic=event_on_full_rmc", nil)
	rec := httptest.NewRecorder()
	GetConsumersForTopic(rec, req)

	if rec.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want 400", rec.Code)
	}
}

func TestGetConsumerSubscriptionsRejectsOldTopicQuery(t *testing.T) {
	req := httptest.NewRequest(http.MethodGet, "/get_consumer_subscriptions?device_name=gnss&topic=event_on_full_rmc", nil)
	rec := httptest.NewRecorder()
	GetConsumersForTopic(rec, req)

	if rec.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want 400", rec.Code)
	}
}
