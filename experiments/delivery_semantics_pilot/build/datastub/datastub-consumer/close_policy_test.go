package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

// Invalid/missing subscription parameters must deliver the useful JSON error
// and a real policy-violation close frame, even when the registry is unavailable.
func TestMissingSubscriptionParametersCloseWithPolicyViolation(t *testing.T) {
	var registryCalls atomic.Int64
	registryServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		registryCalls.Add(1)
		http.Error(w, "registry should not be contacted", http.StatusServiceUnavailable)
	}))
	defer registryServer.Close()
	previous := config
	config.CloudRegistryURL = registryServer.URL
	defer func() { config = previous }()
	server := httptest.NewServer(http.HandlerFunc(handleSubscribeRequest))
	defer server.Close()
	for _, query := range []string{"", "?", "?app_id=", "?app_id=%20%20", "?device_name=&topic=", "?topic=%20", "?device_name=gyro", "?topic=event_on_full_hdt", "?foo=bar"} {
		t.Run(query, func(t *testing.T) {
			conn, response, err := websocket.DefaultDialer.Dial("ws"+strings.TrimPrefix(server.URL, "http")+"/subscribe"+query, nil)
			if err != nil {
				t.Fatal(err)
			}
			defer conn.Close()
			if response.StatusCode != http.StatusSwitchingProtocols {
				t.Fatalf("upgrade status=%d", response.StatusCode)
			}
			conn.SetReadDeadline(time.Now().Add(time.Second))
			var message ErrorMsg
			if err := conn.ReadJSON(&message); err != nil {
				t.Fatal(err)
			}
			if !strings.Contains(message.Error, "required") {
				t.Fatalf("missing error detail: %#v", message)
			}
			if _, _, err := conn.ReadMessage(); !websocket.IsCloseError(err, websocket.ClosePolicyViolation) {
				t.Fatalf("want close 1008, got %v", err)
			}
		})
	}
	if registryCalls.Load() != 0 {
		t.Fatalf("invalid inputs queried registry %d times", registryCalls.Load())
	}
}
