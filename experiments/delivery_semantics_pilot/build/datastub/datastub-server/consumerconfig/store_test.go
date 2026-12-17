package consumerconfig

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/fudan-se/kubeedge/datastub/datastub-server/config"
	reg "github.com/fudan-se/kubeedge/datastub/datastub-server/registry"
	"github.com/fudan-se/kubeedge/datastub/types"
	v1 "k8s.io/api/core/v1"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/runtime"
	"k8s.io/client-go/kubernetes/fake"
	k8stesting "k8s.io/client-go/testing"
)

const testConfigYAML = `address: 0.0.0.0
port: 7141
producer_ttl: 5m
consumer_configmap_namespace: kubeedge
consumer_configmap_name: datastub-server-new
consumer_configmap_key: config.yaml
consumer_device_namespace: default
consumer_defaults:
  version: 1
  subscriptions:
  - app_id: app_location
    device_name: gnss
    device_topic: event_on_full_rmc
    device_fields:
    - gnss_rmc_lat
    - gnss_rmc_lon
    config_updated_at: "2026-06-18T00:00:00Z"
  - app_id: app_location
    device_name: gyro
    device_topic: event_on_full_hdt
    device_fields:
    - gyro_hdt_heading
    - gyro_hdt_true_north
    config_updated_at: "2026-06-18T00:00:00Z"
`

func newTestStore(t *testing.T) *Store {
	t.Helper()
	serverConfig := &config.DataStubServerConfig{
		Address:                    "0.0.0.0",
		Port:                       7141,
		ProducerTTL:                "5m",
		ConsumerConfigMapNamespace: "kubeedge",
		ConsumerConfigMapName:      "datastub-server-new",
		ConsumerConfigMapKey:       "config.yaml",
		ConsumerDeviceNamespace:    "default",
	}
	if err := serverConfig.Validate(); err != nil {
		t.Fatal(err)
	}
	coreClient := fake.NewSimpleClientset(&v1.ConfigMap{
		ObjectMeta: metav1.ObjectMeta{
			Name:            "datastub-server-new",
			Namespace:       "kubeedge",
			ResourceVersion: "123",
		},
		Data: map[string]string{"config.yaml": testConfigYAML},
	})
	return NewStoreForClients(coreClient, serverConfig)
}

func resetCache() {
	reg.ReplaceConsumerRegistryCache(nil)
}

func TestReloadLoadsConfigMapIntoConsumerRegistryCache(t *testing.T) {
	store := newTestStore(t)
	t.Cleanup(resetCache)

	resp, err := store.Reload(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if resp.ResourceVersion != "123" {
		t.Fatalf("resourceVersion = %q, want 123", resp.ResourceVersion)
	}
	got := reg.GetConsumers("gnss", "event_on_full_rmc")
	if len(got) != 1 {
		t.Fatalf("got %d subscriptions, want 1", len(got))
	}
	if got[0].AppID != "app_location" || got[0].DeviceFields[0] != "gnss_rmc_lat" || got[0].DeviceFields[1] != "gnss_rmc_lon" {
		t.Fatalf("unexpected subscription: %#v", got[0])
	}
	if got[0].ConfigUpdatedAt.IsZero() {
		t.Fatalf("config_updated_at was not loaded: %#v", got[0])
	}
}

func TestReloadSupportsAppIDLookup(t *testing.T) {
	store := newTestStore(t)
	t.Cleanup(resetCache)

	if _, err := store.Reload(context.Background()); err != nil {
		t.Fatal(err)
	}
	got := reg.GetConsumersByAppID("app_location")
	if len(got) != 2 {
		t.Fatalf("got %d subscriptions, want 2: %#v", len(got), got)
	}
}

func TestValidateSubscriptionRequiresConfigFields(t *testing.T) {
	store := newTestStore(t)

	err := store.ValidateSubscription(context.Background(), types.ConsumerSubscription{
		AppID:       "app_location",
		DeviceName:  "gnss",
		DeviceTopic: "event_on_full_rmc",
	})
	httpErr, ok := err.(*HTTPError)
	if !ok || httpErr.StatusCode != http.StatusBadRequest {
		t.Fatalf("err = %v, want HTTP 400", err)
	}
}

func TestValidateSubscriptionAllowsFullDeviceFieldsMarker(t *testing.T) {
	store := newTestStore(t)

	err := store.ValidateSubscription(context.Background(), types.ConsumerSubscription{
		AppID:        "app_location",
		DeviceName:   "gnss",
		DeviceTopic:  "event_on_full_rmc",
		DeviceFields: []string{"*"},
	})
	if err != nil {
		t.Fatalf("ValidateSubscription returned error for full marker: %v", err)
	}
}

func TestValidateSubscriptionAllowsFullMarkerWithExclusion(t *testing.T) {
	store := newTestStore(t)

	err := store.ValidateSubscription(context.Background(), types.ConsumerSubscription{
		AppID:        "app_location",
		DeviceName:   "gnss",
		DeviceTopic:  "event_on_full_rmc",
		DeviceFields: []string{"*", "!gnss_debug_*"},
	})
	if err != nil {
		t.Fatalf("ValidateSubscription returned error: %v", err)
	}
}

func TestValidateSubscriptionRawModeRejectsFields(t *testing.T) {
	store := newTestStore(t)
	err := store.ValidateSubscription(context.Background(), types.ConsumerSubscription{
		AppID: "app", DeviceName: "device", DeviceTopic: "topic",
		DataMode: types.DataModeRaw, DeviceFields: []string{"*"},
	})
	if httpErr, ok := err.(*HTTPError); !ok || httpErr.StatusCode != http.StatusBadRequest {
		t.Fatalf("err = %v, want HTTP 400", err)
	}
}

func TestValidateSubscriptionAllowsFilteredRawWithFields(t *testing.T) {
	store := newTestStore(t)
	err := store.ValidateSubscription(context.Background(), types.ConsumerSubscription{
		AppID: "app", DeviceName: "gnss", DeviceTopic: "event_on_full_rmc",
		DataMode: types.DataModeFilteredRaw, DeviceFields: []string{"gnss_*", "!gnss_debug_*"},
	})
	if err != nil {
		t.Fatalf("ValidateSubscription returned error: %v", err)
	}
}

func TestValidateSubscriptionRejectsInvalidGlob(t *testing.T) {
	store := newTestStore(t)
	err := store.ValidateSubscription(context.Background(), types.ConsumerSubscription{
		AppID: "app", DeviceName: "device", DeviceTopic: "topic", DeviceFields: []string{"bad["},
	})
	if httpErr, ok := err.(*HTTPError); !ok || httpErr.StatusCode != http.StatusBadRequest {
		t.Fatalf("err = %v, want HTTP 400", err)
	}
}

func TestCreateUpdateDeletePersistsConfigAndRefreshesCache(t *testing.T) {
	store := newTestStore(t)
	t.Cleanup(resetCache)
	fixed := time.Date(2026, 6, 18, 0, 0, 0, 0, time.UTC)
	store.now = func() time.Time { return fixed }

	created, err := store.Create(context.Background(), types.ConsumerSubscription{
		AppID: "raw_app", DeviceName: "camera", DeviceTopic: "event_on_frame",
		DataMode:        types.DataModeRaw,
		ConfigUpdatedAt: types.NewAPITime(fixed.Add(-time.Hour)),
	})
	if err != nil {
		t.Fatal(err)
	}
	if created.ConsumerDefaults.Version != 2 {
		t.Fatalf("version = %d, want 2", created.ConsumerDefaults.Version)
	}
	rawSubs := reg.GetConsumersByAppID("raw_app")
	if len(rawSubs) != 1 || rawSubs[0].ConfigUpdatedAt.String() != "2026-06-18 00:00:00.000" {
		t.Fatalf("unexpected cached subscription: %#v", rawSubs)
	}

	key := SubscriptionKey{AppID: "raw_app", DeviceName: "camera", DeviceTopic: "event_on_frame"}
	updated, err := store.Update(context.Background(), key, types.ConsumerSubscription{
		AppID: "raw_app", DeviceName: "camera_v2", DeviceTopic: "event_on_frame",
		DeviceFields: []string{"camera_*", "!camera_debug_*"},
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(updated.ConsumerDefaults.Subscriptions) != 3 {
		t.Fatalf("got %d subscriptions", len(updated.ConsumerDefaults.Subscriptions))
	}

	newKey := SubscriptionKey{AppID: "raw_app", DeviceName: "camera_v2", DeviceTopic: "event_on_frame"}
	deleted, err := store.Delete(context.Background(), newKey)
	if err != nil {
		t.Fatal(err)
	}
	if len(deleted.ConsumerDefaults.Subscriptions) != 2 || len(reg.GetConsumersByAppID("raw_app")) != 0 {
		t.Fatalf("delete did not update config and cache: %#v", deleted)
	}

	cm, err := store.getConfigMap(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(cm.Data["config.yaml"], "version: 2") {
		t.Fatalf("persisted config was not upgraded: %s", cm.Data["config.yaml"])
	}
}

func TestCreateRejectsDuplicateAndDeleteRejectsMissing(t *testing.T) {
	store := newTestStore(t)
	duplicate := types.ConsumerSubscription{
		AppID: "app_location", DeviceName: "gnss", DeviceTopic: "event_on_full_rmc", DeviceFields: []string{"*"},
	}
	if _, err := store.Create(context.Background(), duplicate); err == nil {
		t.Fatal("duplicate create returned nil error")
	} else if httpErr, ok := err.(*HTTPError); !ok || httpErr.StatusCode != http.StatusConflict {
		t.Fatalf("duplicate error = %v, want 409", err)
	}
	if _, err := store.Delete(context.Background(), SubscriptionKey{AppID: "missing", DeviceName: "d", DeviceTopic: "t"}); err == nil {
		t.Fatal("missing delete returned nil error")
	} else if httpErr, ok := err.(*HTTPError); !ok || httpErr.StatusCode != http.StatusNotFound {
		t.Fatalf("delete error = %v, want 404", err)
	}
}

func TestCreatePersistenceFailureLeavesCacheUnchanged(t *testing.T) {
	store := newTestStore(t)
	t.Cleanup(resetCache)
	if _, err := store.Reload(context.Background()); err != nil {
		t.Fatal(err)
	}
	store.coreClient.(*fake.Clientset).PrependReactor("update", "configmaps", func(k8stesting.Action) (bool, runtime.Object, error) {
		return true, nil, errors.New("write failed")
	})
	_, err := store.Create(context.Background(), types.ConsumerSubscription{
		AppID: "new_app", DeviceName: "d", DeviceTopic: "t", DeviceFields: []string{"*"},
	})
	if err == nil {
		t.Fatal("create returned nil error")
	}
	if got := reg.GetConsumersByAppID("new_app"); len(got) != 0 {
		t.Fatalf("cache changed after failed persistence: %#v", got)
	}
}

func TestLoadInitialDefaultsUsesConfigMapWhenLocalDefaultsEmpty(t *testing.T) {
	store := newTestStore(t)
	t.Cleanup(resetCache)

	if err := store.LoadInitialDefaults(context.Background()); err != nil {
		t.Fatal(err)
	}
	got := reg.GetConsumersByAppID("app_location")
	if len(got) != 2 {
		t.Fatalf("got %d subscriptions, want 2", len(got))
	}
}
