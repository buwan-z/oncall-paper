package main

import (
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"

	"github.com/fudan-se/kubeedge/datastub/types"
	"github.com/gorilla/websocket"
)

func withSubscriptionServer(t *testing.T, subs []types.ConsumerSubscription) func() {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/get_consumer_subscriptions" {
			http.NotFound(w, r)
			return
		}
		if r.URL.Query().Get("app_id") == "" {
			http.Error(w, "app_id is required", http.StatusBadRequest)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(subs)
	}))
	oldURL := config.CloudRegistryURL
	config.CloudRegistryURL = server.URL
	return func() {
		config.CloudRegistryURL = oldURL
		server.Close()
	}
}

func TestParseSubscribeTargetsLoadsAppDefaults(t *testing.T) {
	cleanup := withSubscriptionServer(t, []types.ConsumerSubscription{
		{AppID: "app_location", DeviceName: "gnss", DeviceTopic: "event_on_full_rmc", DeviceFields: []string{"gnss_rmc_lat", "gnss_rmc_lon"}},
		{AppID: "app_location", DeviceName: "gyro", DeviceTopic: "event_on_full_hdt", DataMode: types.DataModeRaw},
	})
	defer cleanup()

	query := url.Values{"app_id": []string{"app_location"}}
	targets, err := parseSubscribeTargets("app_location", &query)
	if err != nil {
		t.Fatal(err)
	}
	if len(targets) != 2 {
		t.Fatalf("got %d targets, want 2", len(targets))
	}
	if targets[0].DeviceName != "gnss" || targets[0].Topic != "event_on_full_rmc" {
		t.Fatalf("unexpected first target: %#v", targets[0])
	}
	if targets[0].DataMode != types.DataModeFiltered || targets[1].DataMode != types.DataModeRaw {
		t.Fatalf("unexpected target modes: %#v", targets)
	}
}

func TestParseSubscribeTargetsRequiresAppID(t *testing.T) {
	query := url.Values{}

	_, err := parseSubscribeTargets("", &query)
	if err == nil || !strings.Contains(err.Error(), "app_id is required") {
		t.Fatalf("err = %v, want app_id required", err)
	}
}

func TestParseSubscribeTargetsRejectsOldParameters(t *testing.T) {
	for _, key := range []string{"subscriptions", "device_name", "device_topic", "topic", "fields"} {
		query := url.Values{"app_id": []string{"app_location"}, key: []string{"legacy"}}
		_, err := parseSubscribeTargets("app_location", &query)
		if err == nil || !strings.Contains(err.Error(), "only supports app_id") {
			t.Fatalf("key %s err = %v, want v1.4 app_id-only error", key, err)
		}
	}
}

func TestParseSubscribeTargetsMissingCacheReturnsError(t *testing.T) {
	cleanup := withSubscriptionServer(t, nil)
	defer cleanup()

	query := url.Values{"app_id": []string{"missing_app"}}
	_, err := parseSubscribeTargets("missing_app", &query)
	if err == nil || !strings.Contains(err.Error(), "no cached subscriptions") {
		t.Fatalf("err = %v, want no cached subscriptions", err)
	}
}

func TestSubscribeWithoutAppIDOrLegacyParamsReturnsError(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(handleSubscribeRequest))
	defer server.Close()

	wsURL := "ws" + strings.TrimPrefix(server.URL, "http") + "/subscribe"
	conn, _, err := websocket.DefaultDialer.Dial(wsURL, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()

	var msg ErrorMsg
	if err := conn.ReadJSON(&msg); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(msg.Error, "app_id is required") {
		t.Fatalf("unexpected message: %#v", msg)
	}
}

func TestParseLegacySubscribeTargetSupportsOldURLParams(t *testing.T) {
	query := url.Values{
		"device_name": []string{"gnss"},
		"topic":       []string{"event_on_full_rmc"},
	}
	target, err := parseLegacySubscribeTarget(&query)
	if err != nil {
		t.Fatal(err)
	}
	if target.DeviceName != "gnss" || target.Topic != "event_on_full_rmc" {
		t.Fatalf("unexpected target: %#v", target)
	}
}

func TestParseLegacySubscribeTargetRejectsMixedParams(t *testing.T) {
	query := url.Values{
		"device_name": []string{"gnss"},
		"topic":       []string{"event_on_full_rmc"},
		"app_id":      []string{"app_location"},
	}
	_, err := parseLegacySubscribeTarget(&query)
	if err == nil || !strings.Contains(err.Error(), "legacy subscribe only supports device_name and topic") {
		t.Fatalf("err = %v, want mixed param rejection", err)
	}
}

func TestNewLegacyMessageUsesOldShapeAndRawData(t *testing.T) {
	payload := []byte(`{"raw":"large payload","parsed":{"device_msg":"{\"gnss_rmc_lat\":31.3487766667}","device_time":"2026-01-16 06:58:32.000"}}`)

	msg, err := newLegacyMessage(SubscribeTarget{DeviceName: "gnss", Topic: "event_on_full_rmc"}, payload)
	if err != nil {
		t.Fatal(err)
	}
	encoded, err := json.Marshal(msg)
	if err != nil {
		t.Fatal(err)
	}
	var raw map[string]interface{}
	if err := json.Unmarshal(encoded, &raw); err != nil {
		t.Fatal(err)
	}
	if raw["type"] != float64(DefaultDeviceType) || raw["topic"] != "event_on_full_rmc" || raw["device_name"] != "gnss" {
		t.Fatalf("unexpected legacy top-level shape: %s", encoded)
	}
	data, ok := raw["data"].(map[string]interface{})
	if !ok {
		t.Fatalf("data type = %T, want object: %s", raw["data"], encoded)
	}
	if _, ok := data["parsed"]; !ok {
		t.Fatalf("legacy data missing parsed: %s", encoded)
	}
	if _, ok := data["raw"]; !ok {
		t.Fatalf("legacy data missing raw: %s", encoded)
	}
	encodedText := string(encoded)
	parsedIndex := strings.Index(encodedText, `"parsed"`)
	rawIndex := strings.Index(encodedText, `"raw"`)
	if parsedIndex < 0 || rawIndex < 0 || parsedIndex > rawIndex {
		t.Fatalf("legacy data order should be parsed then raw, got: %s", encoded)
	}
}

func TestSnapshotAggregatorCoalescesUpdatesAndUsesV14Shape(t *testing.T) {
	targets := []SubscribeTarget{
		{DeviceName: "gnss", Topic: "event_on_full_rmc"},
		{DeviceName: "gyro", Topic: "event_on_full_hdt"},
	}
	writes := make(chan SnapshotMsg, 2)
	done := make(chan struct{})
	aggregator := NewSnapshotAggregator("app_location", targets, 20*time.Millisecond, done, func(msg SnapshotMsg) error {
		writes <- msg
		return nil
	})
	go aggregator.Run()
	defer close(done)

	firstTime := time.Date(2026, 1, 16, 6, 58, 32, 0, time.UTC)
	secondTime := time.Date(2026, 1, 16, 6, 58, 33, 0, time.UTC)
	aggregator.UpdateData(targets[0], map[string]interface{}{"gnss_rmc_lat": 1.0}, &firstTime)
	aggregator.UpdateData(targets[1], map[string]interface{}{"gnss_rmc_lon": 2.0}, &secondTime)

	select {
	case msg := <-writes:
		encoded, _ := json.Marshal(msg)
		var raw map[string]interface{}
		if err := json.Unmarshal(encoded, &raw); err != nil {
			t.Fatal(err)
		}
		for _, oldKey := range []string{"type", "mode", "updated_by"} {
			if _, ok := raw[oldKey]; ok {
				t.Fatalf("snapshot contains old top-level key %s: %s", oldKey, encoded)
			}
		}
		if msg.AppID != "app_location" || len(msg.Data) != 2 {
			t.Fatalf("unexpected snapshot: %#v", msg)
		}
		for _, item := range msg.Data {
			if item.DeviceType != DefaultDeviceType {
				t.Fatalf("device_type = %d, want %d", item.DeviceType, DefaultDeviceType)
			}
			if msg.Data[0].DeviceTime == nil || msg.Data[0].DeviceTime.String() != "2026-01-16 06:58:32.000" {
				t.Fatalf("unexpected formatted device_time: %#v", msg.Data[0].DeviceTime)
			}
			if item.DeviceStatus != SnapshotStatusOK {
				t.Fatalf("device_status = %s, want ok: %#v", item.DeviceStatus, item)
			}
			if strings.Contains(item.DeviceTopic, "/") {
				t.Fatalf("device_topic should be business topic, got %q", item.DeviceTopic)
			}
			itemRaw, _ := json.Marshal(item)
			var itemMap map[string]interface{}
			_ = json.Unmarshal(itemRaw, &itemMap)
			for _, oldKey := range []string{"topic", "status", "message", "data", "updated_at"} {
				if _, ok := itemMap[oldKey]; ok {
					t.Fatalf("snapshot item contains old key %s: %s", oldKey, itemRaw)
				}
			}
		}
		select {
		case extra := <-writes:
			encoded, _ := json.Marshal(extra)
			t.Fatalf("got extra snapshot inside coalesce window: %s", encoded)
		default:
		}
	case <-time.After(time.Second):
		t.Fatal("timed out waiting for snapshot")
	}
}

func TestSnapshotAggregatorSupportsMixedFilteredAndRawItems(t *testing.T) {
	targets := []SubscribeTarget{
		{DeviceName: "gnss", Topic: "event_on_rmc", DataMode: types.DataModeFiltered},
		{DeviceName: "camera", Topic: "event_on_frame", DataMode: types.DataModeRaw},
	}
	writes := make(chan SnapshotMsg, 1)
	done := make(chan struct{})
	aggregator := NewSnapshotAggregator("app", targets, time.Millisecond, done, func(msg SnapshotMsg) error {
		writes <- msg
		return nil
	})
	go aggregator.Run()
	defer close(done)
	now := time.Date(2026, 6, 18, 0, 0, 0, 0, time.UTC)
	aggregator.UpdateData(targets[0], map[string]interface{}{"lat": 1}, &now)
	aggregator.UpdateData(targets[1], json.RawMessage(`{"frame":"raw"}`), &now)

	select {
	case msg := <-writes:
		encoded, err := json.Marshal(msg)
		if err != nil {
			t.Fatal(err)
		}
		var raw map[string]interface{}
		if err := json.Unmarshal(encoded, &raw); err != nil {
			t.Fatal(err)
		}
		items := raw["data"].([]interface{})
		filtered := items[0].(map[string]interface{})
		rawItem := items[1].(map[string]interface{})
		if filtered["data_mode"] != types.DataModeFiltered || filtered["device_msg"] == nil {
			t.Fatalf("unexpected filtered item: %#v", filtered)
		}
		if _, exists := filtered["device_raw"]; exists {
			t.Fatalf("filtered item contains device_raw: %#v", filtered)
		}
		if rawItem["data_mode"] != types.DataModeRaw || rawItem["device_raw"] == nil {
			t.Fatalf("unexpected raw item: %#v", rawItem)
		}
		if _, exists := rawItem["device_msg"]; exists {
			t.Fatalf("raw item contains device_msg: %#v", rawItem)
		}
	case <-time.After(time.Second):
		t.Fatal("timed out waiting for snapshot")
	}
}

func TestDecodeProducerFilteredPayloadUsesMapperDeviceTime(t *testing.T) {
	raw := []byte(`{"device_msg":{"gnss_rmc_lat":31.3487766667,"gnss_rmc_lon":121.7443616667},"device_time":"2026-01-16 06:58:32.000"}`)
	deviceMsg, deviceTime, err := decodeProducerFilteredPayload(raw, SubscribeTarget{DeviceName: "gnss", Topic: "event_on_full_rmc"})
	if err != nil {
		t.Fatal(err)
	}
	msg, ok := deviceMsg.(map[string]interface{})
	if !ok {
		t.Fatalf("device_msg type = %T, want map", deviceMsg)
	}
	if msg["gnss_rmc_lat"] != 31.3487766667 {
		t.Fatalf("unexpected device_msg: %#v", msg)
	}
	if deviceTime == nil {
		t.Fatal("device_time is nil")
	}
	if got := deviceTime.Format("2006-01-02 15:04:05.000"); got != "2026-01-16 06:58:32.000" {
		t.Fatalf("device_time = %s, want mapper time", got)
	}
}

func TestDecodeProducerFilteredPayloadFallsBackWhenDeviceTimeInvalid(t *testing.T) {
	raw := []byte(`{"device_msg":{},"device_time":"not-a-time"}`)
	before := time.Now().UTC().Add(-time.Second)
	_, deviceTime, err := decodeProducerFilteredPayload(raw, SubscribeTarget{DeviceName: "gnss", Topic: "event_on_full_rmc"})
	after := time.Now().UTC().Add(time.Second)
	if err != nil {
		t.Fatal(err)
	}
	if deviceTime == nil {
		t.Fatal("device_time is nil")
	}
	if deviceTime.Before(before) || deviceTime.After(after) {
		t.Fatalf("fallback device_time = %s, want receive time between %s and %s", deviceTime, before, after)
	}
}

func TestDecodeProducerRawPayloadReturnsMapperRootRaw(t *testing.T) {
	payload := []byte(`{"parsed":{"device_time":"2026-06-18T08:00:00+08:00"},"raw":{"sample":1}}`)
	data, deviceTime, err := decodeProducerRawPayload(payload, SubscribeTarget{DeviceName: "d", Topic: "t", DataMode: types.DataModeRaw})
	if err != nil {
		t.Fatal(err)
	}
	got, ok := data.(json.RawMessage)
	if !ok {
		t.Fatalf("raw payload type = %T, want json.RawMessage", data)
	}
	if string(got) != `{"sample":1}` {
		t.Fatalf("device_raw = %s, want mapper root raw", got)
	}
	if deviceTime == nil || !deviceTime.Equal(time.Date(2026, 6, 18, 0, 0, 0, 0, time.UTC)) {
		t.Fatalf("unexpected raw device time: %v", deviceTime)
	}
}

func TestDecodeProducerRawPayloadRejectsInvalidJSON(t *testing.T) {
	if _, _, err := decodeProducerRawPayload([]byte(`not-json`), SubscribeTarget{}); err == nil {
		t.Fatal("invalid raw JSON returned nil error")
	}
}

func TestDecodeProducerFilteredRawPayloadKeepsBothValues(t *testing.T) {
	payload := []byte(`{"device_msg":{"gnss_lat":31.3},"device_raw":"$GPGGA,raw","device_time":"2026-01-16 06:58:32.000"}`)
	data, deviceTime, err := decodeProducerFilteredRawPayload(payload, SubscribeTarget{DeviceName: "gnss", Topic: "event_on_full_rmc", DataMode: types.DataModeFilteredRaw})
	if err != nil {
		t.Fatal(err)
	}
	combined, ok := data.(filteredRawSnapshotData)
	if !ok {
		t.Fatalf("combined data type = %T", data)
	}
	if combined.deviceMsg.(map[string]interface{})["gnss_lat"] != 31.3 || string(combined.deviceRaw) != `"$GPGGA,raw"` {
		t.Fatalf("unexpected combined data: %#v, %s", combined.deviceMsg, combined.deviceRaw)
	}
	if deviceTime == nil || deviceTime.Format("2006-01-02 15:04:05.000") != "2026-01-16 06:58:32.000" {
		t.Fatalf("unexpected device time: %v", deviceTime)
	}
}

func TestSnapshotAggregatorOutputsFilteredRawShape(t *testing.T) {
	target := SubscribeTarget{DeviceName: "gnss", Topic: "event_on_full_rmc", DataMode: types.DataModeFilteredRaw}
	writes := make(chan SnapshotMsg, 1)
	done := make(chan struct{})
	aggregator := NewSnapshotAggregator("app_location", []SubscribeTarget{target}, time.Millisecond, done, func(msg SnapshotMsg) error {
		writes <- msg
		return nil
	})
	go aggregator.Run()
	defer close(done)
	now := time.Date(2026, 1, 16, 6, 58, 32, 0, time.UTC)
	aggregator.UpdateData(target, filteredRawSnapshotData{deviceMsg: map[string]interface{}{"gnss_lat": 1}, deviceRaw: json.RawMessage(`"$GPGGA,raw"`)}, &now)
	select {
	case msg := <-writes:
		encoded, err := json.Marshal(msg.Data[0])
		if err != nil {
			t.Fatal(err)
		}
		var item map[string]interface{}
		if err := json.Unmarshal(encoded, &item); err != nil {
			t.Fatal(err)
		}
		if item["data_mode"] != types.DataModeFilteredRaw || item["device_msg"] == nil || item["device_raw"] != "$GPGGA,raw" {
			t.Fatalf("unexpected filtered+raw item: %#v", item)
		}
	case <-time.After(time.Second):
		t.Fatal("timed out waiting for filtered+raw snapshot")
	}
}

func TestUpdateErrorLeavesDeviceTimeNil(t *testing.T) {
	target := SubscribeTarget{DeviceName: "gnss", Topic: "event_on_full_rmc"}
	writes := make(chan SnapshotMsg, 1)
	done := make(chan struct{})
	aggregator := NewSnapshotAggregator("app_location", []SubscribeTarget{target}, time.Millisecond, done, func(msg SnapshotMsg) error {
		writes <- msg
		return nil
	})
	go aggregator.Run()
	defer close(done)

	aggregator.UpdateError(target, errors.New("boom"))

	select {
	case msg := <-writes:
		if len(msg.Data) != 1 {
			t.Fatalf("got %d items, want 1", len(msg.Data))
		}
		if msg.Data[0].DeviceStatus != SnapshotStatusError {
			t.Fatalf("device_status = %s, want error", msg.Data[0].DeviceStatus)
		}
		if msg.Data[0].DeviceTime != nil {
			t.Fatalf("device_time = %v, want nil for error status", msg.Data[0].DeviceTime)
		}
	case <-time.After(time.Second):
		t.Fatal("timed out waiting for error snapshot")
	}
}

func TestAppTopicUsesDeviceTopicAppID(t *testing.T) {
	got := appTopic("gnss", "event_on_full_rmc", "app_location")
	want := "gnss/event_on_full_rmc/app_location"
	if got != want {
		t.Fatalf("appTopic = %q, want %q", got, want)
	}
}

func TestLegacyRawTopicUsesDeviceTopicRawSuffix(t *testing.T) {
	got := legacyRawTopic("gnss", "event_on_full_rmc")
	want := "gnss/event_on_full_rmc/__raw__"
	if got != want {
		t.Fatalf("legacyRawTopic = %q, want %q", got, want)
	}
}
