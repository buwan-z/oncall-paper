package registryclient

import (
	"context"
	"errors"
	"gopkg.in/yaml.v2"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"testing"
	"time"
)

func eventually(t *testing.T, f func() bool) {
	t.Helper()
	deadline := time.Now().Add(2 * time.Second)
	for !f() {
		if time.Now().After(deadline) {
			t.Fatal("condition not reached")
		}
		time.Sleep(time.Millisecond)
	}
}

func TestConfigYAMLDurationsAndValidation(t *testing.T) {
	var c Config
	if err := yaml.Unmarshal([]byte("request_timeout: 500ms\ndial_timeout: 200ms\nrefresh_interval: 5s\nmax_age: 5m\nidle_ttl: 15m\n"), &c); err != nil {
		t.Fatal(err)
	}
	if err := c.Validate(); err != nil {
		t.Fatal(err)
	}
	if c.RequestTimeout != 500*time.Millisecond || c.MaxAge != 5*time.Minute || c.IdleTTL != 15*time.Minute {
		t.Fatal(c)
	}
	c.RequestTimeout = -time.Second
	if c.Validate() == nil {
		t.Fatal("accepted negative timeout")
	}
	c = Config{MaxIdlePerHost: 65, MaxConnsPerHost: 64}
	if c.Validate() == nil {
		t.Fatal("accepted invalid pool bounds")
	}
}

func TestCacheCoalescesConcurrentMissesAndCanceledWaiter(t *testing.T) {
	gate := make(chan struct{})
	var calls atomic.Int64
	c := NewCache(context.Background(), Config{}, func(ctx context.Context, _ string) (int, error) {
		calls.Add(1)
		select {
		case <-gate:
			return 42, nil
		case <-ctx.Done():
			return 0, ctx.Err()
		}
	})
	defer c.Close()
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := c.Get(ctx, "key"); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
	var wg sync.WaitGroup
	for i := 0; i < 64; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			v, err := c.Get(context.Background(), "key")
			if err != nil || v != 42 {
				t.Errorf("%d %v", v, err)
			}
		}()
	}
	eventually(t, func() bool { return calls.Load() == 1 })
	close(gate)
	wg.Wait()
	if calls.Load() != 1 {
		t.Fatalf("loads=%d", calls.Load())
	}
}

func TestCacheStaleFailureExpiryDeletionAndIdleEviction(t *testing.T) {
	var mode atomic.Int64
	c := NewCache(context.Background(), Config{}, func(context.Context, string) ([]int, error) {
		switch mode.Load() {
		case 1:
			return nil, syscall.EADDRNOTAVAIL
		case 2:
			return []int{}, nil
		}
		return []int{7}, nil
	})
	defer c.Close()
	now := time.Now()
	c.mu.Lock()
	c.now = func() time.Time { return now }
	c.mu.Unlock()
	advance := func(d time.Duration) { c.mu.Lock(); now = now.Add(d); c.mu.Unlock() }
	if v, err := c.Get(context.Background(), "k"); err != nil || len(v) != 1 {
		t.Fatal(v, err)
	}
	mode.Store(1)
	advance(6 * time.Second)
	if v, err := c.Get(context.Background(), "k"); err != nil || len(v) != 1 {
		t.Fatal("lost stale value", v, err)
	}
	eventually(t, func() bool { return c.Failures.Load() == 1 })
	advance(5 * time.Minute)
	if _, err := c.Get(context.Background(), "k"); err == nil {
		t.Fatal("served expired strategy")
	}
	mode.Store(2)
	advance(10 * time.Second)
	if v, err := c.Get(context.Background(), "k"); err != nil || len(v) != 0 {
		t.Fatal("authoritative empty list", v, err)
	}
	release := c.Retain("k")
	advance(16 * time.Minute)
	c.sweep()
	c.mu.Lock()
	n := len(c.entries)
	c.mu.Unlock()
	if n != 1 {
		t.Fatal("pinned cache evicted")
	}
	eventually(t, func() bool { c.mu.Lock(); defer c.mu.Unlock(); return c.entries["k"].wait == nil })
	release()
	advance(16 * time.Minute)
	c.sweep()
	c.mu.Lock()
	n = len(c.entries)
	c.mu.Unlock()
	if n != 0 {
		t.Fatal("idle cache not evicted")
	}
}

func TestCacheCapacityAndAuthoritativeError(t *testing.T) {
	var reject atomic.Bool
	c := NewCache(context.Background(), Config{MaxEntries: 1}, func(context.Context, string) (int, error) {
		if reject.Load() {
			return 0, &HTTPError{Status: 404}
		}
		return 1, nil
	})
	defer c.Close()
	if _, err := c.Get(context.Background(), "a"); err != nil {
		t.Fatal(err)
	}
	release := c.Retain("a")
	defer release()
	if _, err := c.Get(context.Background(), "b"); err == nil {
		t.Fatal("unbounded capacity")
	}
	reject.Store(true)
	c.mu.Lock()
	c.entries["a"].next = time.Time{}
	c.mu.Unlock()
	c.Get(context.Background(), "a")
	eventually(t, func() bool { return c.Failures.Load() > 0 })
	if _, err := c.Get(context.Background(), "a"); err == nil {
		t.Fatal("404 preserved invalid address")
	}
}

func TestHTTPBoundedTimeoutInvalidResponseAndAddressError(t *testing.T) {
	for _, tc := range []struct {
		name, body string
		status     int
		delay      time.Duration
	}{
		{"invalid", "broken", 200, 0}, {"server_failure", "{}", 503, 0}, {"oversize", strings.Repeat("x", (4<<20)+1), 200, 0}, {"slow", "{}", 200, 100 * time.Millisecond},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				time.Sleep(tc.delay)
				w.WriteHeader(tc.status)
				w.Write([]byte(tc.body))
			}))
			defer s.Close()
			c := NewClient(Config{RequestTimeout: 30 * time.Millisecond})
			defer c.Close()
			var out interface{}
			if err := c.JSON(context.Background(), http.MethodGet, s.URL, nil, &out); err == nil {
				t.Fatal("accepted invalid/late response")
			}
		})
	}
	c := NewClient(Config{})
	defer c.Close()
	c.HTTP.Transport = &http.Transport{DialContext: func(context.Context, string, string) (net.Conn, error) { return nil, syscall.EADDRNOTAVAIL }}
	if err := c.JSON(context.Background(), http.MethodGet, "http://127.0.0.1:1", nil, nil); !errors.Is(err, syscall.EADDRNOTAVAIL) {
		t.Fatal(err)
	}
}

func TestServiceRejectsMalformedPolicyAndCoalescesWarmQueries(t *testing.T) {
	var calls atomic.Int64
	var bad atomic.Bool
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		if bad.Load() {
			w.Write([]byte(`[{"app_id":"a"}]`))
			return
		}
		w.Write([]byte(`[{"app_id":"a","device_name":"d","device_topic":"t","device_fields":["*"],"data_mode":"filtered"}]`))
	}))
	defer s.Close()
	r := NewService(context.Background(), s.URL, Config{}, time.Minute)
	defer r.Close()
	for i := 0; i < 300; i++ {
		if _, err := r.Subscriptions.Get(context.Background(), s.URL); err != nil {
			t.Fatal(err)
		}
	}
	if calls.Load() != 1 {
		t.Fatalf("queries=%d", calls.Load())
	}
	bad.Store(true)
	if _, err := r.Subscriptions.Get(context.Background(), s.URL+"/bad"); err == nil {
		t.Fatal("accepted invalid policy")
	}
}
