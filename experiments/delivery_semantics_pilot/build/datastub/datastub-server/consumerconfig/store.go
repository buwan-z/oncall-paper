package consumerconfig

import (
	"context"
	"fmt"
	"net/http"
	"strings"
	"time"

	"github.com/fudan-se/kubeedge/datastub/datastub-server/config"
	reg "github.com/fudan-se/kubeedge/datastub/datastub-server/registry"
	"github.com/fudan-se/kubeedge/datastub/types"
	"gopkg.in/yaml.v2"
	v1 "k8s.io/api/core/v1"
	k8serrors "k8s.io/apimachinery/pkg/api/errors"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/client-go/kubernetes"
	"k8s.io/client-go/rest"
)

type Store struct {
	coreClient kubernetes.Interface
	config     *config.DataStubServerConfig
	now        func() time.Time
}

type DefaultsResponse struct {
	ResourceVersion  string                       `json:"resource_version"`
	ConsumerDefaults types.ConsumerDefaultsConfig `json:"consumer_defaults"`
}

func NewStore(restConfig *rest.Config, serverConfig *config.DataStubServerConfig) (*Store, error) {
	coreClient, err := kubernetes.NewForConfig(restConfig)
	if err != nil {
		return nil, fmt.Errorf("create core kubernetes client: %w", err)
	}
	return &Store{
		coreClient: coreClient,
		config:     serverConfig,
		now:        time.Now,
	}, nil
}

func NewStoreForClients(coreClient kubernetes.Interface, serverConfig *config.DataStubServerConfig) *Store {
	return &Store{
		coreClient: coreClient,
		config:     serverConfig,
		now:        time.Now,
	}
}

func (s *Store) LoadInitialDefaults(ctx context.Context) error {
	defaults := s.config.ConsumerDefaults
	if len(defaults.Subscriptions) == 0 {
		cm, err := s.getConfigMap(ctx)
		if err == nil {
			parsed, err := s.parseConfigMap(cm)
			if err != nil {
				return err
			}
			defaults = parsed.ConsumerDefaults
		} else if !k8serrors.IsNotFound(err) {
			return err
		}
	}
	return s.replaceDefaults(ctx, defaults)
}

func (s *Store) Reload(ctx context.Context) (*DefaultsResponse, error) {
	cm, err := s.getConfigMap(ctx)
	if err != nil {
		return nil, err
	}
	parsed, err := s.parseConfigMap(cm)
	if err != nil {
		return nil, err
	}
	if err := s.replaceDefaults(ctx, parsed.ConsumerDefaults); err != nil {
		return nil, err
	}
	return &DefaultsResponse{
		ResourceVersion:  cm.ResourceVersion,
		ConsumerDefaults: parsed.ConsumerDefaults,
	}, nil
}

func (s *Store) Get(ctx context.Context) (*DefaultsResponse, error) {
	cm, err := s.getConfigMap(ctx)
	if err != nil {
		return nil, err
	}
	parsed, err := s.parseConfigMap(cm)
	if err != nil {
		return nil, err
	}
	return defaultsResponse(cm, parsed.ConsumerDefaults), nil
}

type SubscriptionKey struct {
	AppID       string
	DeviceName  string
	DeviceTopic string
}

func (s *Store) Create(ctx context.Context, sub types.ConsumerSubscription) (*DefaultsResponse, error) {
	cm, parsed, err := s.readForUpdate(ctx)
	if err != nil {
		return nil, err
	}
	sub = normalizeSubscription(sub)
	if err := s.ValidateSubscription(ctx, sub); err != nil {
		return nil, err
	}
	if findSubscription(parsed.ConsumerDefaults.Subscriptions, keyFor(sub)) >= 0 {
		return nil, NewHTTPError(http.StatusConflict, "consumer subscription already exists")
	}
	sub.ConfigUpdatedAt = types.NewAPITime(s.now())
	parsed.ConsumerDefaults.Subscriptions = append(parsed.ConsumerDefaults.Subscriptions, sub)
	return s.persist(ctx, cm, parsed)
}

func (s *Store) Update(ctx context.Context, key SubscriptionKey, sub types.ConsumerSubscription) (*DefaultsResponse, error) {
	if err := validateKey(key); err != nil {
		return nil, err
	}
	cm, parsed, err := s.readForUpdate(ctx)
	if err != nil {
		return nil, err
	}
	index := findSubscription(parsed.ConsumerDefaults.Subscriptions, key)
	if index < 0 {
		return nil, NewHTTPError(http.StatusNotFound, "consumer subscription not found")
	}
	sub = normalizeSubscription(sub)
	if err := s.ValidateSubscription(ctx, sub); err != nil {
		return nil, err
	}
	newKey := keyFor(sub)
	if duplicate := findSubscription(parsed.ConsumerDefaults.Subscriptions, newKey); duplicate >= 0 && duplicate != index {
		return nil, NewHTTPError(http.StatusConflict, "consumer subscription already exists")
	}
	sub.ConfigUpdatedAt = types.NewAPITime(s.now())
	parsed.ConsumerDefaults.Subscriptions[index] = sub
	return s.persist(ctx, cm, parsed)
}

func (s *Store) Delete(ctx context.Context, key SubscriptionKey) (*DefaultsResponse, error) {
	if err := validateKey(key); err != nil {
		return nil, err
	}
	cm, parsed, err := s.readForUpdate(ctx)
	if err != nil {
		return nil, err
	}
	index := findSubscription(parsed.ConsumerDefaults.Subscriptions, key)
	if index < 0 {
		return nil, NewHTTPError(http.StatusNotFound, "consumer subscription not found")
	}
	parsed.ConsumerDefaults.Subscriptions = append(
		parsed.ConsumerDefaults.Subscriptions[:index],
		parsed.ConsumerDefaults.Subscriptions[index+1:]...,
	)
	return s.persist(ctx, cm, parsed)
}

func (s *Store) ValidateSubscription(ctx context.Context, sub types.ConsumerSubscription) error {
	if strings.TrimSpace(sub.AppID) == "" {
		return NewHTTPError(http.StatusBadRequest, "app_id is required")
	}
	if strings.TrimSpace(sub.DeviceName) == "" {
		return NewHTTPError(http.StatusBadRequest, "device_name is required")
	}
	if strings.TrimSpace(sub.DeviceTopic) == "" {
		return NewHTTPError(http.StatusBadRequest, "device_topic is required")
	}
	switch sub.EffectiveDataMode() {
	case types.DataModeFiltered, types.DataModeFilteredRaw:
		fields := types.NormalizeDeviceFields(sub.DeviceFields)
		if len(fields) == 0 {
			return NewHTTPError(http.StatusBadRequest, "device_fields is required for filtered or filtered+raw data_mode")
		}
		if err := types.ValidateDeviceFieldPatterns(fields); err != nil {
			return NewHTTPError(http.StatusBadRequest, err.Error())
		}
	case types.DataModeRaw:
		if len(types.NormalizeDeviceFields(sub.DeviceFields)) != 0 {
			return NewHTTPError(http.StatusBadRequest, "device_fields must be empty for raw data_mode")
		}
	default:
		return NewHTTPError(http.StatusBadRequest, "data_mode must be filtered, raw, or filtered+raw")
	}
	return nil
}

func (s *Store) getConfigMap(ctx context.Context) (*v1.ConfigMap, error) {
	return s.coreClient.CoreV1().ConfigMaps(s.config.ConsumerConfigMapNamespace).Get(ctx, s.config.ConsumerConfigMapName, metav1.GetOptions{})
}

func (s *Store) parseConfigMap(cm *v1.ConfigMap) (*config.DataStubServerConfig, error) {
	raw := cm.Data[s.config.ConsumerConfigMapKey]
	if raw == "" {
		return nil, NewHTTPError(http.StatusBadRequest, fmt.Sprintf("configmap key %s is empty", s.config.ConsumerConfigMapKey))
	}
	var parsed config.DataStubServerConfig
	if err := yaml.Unmarshal([]byte(raw), &parsed); err != nil {
		return nil, NewHTTPError(http.StatusBadRequest, fmt.Sprintf("decode config yaml: %v", err))
	}
	if err := parsed.Validate(); err != nil {
		return nil, NewHTTPError(http.StatusBadRequest, err.Error())
	}
	for i := range parsed.ConsumerDefaults.Subscriptions {
		parsed.ConsumerDefaults.Subscriptions[i] = normalizeSubscription(parsed.ConsumerDefaults.Subscriptions[i])
	}
	if err := s.validateDefaults(context.Background(), parsed.ConsumerDefaults); err != nil {
		return nil, err
	}
	return &parsed, nil
}

func (s *Store) replaceDefaults(ctx context.Context, defaults types.ConsumerDefaultsConfig) error {
	for i := range defaults.Subscriptions {
		defaults.Subscriptions[i] = normalizeSubscription(defaults.Subscriptions[i])
	}
	if err := s.validateDefaults(ctx, defaults); err != nil {
		return err
	}
	reg.ReplaceConsumerRegistryCache(defaults.Subscriptions)
	s.config.ConsumerDefaults = defaults
	return nil
}

func (s *Store) validateDefaults(ctx context.Context, defaults types.ConsumerDefaultsConfig) error {
	seen := make(map[SubscriptionKey]struct{}, len(defaults.Subscriptions))
	for _, sub := range defaults.Subscriptions {
		if err := s.ValidateSubscription(ctx, sub); err != nil {
			return fmt.Errorf("invalid default subscription app_id=%s device_name=%s device_topic=%s: %w", sub.AppID, sub.DeviceName, sub.DeviceTopic, err)
		}
		key := keyFor(sub)
		if _, ok := seen[key]; ok {
			return NewHTTPError(http.StatusConflict, "duplicate consumer subscription")
		}
		seen[key] = struct{}{}
	}
	return nil
}

func (s *Store) readForUpdate(ctx context.Context) (*v1.ConfigMap, *config.DataStubServerConfig, error) {
	cm, err := s.getConfigMap(ctx)
	if err != nil {
		return nil, nil, err
	}
	parsed, err := s.parseConfigMap(cm)
	if err != nil {
		return nil, nil, err
	}
	return cm, parsed, nil
}

func (s *Store) persist(ctx context.Context, cm *v1.ConfigMap, parsed *config.DataStubServerConfig) (*DefaultsResponse, error) {
	parsed.ConsumerDefaults.Version = 2
	if err := s.validateDefaults(ctx, parsed.ConsumerDefaults); err != nil {
		return nil, err
	}
	raw, err := yaml.Marshal(parsed)
	if err != nil {
		return nil, NewHTTPError(http.StatusBadRequest, fmt.Sprintf("encode config yaml: %v", err))
	}
	updated := cm.DeepCopy()
	if updated.Data == nil {
		updated.Data = make(map[string]string)
	}
	updated.Data[s.config.ConsumerConfigMapKey] = string(raw)
	updated, err = s.coreClient.CoreV1().ConfigMaps(s.config.ConsumerConfigMapNamespace).Update(ctx, updated, metav1.UpdateOptions{})
	if err != nil {
		return nil, err
	}
	if err := s.replaceDefaults(ctx, parsed.ConsumerDefaults); err != nil {
		return nil, err
	}
	return defaultsResponse(updated, parsed.ConsumerDefaults), nil
}

func defaultsResponse(cm *v1.ConfigMap, defaults types.ConsumerDefaultsConfig) *DefaultsResponse {
	return &DefaultsResponse{ResourceVersion: cm.ResourceVersion, ConsumerDefaults: defaults}
}

func normalizeSubscription(sub types.ConsumerSubscription) types.ConsumerSubscription {
	sub.AppID = strings.TrimSpace(sub.AppID)
	sub.DeviceName = strings.TrimSpace(sub.DeviceName)
	sub.DeviceTopic = strings.TrimSpace(sub.DeviceTopic)
	sub.DataMode = strings.TrimSpace(sub.EffectiveDataMode())
	sub.DeviceFields = types.NormalizeDeviceFields(sub.DeviceFields)
	return sub
}

func keyFor(sub types.ConsumerSubscription) SubscriptionKey {
	return SubscriptionKey{AppID: sub.AppID, DeviceName: sub.DeviceName, DeviceTopic: sub.DeviceTopic}
}

func validateKey(key SubscriptionKey) error {
	if strings.TrimSpace(key.AppID) == "" || strings.TrimSpace(key.DeviceName) == "" || strings.TrimSpace(key.DeviceTopic) == "" {
		return NewHTTPError(http.StatusBadRequest, "app_id, device_name and device_topic are required")
	}
	return nil
}

func findSubscription(subs []types.ConsumerSubscription, key SubscriptionKey) int {
	for i, sub := range subs {
		if keyFor(sub) == key {
			return i
		}
	}
	return -1
}

type HTTPError struct {
	StatusCode int
	Message    string
}

func (e *HTTPError) Error() string {
	return e.Message
}

func NewHTTPError(statusCode int, message string) *HTTPError {
	return &HTTPError{StatusCode: statusCode, Message: message}
}
