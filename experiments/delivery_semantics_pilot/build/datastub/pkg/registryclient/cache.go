package registryclient

import (
	"context"
	"errors"
	"fmt"
	"math/rand"
	"sync"
	"sync/atomic"
	"time"
)

type entry[T any] struct {
	value               T
	valid               bool
	success, used, next time.Time
	err                 error
	failures            int
	refs                int
	wait                chan struct{}
}

type Cache[T any] struct {
	mu                                sync.Mutex
	entries                           map[string]*entry[T]
	jobs                              chan string
	load                              func(context.Context, string) (T, error)
	cfg                               Config
	ctx                               context.Context
	cancel                            context.CancelFunc
	wg                                sync.WaitGroup
	now                               func() time.Time
	Hits, Misses, Refreshes, Failures atomic.Uint64
}

func NewCache[T any](parent context.Context, cfg Config, load func(context.Context, string) (T, error)) *Cache[T] {
	cfg = cfg.Defaults()
	ctx, cancel := context.WithCancel(parent)
	c := &Cache[T]{entries: make(map[string]*entry[T]), jobs: make(chan string, cfg.MaxEntries), load: load, cfg: cfg, ctx: ctx, cancel: cancel, now: time.Now}
	for i := 0; i < cfg.RefreshWorkers; i++ {
		c.wg.Add(1)
		go c.worker()
	}
	c.wg.Add(1)
	go func() {
		defer c.wg.Done()
		ticker := time.NewTicker(250 * time.Millisecond)
		defer ticker.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				c.sweep()
			}
		}
	}()
	return c
}

func (c *Cache[T]) entry(key string) (*entry[T], error) {
	if e := c.entries[key]; e != nil {
		return e, nil
	}
	if len(c.entries) >= c.cfg.MaxEntries {
		oldKey := ""
		var oldest time.Time
		for k, e := range c.entries {
			if e.refs == 0 && e.wait == nil && (oldKey == "" || e.used.Before(oldest)) {
				oldKey = k
				oldest = e.used
			}
		}
		if oldKey == "" {
			return nil, fmt.Errorf("registry cache capacity reached")
		}
		delete(c.entries, oldKey)
	}
	e := &entry[T]{used: c.now()}
	c.entries[key] = e
	return e, nil
}

func (c *Cache[T]) schedule(key string, e *entry[T]) {
	if e.wait != nil || c.now().Before(e.next) || c.ctx.Err() != nil {
		return
	}
	e.wait = make(chan struct{})
	select {
	case c.jobs <- key:
	default:
		close(e.wait)
		e.wait = nil
		e.next = c.now().Add(time.Second)
	}
}

// Get returns a valid (possibly stale) value immediately. A cache miss waits
// on the shared bounded refresh, without transferring ownership of that refresh
// to the calling request. A disconnected waiter cannot cancel other waiters.
func (c *Cache[T]) Get(ctx context.Context, key string) (T, error) {
	var zero T
	if err := c.ctx.Err(); err != nil {
		return zero, err
	}
	if err := ctx.Err(); err != nil {
		return zero, err
	}
	c.mu.Lock()
	e, err := c.entry(key)
	if err != nil {
		c.mu.Unlock()
		return zero, err
	}
	e.used = c.now()
	c.schedule(key, e)
	if e.valid && c.now().Sub(e.success) < c.cfg.MaxAge {
		v := e.value
		c.Hits.Add(1)
		c.mu.Unlock()
		return v, nil
	}
	c.Misses.Add(1)
	wait := e.wait
	if wait == nil {
		err = e.err
		if err == nil {
			err = fmt.Errorf("registry cache refresh unavailable")
		}
		c.mu.Unlock()
		return zero, err
	}
	c.mu.Unlock()
	select {
	case <-ctx.Done():
		return zero, ctx.Err()
	case <-c.ctx.Done():
		return zero, c.ctx.Err()
	case <-wait:
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	if e.valid && c.now().Sub(e.success) < c.cfg.MaxAge {
		return e.value, nil
	}
	if e.err != nil {
		return zero, e.err
	}
	return zero, fmt.Errorf("registry cache expired")
}

// Retain pins an entry while a subscription is using it. Release is idempotent.
func (c *Cache[T]) Retain(key string) func() {
	c.mu.Lock()
	e, err := c.entry(key)
	if err == nil {
		e.refs++
		e.used = c.now()
	}
	c.mu.Unlock()
	var once sync.Once
	return func() {
		once.Do(func() {
			c.mu.Lock()
			defer c.mu.Unlock()
			if err == nil {
				e.refs--
				e.used = c.now()
			}
		})
	}
}

// Touch schedules work without waiting; used for producer registration.
func (c *Cache[T]) Touch(key string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if e, err := c.entry(key); err == nil {
		e.used = c.now()
		c.schedule(key, e)
	}
}

func (c *Cache[T]) sweep() {
	c.mu.Lock()
	defer c.mu.Unlock()
	for k, e := range c.entries {
		idle := c.now().Sub(e.used)
		if e.refs == 0 && e.wait == nil && idle >= c.cfg.IdleTTL {
			delete(c.entries, k)
			continue
		}
		// Inactive keys retain their last good snapshot but don't generate traffic.
		if e.refs > 0 || idle < c.cfg.RefreshInterval {
			c.schedule(k, e)
		}
	}
}

func (c *Cache[T]) worker() {
	defer c.wg.Done()
	for {
		select {
		case <-c.ctx.Done():
			return
		case key := <-c.jobs:
			ctx, cancel := context.WithTimeout(c.ctx, c.cfg.RequestTimeout)
			v, err := c.load(ctx, key)
			cancel()
			c.Refreshes.Add(1)
			c.mu.Lock()
			e := c.entries[key]
			if e != nil {
				e.err = err
				if err == nil {
					e.value = v
					e.valid = true
					e.success = c.now()
					e.failures = 0
					e.next = c.now().Add(c.cfg.RefreshInterval)
				} else {
					c.Failures.Add(1)
					e.failures++
					var status *HTTPError
					if errors.As(err, &status) && status.Authoritative() {
						e.valid = false
					}
					backoff := time.Second << min(e.failures-1, 3)
					if backoff > 5*time.Second {
						backoff = 5 * time.Second
					}
					e.next = c.now().Add(time.Duration(float64(backoff) * (0.8 + rand.Float64()*0.4)))
				}
				if e.wait != nil {
					close(e.wait)
					e.wait = nil
				}
			}
			c.mu.Unlock()
		}
	}
}

func (c *Cache[T]) Close() { c.cancel(); c.wg.Wait() }

func (c *Cache[T]) Diagnostics() string {
	c.mu.Lock()
	defer c.mu.Unlock()
	var age time.Duration
	var last error
	for _, e := range c.entries {
		if e.valid {
			age = max(age, c.now().Sub(e.success))
		}
		if e.err != nil {
			last = e.err
		}
	}
	return fmt.Sprintf("entries=%d oldest_success_age=%s sample_error=%v", len(c.entries), age.Round(time.Second), last)
}
