package registryclient

import (
	"context"
	"fmt"
	"github.com/fudan-se/kubeedge/datastub/types"
	"k8s.io/klog/v2"
	"net/http"
	"net/url"
	"runtime"
	"time"
)

type Service struct {
	Base          string
	Client        *Client
	Subscriptions *Cache[[]types.ConsumerSubscription]
	Addresses     *Cache[types.ProducerInfo]
	Registrations *Cache[bool]
	cancel        context.CancelFunc
}

func NewService(parent context.Context, base string, cfg Config, keepalive time.Duration) *Service {
	ctx, cancel := context.WithCancel(parent)
	s := &Service{Base: base, Client: NewClient(cfg), cancel: cancel}
	s.Subscriptions = NewCache(ctx, cfg, func(ctx context.Context, key string) ([]types.ConsumerSubscription, error) {
		var out []types.ConsumerSubscription
		err := s.Client.JSON(ctx, http.MethodGet, key, nil, &out)
		if err == nil {
			for _, sub := range out {
				if sub.AppID == "" || sub.DeviceName == "" || sub.DeviceTopic == "" {
					return nil, fmt.Errorf("invalid registry subscription")
				}
				switch sub.EffectiveDataMode() {
				case types.DataModeFiltered, types.DataModeFilteredRaw:
					if len(sub.DeviceFields) == 0 {
						return nil, fmt.Errorf("filtered subscription missing fields")
					}
					if e := types.ValidateDeviceFieldPatterns(sub.DeviceFields); e != nil {
						return nil, e
					}
				case types.DataModeRaw:
				default:
					return nil, fmt.Errorf("invalid registry data_mode")
				}
			}
		}
		return out, err
	})
	s.Addresses = NewCache(ctx, cfg, func(ctx context.Context, key string) (types.ProducerInfo, error) {
		var out types.ProducerInfo
		err := s.Client.JSON(ctx, http.MethodGet, key, nil, &out)
		if err == nil {
			u, e := url.Parse(out.DeviceAddress)
			if e != nil || u.Scheme != "tcp" || u.Hostname() == "" || u.Port() == "" || out.DeviceName == "" || out.DeviceTopic == "" {
				err = fmt.Errorf("invalid registry producer address")
			}
		}
		return out, err
	})
	regCfg := cfg.Defaults()
	if keepalive <= 0 {
		keepalive = time.Minute
	}
	regCfg.RefreshInterval = keepalive
	if regCfg.MaxAge < keepalive {
		regCfg.MaxAge = keepalive * 2
	}
	s.Registrations = NewCache(ctx, regCfg, func(ctx context.Context, key string) (bool, error) {
		q, err := url.ParseQuery(key)
		if err != nil {
			return false, err
		}
		p := types.ProducerInfo{DeviceName: q.Get("device"), DeviceTopic: q.Get("topic"), DeviceAddress: q.Get("address")}
		err = s.Client.JSON(ctx, http.MethodPost, Endpoint(base, "/register_producer_address"), p, nil)
		return err == nil, err
	})
	go func() {
		ticker := time.NewTicker(time.Minute)
		defer ticker.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				klog.Infof("registry stats requests=%d failures=%d http_ms=%d cache_hits=%d cache_misses=%d refresh_failures=%d", s.Client.Requests.Load(), s.Client.Failures.Load(), s.Client.ElapsedNS.Load()/uint64(time.Millisecond), s.Subscriptions.Hits.Load()+s.Addresses.Hits.Load(), s.Subscriptions.Misses.Load()+s.Addresses.Misses.Load(), s.Subscriptions.Failures.Load()+s.Addresses.Failures.Load()+s.Registrations.Failures.Load())
				klog.Infof("registry goroutines=%d subscriptions %s addresses %s registrations %s", runtime.NumGoroutine(), s.Subscriptions.Diagnostics(), s.Addresses.Diagnostics(), s.Registrations.Diagnostics())
			}
		}
	}()
	return s
}

func (s *Service) SubKey(q url.Values) string {
	return Endpoint(s.Base, "/get_consumer_subscriptions?") + q.Encode()
}
func (s *Service) AddressKey(q url.Values) string {
	return Endpoint(s.Base, "/get_producer_address?") + q.Encode()
}
func (s *Service) Close() {
	s.cancel()
	s.Subscriptions.Close()
	s.Addresses.Close()
	s.Registrations.Close()
	s.Client.Close()
}
