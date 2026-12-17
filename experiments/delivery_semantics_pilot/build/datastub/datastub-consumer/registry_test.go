package main

import (
	"context"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/fudan-se/kubeedge/datastub/pkg/registryclient"
	"github.com/gorilla/websocket"
)

func TestRegistryFailureReturnsExplicitRetryClose(t *testing.T) {
	old := config
	defer func() { config = old }()
	config.CloudRegistryURL = "http://127.0.0.1:19998"
	r := getRegistry()
	r.Client.HTTP.Transport = &http.Transport{DialContext: func(context.Context, string, string) (net.Conn, error) { return nil, syscall.EADDRNOTAVAIL }}
	s := httptest.NewServer(http.HandlerFunc(handleSubscribeRequest))
	defer s.Close()
	conn, resp, err := websocket.DefaultDialer.Dial("ws"+strings.TrimPrefix(s.URL, "http")+"/subscribe?app_id=test", nil)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	if resp.StatusCode != 101 {
		t.Fatal(resp.StatusCode)
	}
	conn.SetReadDeadline(time.Now().Add(time.Second))
	var msg ErrorMsg
	if err := conn.ReadJSON(&msg); err != nil || !strings.Contains(msg.Error, "cannot assign requested address") {
		t.Fatal(msg, err)
	}
	if _, _, err := conn.ReadMessage(); !websocket.IsCloseError(err, websocket.CloseTryAgainLater) {
		t.Fatalf("close=%v", err)
	}
}

func TestWarmSubscriptionCacheSurvivesRegistryOutage(t *testing.T) {
	old := config
	defer func() { config = old }()
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Write([]byte(`[{"app_id":"warm","device_name":"gnss","device_topic":"event_on_full_rmc","device_fields":["*"]}]`))
	}))
	config.CloudRegistryURL = s.URL
	if _, err := subscriptionTargets(context.Background(), "warm"); err != nil {
		t.Fatal(err)
	}
	s.Close()
	for i := 0; i < 300; i++ {
		if targets, err := subscriptionTargets(context.Background(), "warm"); err != nil || len(targets) != 1 {
			t.Fatal(targets, err)
		}
	}
	if getRegistry().Client.Requests.Load() != 1 {
		t.Fatal("warm reconnects requery registry")
	}
}

func TestOldConfigGetsRegistryDefaults(t *testing.T) {
	c := registryclient.Config{}.Defaults()
	if c.MaxAge != 5*time.Minute || c.RefreshInterval != 5*time.Second || c.MaxIdlePerHost != 32 {
		t.Fatal(c)
	}
}
