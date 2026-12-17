package config

import (
	"fmt"
	"os"
	"time"

	"github.com/fudan-se/kubeedge/datastub/datastub-server/args"
	"github.com/fudan-se/kubeedge/datastub/types"
	"gopkg.in/yaml.v2"
)

type DataStubServerConfig struct {
	// The address of the producer registry server
	Address string `json:"address" yaml:"address"`
	// The port of the producer registry server
	Port int `json:"port" yaml:"port"`
	// ProducerTTL is the time-to-live for producer registrations
	// If a producer doesn't register within this time, it will be pruned
	// Example: "1m", "30s", "5m"
	ProducerTTL string `json:"producer_ttl" yaml:"producer_ttl"`
	// ConsumerDefaults stores persistent field subscription defaults for apps.
	ConsumerDefaults types.ConsumerDefaultsConfig `json:"consumer_defaults" yaml:"consumer_defaults"`
	// ConsumerConfigMapNamespace is the namespace of the ConfigMap that persists this config.
	ConsumerConfigMapNamespace string `json:"consumer_configmap_namespace,omitempty" yaml:"consumer_configmap_namespace,omitempty"`
	// ConsumerConfigMapName is the name of the ConfigMap that persists this config.
	ConsumerConfigMapName string `json:"consumer_configmap_name,omitempty" yaml:"consumer_configmap_name,omitempty"`
	// ConsumerConfigMapKey is the key in the ConfigMap that stores this yaml config.
	ConsumerConfigMapKey string `json:"consumer_configmap_key,omitempty" yaml:"consumer_configmap_key,omitempty"`
	// ConsumerDeviceNamespace is retained for config compatibility.
	ConsumerDeviceNamespace string `json:"consumer_device_namespace,omitempty" yaml:"consumer_device_namespace,omitempty"`
}

const (
	DefaultConsumerConfigMapNamespace = "kubeedge"
	DefaultConsumerConfigMapName      = "datastub-server-new"
	DefaultConsumerConfigMapKey       = "config.yaml"
	DefaultConsumerDeviceNamespace    = "default"
)

func (c *DataStubServerConfig) Validate() error {
	if c.Address == "" {
		return fmt.Errorf("address is required")
	}
	if c.Port <= 0 {
		return fmt.Errorf("port must be greater than 0")
	}
	if c.Port > 65535 {
		return fmt.Errorf("port must be less than 65536")
	}
	if c.ProducerTTL == "" {
		return fmt.Errorf("producer_ttl is required")
	}
	if _, err := time.ParseDuration(c.ProducerTTL); err != nil {
		return fmt.Errorf("producer_ttl is invalid: %v", err)
	}
	if c.ConsumerConfigMapNamespace == "" {
		c.ConsumerConfigMapNamespace = DefaultConsumerConfigMapNamespace
	}
	if c.ConsumerConfigMapName == "" {
		c.ConsumerConfigMapName = DefaultConsumerConfigMapName
	}
	if c.ConsumerConfigMapKey == "" {
		c.ConsumerConfigMapKey = DefaultConsumerConfigMapKey
	}
	if c.ConsumerDeviceNamespace == "" {
		c.ConsumerDeviceNamespace = DefaultConsumerDeviceNamespace
	}
	if c.ConsumerDefaults.Version == 0 {
		c.ConsumerDefaults.Version = 1
	}
	if c.ConsumerDefaults.Version != 1 && c.ConsumerDefaults.Version != 2 {
		return fmt.Errorf("unsupported consumer_defaults version: %d", c.ConsumerDefaults.Version)
	}

	return nil
}

func GetDataStubServerConfig() (*DataStubServerConfig, error) {
	configPath := args.ConfigFile
	if _, err := os.Stat(configPath); os.IsNotExist(err) {
		return nil, fmt.Errorf("config file %s does not exist: %v", configPath, err)
	}
	configFile, err := os.Open(configPath)
	if err != nil {
		return nil, fmt.Errorf("failed to open config file %s: %v", configPath, err)
	}
	defer configFile.Close()

	var config DataStubServerConfig
	if err := yaml.NewDecoder(configFile).Decode(&config); err != nil {
		return nil, fmt.Errorf("failed to decode config file %s: %v", configPath, err)
	}

	if err := config.Validate(); err != nil {
		return nil, fmt.Errorf("invalid config file %s: %v", configPath, err)
	}
	return &config, nil
}
