// Package registryclient provides bounded registry HTTP requests and shared,
// process-local stale-while-revalidate caches. It never changes wire schemas.
package registryclient

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"strings"
	"sync/atomic"
	"time"
)

type Config struct {
	RequestTimeout  time.Duration `yaml:"request_timeout"`
	DialTimeout     time.Duration `yaml:"dial_timeout"`
	MaxIdlePerHost  int           `yaml:"max_idle_connections_per_host"`
	MaxConnsPerHost int           `yaml:"max_connections_per_host"`
	RefreshInterval time.Duration `yaml:"refresh_interval"`
	MaxAge          time.Duration `yaml:"max_age"`
	RefreshWorkers  int           `yaml:"refresh_workers"`
	MaxEntries      int           `yaml:"max_entries"`
	IdleTTL         time.Duration `yaml:"idle_ttl"`
}

func (c Config) Defaults() Config {
	if c.RequestTimeout == 0 {
		c.RequestTimeout = 500 * time.Millisecond
	}
	if c.DialTimeout == 0 {
		c.DialTimeout = 200 * time.Millisecond
	}
	if c.MaxIdlePerHost == 0 {
		c.MaxIdlePerHost = 32
	}
	if c.MaxConnsPerHost == 0 {
		c.MaxConnsPerHost = 64
	}
	if c.RefreshInterval == 0 {
		c.RefreshInterval = 5 * time.Second
	}
	if c.MaxAge == 0 {
		c.MaxAge = 5 * time.Minute
	}
	if c.RefreshWorkers == 0 {
		c.RefreshWorkers = 8
	}
	if c.MaxEntries == 0 {
		c.MaxEntries = 4096
	}
	if c.IdleTTL == 0 {
		c.IdleTTL = 15 * time.Minute
	}
	return c
}

func (c Config) Validate() error {
	c = c.Defaults()
	if c.RequestTimeout <= 0 || c.DialTimeout <= 0 || c.RefreshInterval <= 0 || c.MaxAge < c.RefreshInterval || c.IdleTTL <= 0 || c.MaxIdlePerHost < 1 || c.MaxConnsPerHost < c.MaxIdlePerHost || c.RefreshWorkers < 1 || c.MaxEntries < 1 {
		return fmt.Errorf("invalid registry_client limits or durations")
	}
	return nil
}

type HTTPError struct {
	Status int
	URL    string
}

func (e *HTTPError) Error() string { return fmt.Sprintf("registry HTTP %d: %s", e.Status, e.URL) }
func (e *HTTPError) Authoritative() bool {
	return e.Status >= 400 && e.Status < 500 && e.Status != 408 && e.Status != 429
}

type Client struct {
	slots     chan struct{}
	HTTP      *http.Client
	Requests  atomic.Uint64
	Failures  atomic.Uint64
	ElapsedNS atomic.Uint64
}

func NewClient(c Config) *Client {
	c = c.Defaults()
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.DialContext = (&net.Dialer{Timeout: c.DialTimeout, KeepAlive: 30 * time.Second}).DialContext
	transport.MaxIdleConns = c.MaxConnsPerHost
	transport.MaxIdleConnsPerHost = c.MaxIdlePerHost
	transport.MaxConnsPerHost = c.MaxConnsPerHost
	transport.IdleConnTimeout = 90 * time.Second
	transport.ResponseHeaderTimeout = c.RequestTimeout
	return &Client{HTTP: &http.Client{Transport: transport, Timeout: c.RequestTimeout}, slots: make(chan struct{}, c.RefreshWorkers)}
}

func (c *Client) JSON(ctx context.Context, method, endpoint string, body interface{}, out interface{}) (err error) {
	select {
	case c.slots <- struct{}{}:
		defer func() { <-c.slots }()
	case <-ctx.Done():
		return ctx.Err()
	}
	started := time.Now()
	c.Requests.Add(1)
	defer func() {
		c.ElapsedNS.Add(uint64(time.Since(started)))
		if err != nil {
			c.Failures.Add(1)
		}
	}()
	var data []byte
	if body != nil {
		data, err = json.Marshal(body)
		if err != nil {
			return err
		}
	}
	req, err := http.NewRequestWithContext(ctx, method, endpoint, bytes.NewReader(data))
	if err != nil {
		return err
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	resp, err := c.HTTP.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	const limit = 4 << 20
	data, err = io.ReadAll(io.LimitReader(resp.Body, limit+1))
	if err != nil {
		return err
	}
	if len(data) > limit {
		return fmt.Errorf("registry response exceeds 4MiB")
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return &HTTPError{Status: resp.StatusCode, URL: endpoint}
	}
	if out != nil {
		if err = json.Unmarshal(data, out); err != nil {
			return fmt.Errorf("invalid registry JSON: %w", err)
		}
	}
	return nil
}

func Endpoint(base, path string) string { return strings.TrimRight(base, "/") + path }
func (c *Client) Close()                { c.HTTP.CloseIdleConnections() }
