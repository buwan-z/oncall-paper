package registry

import (
	"testing"

	"github.com/fudan-se/kubeedge/datastub/types"
)

func TestConsumerRegistryCacheStoresEffectiveConfig(t *testing.T) {
	ReplaceConsumerRegistryCache([]types.ConsumerSubscription{
		{
			AppID:        "app_location",
			DeviceName:   "gnss",
			DeviceTopic:  "event_on_full_rmc",
			DeviceFields: []string{"gnss_rmc_lat", "gnss_rmc_lon"},
		},
	})
	t.Cleanup(func() {
		ReplaceConsumerRegistryCache(nil)
	})

	got := GetConsumers("gnss", "event_on_full_rmc")
	if len(got) != 1 {
		t.Fatalf("got %d subscriptions, want 1: %#v", len(got), got)
	}
	if len(got[0].DeviceFields) != 2 || got[0].DeviceFields[0] != "gnss_rmc_lat" || got[0].DeviceFields[1] != "gnss_rmc_lon" {
		t.Fatalf("device_fields = %#v, want [gnss_rmc_lat gnss_rmc_lon]", got[0].DeviceFields)
	}
	byApp := GetConsumersByAppID("app_location")
	if len(byApp) != 1 {
		t.Fatalf("GetConsumersByAppID got %d subscriptions, want 1", len(byApp))
	}
}
